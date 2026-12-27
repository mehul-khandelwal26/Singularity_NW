"""Sequential transport for separately authorized access only."""

import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

from .sources import archive_url
from .validator import MAX_BYTES, InvalidReport, validate

# HTTP allows the current GMT date and two historical spellings.
# The email parser alone also accepts trailing text and unknown zones.
SHORT_DAY = r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)"
LONG_DAY = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
TIME = r"[0-9]{2}:[0-9]{2}:[0-9]{2}"
HTTP_DATE = re.compile(
    rf"{SHORT_DAY}, [0-9]{{2}} {MONTH} [0-9]{{4}} {TIME} GMT"
    rf"|{LONG_DAY}, [0-9]{{2}}-{MONTH}-[0-9]{{2}} {TIME} GMT"
    rf"|{SHORT_DAY} {MONTH} [ 0-9][0-9] {TIME} [0-9]{{4}}"
)


class Failure(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def retry_delay(value, now=None):
    if value is None:
        return 0
    value = value.strip(" \t")
    try:
        if value.isascii() and value.isdecimal():
            return int(value)
        if not HTTP_DATE.fullmatch(value):
            return float("inf")
        until = parsedate_to_datetime(value)
        weekdays = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
        if value[:3] != weekdays[until.weekday()]:
            return float("inf")
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        if not now:
            now = datetime.now(timezone.utc)
        seconds_remaining = (until - now).total_seconds()
        return max(0, seconds_remaining)
    except (TypeError, ValueError, OverflowError):
        return float("inf")


class Downloader:
    def __init__(self, session, *, authorized=False, sleep=time.sleep, clock=time.monotonic):
        if not authorized:
            raise PermissionError("Separate NSE authorization required")
        self.session = session
        self.sleep = sleep
        self.clock = clock
        self.retry_at = 0
        self.stopped = False

    @staticmethod
    def _save_response(response, code, path):
        if code in (401, 403, 407, 429) or 300 <= code < 400:
            raise Failure("ACCESS_RESTRICTED", f"Stopped on HTTP {code}")
        if code == 404:
            raise Failure("UNRESOLVED_MISSING", "HTTP 404")
        if code != 200:
            raise Failure("DOWNLOAD_FAILED", f"HTTP {code}")
        if "html" in response.headers.get("Content-Type", "").lower():
            raise Failure("ACCESS_RESTRICTED", "Unexpected HTML")

        with path.open("wb") as output:
            for chunk in response.iter_content(65536):
                if output.tell() == 0 and chunk.lstrip().startswith(b"<"):
                    raise Failure("ACCESS_RESTRICTED", "Unexpected markup")
                if output.tell() + len(chunk) > MAX_BYTES:
                    raise Failure("CORRUPT_RESPONSE", "Oversized response")
                output.write(chunk)
            size = response.headers.get("Content-Length")
            # Content-Length describes the encoded bytes when compression is used.
            if size and not response.headers.get("Content-Encoding"):
                if str(output.tell()) != size:
                    raise Failure("CORRUPT_RESPONSE", "Incomplete transfer")

    def fetch(self, day, path, record):
        if self.stopped:
            raise Failure("ACCESS_RESTRICTED", "Retrieval suspended")
        for attempt, delay in enumerate((2, 2, 5), 1):
            # The server's deadline applies even when the previous date ran out of attempts.
            remaining_wait = self.retry_at - self.clock()
            self.sleep(max(delay, remaining_wait))
            code = None
            try:
                with self.session.get(archive_url(day), stream=True, timeout=(10, 30),
                                      allow_redirects=False) as response:
                    code = response.status_code
                    wait = retry_delay(response.headers.get("Retry-After"))
                    if wait > 30:
                        self.stopped = True
                    else:
                        self.retry_at = self.clock() + wait
                    self._save_response(response, code, path)
                report = validate(path, day)
                record(attempt, code, "VALIDATED", "")
                return report
            except requests.RequestException as exc:
                error = Failure("DOWNLOAD_FAILED", str(exc))
            except (InvalidReport, Failure) as exc:
                error = Failure(exc.status, str(exc))
            record(attempt, code, error.status, str(error))
            if error.status == "ACCESS_RESTRICTED":
                self.stopped = True
            if self.stopped or attempt == 3:
                raise error
            if error.status not in {"UNRESOLVED_MISSING", "DOWNLOAD_FAILED", "CORRUPT_RESPONSE"}:
                raise error
            if code and 400 <= code < 500 and code not in (404, 408):
                raise error
