from unittest.mock import MagicMock, Mock

import pytest
import requests

from data.bhavcopy.calendar import CUTOFF
from data.bhavcopy.downloader import Downloader, Failure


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
    session, sleep, log = Mock(), Mock(), Mock()
    body = make_zip(CUTOFF, count=1000).read_bytes()
    session.get.side_effect = [requests.Timeout(), reply(503, **{"Retry-After": "7"}), reply(200, body)]
    client = Downloader(session, authorized=True, sleep=sleep)
    assert client.fetch(CUTOFF, tmp_path / "part", log).rows == 1000
    assert log.call_count == 3
    sleep.assert_any_call(7)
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
