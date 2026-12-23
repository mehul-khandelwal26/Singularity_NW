"""One writer per cache. Publish original bytes before committing their index."""

import hashlib
import os
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from filelock import FileLock

from .downloader import Failure
from .sources import archive_url
from .validator import InvalidReport, MAX_BYTES, validate


@contextmanager
def open_cache(root: Path):
    root = root.resolve()
    if os.name == "nt" and not str(root).startswith("\\\\?\\"):
        # Full checksums and archive names can exceed the legacy MAX_PATH.
        location = str(root)
        if location.startswith("\\\\"):
            location = "UNC\\" + location[2:]
        root = Path("\\\\?\\" + location)
    root.mkdir(parents=True, exist_ok=True)
    with FileLock(root / "writer.lock", timeout=0):
        db = sqlite3.connect(root / "manifest.sqlite3")
        try:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY, day TEXT, recorded_utc TEXT, source TEXT,
                    status TEXT, detail TEXT, attempt INTEGER, http INTEGER, checksum TEXT
                );
                CREATE TABLE IF NOT EXISTS versions (
                    day TEXT, checksum TEXT, path TEXT, schema TEXT, rows INTEGER,
                    equities INTEGER, bytes INTEGER, source TEXT, retrieved_utc TEXT,
                    PRIMARY KEY(day, checksum)
                );
                CREATE TABLE IF NOT EXISTS accepted (day TEXT PRIMARY KEY, checksum TEXT);
                CREATE TABLE IF NOT EXISTS pending (day TEXT PRIMARY KEY, checksum TEXT);
            """)
            for part in root.glob("*.part"):
                isolate(root, part)
            yield Cache(root, db)
        finally:
            db.close()


def isolate(root, path):
    folder = root / "quarantine"
    folder.mkdir(exist_ok=True)
    target = folder / f"{uuid4().hex}-{path.name}"
    os.replace(path, target)
    return target.name


def now():
    return datetime.now(timezone.utc).isoformat()


class Cache:
    def __init__(self, root, db):
        self.root = root
        self.db = db

    def log(self, day, source, status, detail="", attempt=None, http=None, checksum=None):
        with self.db:
            self.db.execute("INSERT INTO events VALUES(NULL,?,?,?,?,?,?,?,?)",
                            (str(day), now(), source, status, detail, attempt, http, checksum))
        return status

    def current(self, day):
        row = self.db.execute("""
            SELECT checksum, path FROM accepted JOIN versions USING(day, checksum)
            WHERE day=?
        """, (str(day),)).fetchone()
        if not row:
            return None, False
        checksum, relative = row
        path = self.root / relative
        try:
            if validate(path, day).checksum == checksum:
                return checksum, True
            detail = "Checksum mismatch"
        except (InvalidReport, FileNotFoundError) as exc:
            # New validation rules can flag unchanged, previously accepted bytes.
            if isinstance(exc, InvalidReport) and exc.status in {
                "SCHEMA_REVIEW", "IDENTITY_REVIEW", "SERIES_REVIEW"
            }:
                with path.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() == checksum:
                        self.log(day, relative, exc.status, str(exc), checksum=checksum)
                        raise
            detail = str(exc)
        if path.exists():
            detail += " isolated as " + isolate(self.root, path)
        self.log(day, relative, "CACHE_CORRUPT", detail, checksum=checksum)
        return checksum, False

    def reconcile(self, day, *, folder=None, client=None, refresh=False, pending_notice=None):
        url = archive_url(day)
        filename = url.split("/")[-1]
        review_status = None
        try:
            old, valid = self.current(day)
        except InvalidReport as review:
            old, = self.db.execute("SELECT checksum FROM accepted WHERE day=?", (str(day),)).fetchone()
            if pending_notice is not None:
                return self.log(day, pending_notice, "NOTICE_CONFLICT",
                                f"Accepted report requires {review.status}", checksum=old)
            review_status = review.status
            # A corrected file still needs the normal revision approval.
            valid = False
        if pending_notice is not None:
            if old:
                state = "verified" if valid else "missing or damaged"
                return self.log(day, pending_notice, "NOTICE_CONFLICT",
                                f"Accepted report is {state}. Publication status unchanged.",
                                checksum=old)
            return self.log(day, pending_notice, "PENDING_PUBLICATION")
        if old and not refresh:
            pending = self.db.execute("SELECT checksum FROM pending WHERE day=?", (str(day),)).fetchone()
            # Verification should show the correction even if the old copy is
            # damaged. An import must still be able to recover that copy.
            verify_only = folder is None and client is None
            if pending and (valid or review_status or verify_only):
                detail = "" if valid else review_status or "CACHE_CORRUPT"
                return self.log(day, url, "REVISION_PENDING", detail, checksum=pending[0])
            if review_status:
                return review_status
            if valid:
                return self.log(day, url, "CACHED", checksum=old)

        source = url
        if folder is not None:
            original = folder / filename
            source = str(original.resolve())
            if not original.is_file():
                return self.log(day, source, "UNRESOLVED_MISSING")
        elif client is None:
            return self.log(day, source, "CACHE_CORRUPT" if old and not valid else "UNRESOLVED_MISSING")

        def record(attempt, http, status, error):
            self.log(day, source, status, error, attempt, http)

        with NamedTemporaryFile(dir=self.root, suffix=".part", delete=False) as temp:
            part = Path(temp.name)
        try:
            if folder is not None:
                if original.stat().st_size > MAX_BYTES:
                    raise InvalidReport("CORRUPT_RESPONSE", "Oversized source")
                shutil.copyfile(original, part)
                report = validate(part, day)
            else:
                report = client.fetch(day, part, record)
            return self.publish(day, source, part, report, old)
        except (InvalidReport, Failure) as exc:
            detail = str(exc)
            if part.exists() and part.stat().st_size:
                detail += " isolated as " + isolate(self.root, part)
            return self.log(day, source, exc.status, detail)
        finally:
            part.unlink(missing_ok=True)

    def publish(self, day, source, part, report, old):
        key = str(day)
        digest = report.checksum
        relative = Path("bhavcopy", day.strftime("%Y/%m"), digest, archive_url(day).split("/")[-1])
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(part, target)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO versions VALUES(?,?,?,?,?,?,?,?,?)",
                            (key, digest, relative.as_posix(), report.schema, report.rows,
                             report.equities, target.stat().st_size, source, now()))
            if old and old != digest:
                self.db.execute("INSERT OR REPLACE INTO pending VALUES(?,?)", (key, digest))
            else:
                self.db.execute("INSERT OR REPLACE INTO accepted VALUES(?,?)", (key, digest))
            pending = self.db.execute("SELECT checksum FROM pending WHERE day=?", (key,)).fetchone()
        status = "REVISION_PENDING" if pending else "VERIFIED"
        return self.log(day, source, status, checksum=digest)

    def accept_revision(self, day, checksum, evidence):
        row = self.db.execute("""
            SELECT path FROM pending JOIN versions USING(day, checksum)
            WHERE day=? AND checksum=?
        """, (str(day), checksum)).fetchone()
        if not row or not evidence.strip():
            raise ValueError("Need the pending checksum and supporting evidence")
        if validate(self.root / row[0], day).checksum != checksum:
            raise ValueError("Pending archive changed")
        with self.db:
            self.db.execute("UPDATE accepted SET checksum=? WHERE day=?", (checksum, str(day)))
            self.db.execute("DELETE FROM pending WHERE day=?", (str(day),))
            self.log(day, evidence, "REVISION_ACCEPTED", checksum=checksum)
