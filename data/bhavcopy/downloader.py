"""Sequential transport for separately authorized access only."""

import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

from .sources import archive_url
from .validator import MAX_BYTES, InvalidReport, validate


class Failure(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def retry_delay(value):
    if not value:
        return 0
    try:
        if value.isdecimal():
            return int(value)
        return (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return float("inf")


class Downloader:
    def __init__(self, session, *, authorized=False, sleep=time.sleep):
        if not authorized:
            raise PermissionError("Separate NSE authorization required")
        self.session = session
        self.sleep = sleep
        self.stopped = False

    def fetch(self, day, path, record):
        if self.stopped:
            raise Failure("ACCESS_RESTRICTED", "Retrieval suspended")
        for attempt, delay in enumerate((2, 2, 5), 1):
            self.sleep(delay)
            code = None
            wait = 0
            try:
                with self.session.get(archive_url(day), stream=True, timeout=(10, 30),
                                      allow_redirects=False) as response:
                    code = response.status_code
                    wait = retry_delay(response.headers.get("Retry-After"))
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
                        if size and not response.headers.get("Content-Encoding") and str(output.tell()) != size:
                            raise Failure("CORRUPT_RESPONSE", "Incomplete transfer")
                report = validate(path, day)
                record(attempt, code, "VALIDATED", "")
                return report
            except requests.RequestException as exc:
                error = Failure("DOWNLOAD_FAILED", str(exc))
            except (InvalidReport, Failure) as exc:
                error = Failure(exc.status, str(exc))
            record(attempt, code, error.status, str(error))
            if error.status == "ACCESS_RESTRICTED" or wait > 30:
                self.stopped = True
            if self.stopped or attempt == 3 or error.status not in {
                "UNRESOLVED_MISSING", "DOWNLOAD_FAILED", "CORRUPT_RESPONSE"
            } or (code and 400 <= code < 500 and code not in (404, 408)):
                raise error
            if wait > 0:
                self.sleep(wait)
