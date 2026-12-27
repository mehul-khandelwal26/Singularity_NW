from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, Mock

import pytest
import requests

from data.bhavcopy.calendar import CUTOFF
from data.bhavcopy.downloader import Downloader, Failure, retry_delay


class Clock:
    def __init__(self):
        self.seconds = 0
        self.waits = []

    def __call__(self):
        return self.seconds

    def sleep(self, delay):
        self.waits.append(delay)
        self.seconds += delay


def reply(code, body=b"", **headers):
    response = MagicMock()
    response.__enter__.return_value = response
    response.status_code = code
    response.headers = headers
    response.iter_content.return_value = [body]
    return response


def test_permission():
    with pytest.raises(PermissionError):
        Downloader(Mock())


def test_retry(tmp_path, make_zip):
    session, clock, log = Mock(), Clock(), Mock()
    body = make_zip(CUTOFF, count=1000).read_bytes()
    session.get.side_effect = [
        requests.Timeout(),
        reply(503, **{"Retry-After": "7"}),
        reply(200, body),
    ]
    client = Downloader(session, authorized=True, sleep=clock.sleep, clock=clock)
    assert client.fetch(CUTOFF, tmp_path / "part", log).rows == 1000
    assert log.call_count == 3
    assert clock.waits == [2, 2, 7]
    assert session.get.call_args.kwargs["timeout"] == (10, 30)


@pytest.mark.parametrize("response,status,calls", [
    (reply(404), "UNRESOLVED_MISSING", 3),
    (reply(403), "ACCESS_RESTRICTED", 1),
    (reply(429), "ACCESS_RESTRICTED", 1),
    (reply(200, b"<html>challenge"), "ACCESS_RESTRICTED", 1),
    (reply(200, b"bad"), "CORRUPT_RESPONSE", 3),
    (reply(200, b"partial", **{"Content-Length": "500"}), "CORRUPT_RESPONSE", 3),
    (reply(503, **{"Retry-After": "90"}), "DOWNLOAD_FAILED", 1),
])
def test_failures(tmp_path, response, status, calls):
    session = Mock()
    session.get.return_value = response
    client = Downloader(session, authorized=True, sleep=Mock())
    with pytest.raises(Failure) as error:
        client.fetch(CUTOFF, tmp_path / "part", Mock())
    assert error.value.status == status
    assert session.get.call_count == calls
    if calls == 1:
        assert client.stopped


@pytest.mark.parametrize("elapsed,expected", [(0, 20), (6, 14), (21, 2)])
def test_last_retry_applies_to_next_session(tmp_path, elapsed, expected):
    session = Mock()
    session.get.side_effect = [
        reply(503), reply(503), reply(503, **{"Retry-After": "20"}), reply(403)
    ]
    clock = Clock()
    client = Downloader(session, authorized=True, sleep=clock.sleep, clock=clock)
    with pytest.raises(Failure, match="503"):
        client.fetch(CUTOFF - timedelta(days=1), tmp_path / "part", Mock())
    clock.seconds += elapsed
    with pytest.raises(Failure, match="403"):
        client.fetch(CUTOFF, tmp_path / "part", Mock())
    assert clock.waits == [2, 2, 5, expected]


def test_http_date_across_sessions(tmp_path, monkeypatch):
    session, clock = Mock(), Clock()
    start = datetime(2021, 11, 30, tzinfo=timezone.utc)

    def simulated_now(tz):
        return start + timedelta(seconds=clock.seconds)

    wall = Mock()
    wall.now.side_effect = simulated_now
    monkeypatch.setattr("data.bhavcopy.downloader.datetime", wall)
    session.get.side_effect = [
        reply(503), reply(503),
        reply(503, **{"Retry-After": "Tue, 30 Nov 2021 00:00:29 GMT"}),
        reply(403),
    ]
    client = Downloader(session, authorized=True, sleep=clock.sleep, clock=clock)
    with pytest.raises(Failure, match="503"):
        client.fetch(CUTOFF - timedelta(days=1), tmp_path / "part", Mock())
    clock.seconds += 6
    with pytest.raises(Failure, match="403"):
        client.fetch(CUTOFF, tmp_path / "part", Mock())
    assert clock.waits == [2, 2, 5, 14]


def test_retry_dates_and_invalid_headers():
    now = datetime(2021, 11, 30, tzinfo=timezone.utc)
    assert retry_delay("Tue, 30 Nov 2021 00:00:12 GMT", now) == 12
    assert retry_delay("Tuesday, 30-Nov-21 00:00:12 GMT", now) == 12
    assert retry_delay("Tue Nov 30 00:00:12 2021", now) == 12
    assert retry_delay("Mon, 29 Nov 2021 00:00:00 GMT", now) == 0
    assert retry_delay(" 30 ", now) == 30
    assert retry_delay("later", now) == float("inf")


@pytest.mark.parametrize("value", [
    "later", "31", "Tue, 30 Nov 2021 00:00:12 BAD",
    "Tue, 30 Nov 2021 00:00:12 GMT garbage", "Tue, 30 Nov 2021 00:00:12 GMT, 120",
    "Tue, 30 Nov 2021 00:00:12", "10, 120", "Tue, 31 Nov 2021 00:00:12 GMT",
    "Wed, 30 Nov 2021 00:00:12 GMT",
])
def test_suspension_persists(tmp_path, value):
    session = Mock()
    session.get.return_value = reply(503, **{"Retry-After": value})
    client = Downloader(session, authorized=True, sleep=Mock())
    for day in (CUTOFF - timedelta(days=1), CUTOFF):
        with pytest.raises(Failure):
            client.fetch(day, tmp_path / "part", Mock())
    assert session.get.call_count == 1
