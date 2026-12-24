from hashlib import sha256

import pytest
from filelock import Timeout

from data.bhavcopy.calendar import CUTOFF as DAY
from data.bhavcopy.manifest import open_cache


def test_corruption_and_recovery(make_zip, tmp_path):
    original = make_zip(DAY, count=1000)
    root = tmp_path / "raw"
    with open_cache(root) as cache:
        assert cache.reconcile(DAY, folder=tmp_path) == "VERIFIED"
        saved = next(cache.root.rglob("*.zip"))
        assert saved.read_bytes() == original.read_bytes()
        saved.write_bytes(b"broken")
        assert cache.reconcile(DAY) == "CACHE_CORRUPT"
        assert not saved.exists()
        assert cache.reconcile(DAY, folder=tmp_path) == "VERIFIED"
        assert saved.read_bytes() == original.read_bytes()


def test_revision(make_zip, tmp_path):
    original = make_zip(DAY, count=1000)
    root = tmp_path / "raw"
    with open_cache(root) as cache:
        cache.reconcile(DAY, folder=tmp_path)
        old, valid = cache.current(DAY)
        assert valid
        original.write_bytes(b"broken")
        assert cache.reconcile(DAY, folder=tmp_path, refresh=True) == "CORRUPT_RESPONSE"
        assert cache.current(DAY) == (old, True)
        make_zip(DAY, count=1001)
        assert cache.reconcile(DAY, folder=tmp_path, refresh=True) == "REVISION_PENDING"
        assert cache.current(DAY) == (old, True)
    with open_cache(root) as cache:
        assert cache.reconcile(DAY) == "REVISION_PENDING"
        digest, = cache.db.execute("SELECT checksum FROM pending").fetchone()
        with pytest.raises(ValueError):
            cache.accept_revision(DAY, digest, "")
        cache.accept_revision(DAY, digest, "synthetic evidence")
        assert cache.current(DAY) == (digest, True)
        assert cache.db.execute("SELECT count(*) FROM versions").fetchone()[0] == 2


def test_lock_and_restart(tmp_path):
    with open_cache(tmp_path):
        with pytest.raises(Timeout):
            with open_cache(tmp_path):
                pytest.fail("Second writer entered")
        (tmp_path / "old.part").write_bytes(b"incomplete")
    with open_cache(tmp_path) as cache:
        assert list((tmp_path / "quarantine").iterdir())
        assert cache.reconcile(DAY, pending_notice="synthetic") == "PENDING_PUBLICATION"


def test_pending_revision_during_recovery(tmp_path, make_zip):
    path = make_zip(DAY, count=1000)
    original = path.read_bytes()
    with open_cache(tmp_path / "raw") as cache:
        assert cache.reconcile(DAY, folder=tmp_path) == "VERIFIED"
        saved = next(cache.root.rglob("*.zip"))
        make_zip(DAY, count=1001)
        assert cache.reconcile(DAY, folder=tmp_path, refresh=True) == "REVISION_PENDING"
        saved.write_bytes(b"damaged")
        assert cache.reconcile(DAY) == "REVISION_PENDING"
        assert not saved.exists()
        latest_event = cache.db.execute(
            "SELECT detail FROM events ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert latest_event == ("CACHE_CORRUPT",)

        path.write_bytes(original)
        assert cache.reconcile(DAY, folder=tmp_path) == "REVISION_PENDING"
        assert saved.read_bytes() == original


@pytest.mark.parametrize("modern,status", [
    (True, "SCHEMA_REVIEW"), (False, "IDENTITY_REVIEW"), (False, "SERIES_REVIEW")
])
def test_quarantine_and_previous_acceptance(tmp_path, make_zip, modern, status):
    def change(table):
        if status == "SERIES_REVIEW":
            return table.replace(",EQ,", ",eq,", 1)
        return table if modern else table.replace("INE", "!", 1)

    path = make_zip(DAY, modern=modern, count=1001, change=change)
    with open_cache(tmp_path / "raw") as cache:
        assert cache.reconcile(DAY, folder=tmp_path) == status
        assert cache.current(DAY) == (None, False)
        held = next((cache.root / "quarantine").iterdir())
        assert held.read_bytes() == path.read_bytes()
        event = cache.db.execute(
            "SELECT detail FROM events WHERE status=?", (status,)
        ).fetchone()
        assert held.name in event[0]

        # Simulate the same bytes accepted by the earlier validator.
        digest = sha256(path.read_bytes()).hexdigest()
        cache.db.execute("INSERT INTO versions(day, checksum, path) VALUES(?,?,?)",
                         (str(DAY), digest, str(held.relative_to(cache.root))))
        cache.db.execute("INSERT INTO accepted VALUES(?,?)", (str(DAY), digest))
        assert cache.reconcile(DAY) == status
        assert cache.reconcile(DAY, pending_notice="notice") == "NOTICE_CONFLICT"
        assert held.read_bytes() == path.read_bytes()
        corruption_event = cache.db.execute(
            "SELECT 1 FROM events WHERE status='CACHE_CORRUPT'"
        ).fetchone()
        assert not corruption_event

        make_zip(DAY, count=1000)
        assert cache.reconcile(DAY, folder=tmp_path, refresh=True) == "REVISION_PENDING"
        pending, = cache.db.execute("SELECT checksum FROM pending").fetchone()
    with open_cache(tmp_path / "raw") as cache:
        assert cache.reconcile(DAY) == "REVISION_PENDING"
        event = cache.db.execute(
            "SELECT detail, checksum FROM events ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert event == (status, pending)
        assert cache.reconcile(DAY, pending_notice="notice") == "NOTICE_CONFLICT"
        assert cache.reconcile(DAY) == "REVISION_PENDING"
        cache.accept_revision(DAY, pending, "synthetic correction")
        assert cache.current(DAY) == (pending, True)
        assert sha256(held.read_bytes()).hexdigest() == digest
