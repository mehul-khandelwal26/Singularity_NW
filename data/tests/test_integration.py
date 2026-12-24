from unittest.mock import MagicMock, Mock

import pytest
import requests

from data.bhavcopy.calendar import START, CUTOFF, calendar
from data.bhavcopy.downloader import Downloader
from data.bhavcopy.manifest import open_cache
from data.download import main


def test_pilot_recovery(tmp_path, make_zip, capsys, monkeypatch):
    monkeypatch.setattr("requests.Session.get", Mock(side_effect=AssertionError("network")))
    root = tmp_path / "raw"
    args = ["--end", str(CUTOFF), "--sessions", "60"]
    assert main(args + ["--plan"], root) == 0
    assert not root.exists()
    assert "60 expected sessions" in capsys.readouterr().out

    days = []
    for day, (kind, source) in calendar(START, CUTOFF).items():
        if kind != "closed":
            days.append(day)
    files = [make_zip(day, count=1000) for day in days]

    gap = files[23]
    original = gap.read_bytes()
    gap.unlink()
    load = args + ["--import-dir", str(tmp_path)]
    assert main(load, root) == 1
    assert "59/60 verified" in capsys.readouterr().out

    gap.write_bytes(original)
    assert main(load, root) == 0
    result = capsys.readouterr().out
    assert "60/60 verified" in result
    assert "'CACHED': 59" in result

    assert main(args + ["--verify-only"], root) == 0
    assert "'CACHED': 60" in capsys.readouterr().out

    clean = tmp_path / "clean"
    assert main(load, clean) == 0
    with open_cache(root) as recovered, open_cache(clean) as fresh:
        query = "SELECT day, checksum FROM accepted ORDER BY day"
        recovered_reports = recovered.db.execute(query).fetchall()
        clean_reports = fresh.db.execute(query).fetchall()
        assert recovered_reports == clean_reports


def test_pending_and_final(tmp_path, make_zip, capsys):
    args = ["--date", str(CUTOFF)]
    root = tmp_path / "raw"
    assert main(args + ["--pending-notice", "synthetic"], root) == 1
    assert "PENDING_PUBLICATION" in capsys.readouterr().out
    load = args + ["--import-dir", str(tmp_path)]
    make_zip(CUTOFF, count=1000, name="interim.csv")
    assert main(load, root) == 1
    assert "UNEXPECTED_MEMBER" in capsys.readouterr().out
    make_zip(CUTOFF, count=1000)
    assert main(load, root) == 0


def test_does_not_assume_full_calendar(tmp_path):
    assert main(["--plan", "--start", "2020-12-19", "--end", "2026-12-18"], tmp_path) == 2
    with pytest.raises(SystemExit):
        main([], tmp_path)


def test_interrupted_http_then_restart(tmp_path, make_zip):
    body = make_zip(CUTOFF, count=1000).read_bytes()
    session = Mock()
    response = MagicMock()
    response.__enter__.return_value = response
    response.status_code = 200
    response.headers = {}
    session.get.return_value = response

    def interrupted(size):
        yield body[:100]
        raise requests.ConnectionError("connection lost")

    response.iter_content.side_effect = interrupted
    client = Downloader(session, authorized=True, sleep=Mock())
    root = tmp_path / "raw"
    with open_cache(root) as cache:
        assert cache.reconcile(CUTOFF, client=client) == "DOWNLOAD_FAILED"
        assert cache.current(CUTOFF) == (None, False)
        assert cache.db.execute("SELECT count(attempt) FROM events").fetchone() == (3,)
    response.iter_content.side_effect = None
    response.iter_content.return_value = [body]
    with open_cache(root) as cache:
        assert cache.reconcile(CUTOFF, client=client) == "VERIFIED"
        assert cache.reconcile(CUTOFF, client=client) == "CACHED"
        assert session.get.call_count == 4


@pytest.mark.parametrize("mode", [
    ["--accept-revision", "abc", "--evidence", "notice"],
    ["--pending-notice", "notice"], ["--verify-only"], ["--authorized-download"]
])
def test_closed_day_requires_plan(tmp_path, mode, capsys):
    root = tmp_path / "raw"
    day = ["--date", "2021-11-05"]
    assert main(day + mode, root) == 2
    assert "No trading sessions" in capsys.readouterr().out
    assert main(day + ["--plan"], root) == 0
    assert "2021-11-05 closed" in capsys.readouterr().out
    assert not root.exists()


def test_closed_range_import(tmp_path):
    args = ["--start", "2021-11-05", "--end", "2021-11-07"]
    assert main(args + ["--import-dir", str(tmp_path)], tmp_path / "raw") == 2


@pytest.mark.parametrize("mode", [
    ["--verify-only", "--evidence", "unused"],
    ["--accept-revision", "", "--evidence", "notice"],
    ["--accept-revision", "digest", "--evidence", " "],
])
def test_invalid_evidence(tmp_path, mode):
    with pytest.raises(SystemExit) as error:
        main(["--date", str(CUTOFF)] + mode, tmp_path)
    assert error.value.code == 2


@pytest.mark.parametrize("state", ["verified", "missing", "corrupt"])
def test_notice_after_acceptance(tmp_path, make_zip, state, capsys):
    root = tmp_path / "raw"
    args = ["--date", str(CUTOFF)]
    make_zip(CUTOFF, count=1000)
    assert main(args + ["--import-dir", str(tmp_path)], root) == 0
    with open_cache(root) as cache:
        digest, valid = cache.current(CUTOFF)
        assert valid
        saved = next(cache.root.rglob("*.zip"))
        if state == "missing":
            saved.unlink()
        if state == "corrupt":
            saved.write_bytes(b"broken")
    assert main(args + ["--pending-notice", "delay"], root) == 2
    assert "NOTICE_CONFLICT" in capsys.readouterr().out
    with open_cache(root) as cache:
        event = cache.db.execute(
            "SELECT source, checksum, detail FROM events WHERE status='NOTICE_CONFLICT'"
        ).fetchone()
        source, checksum, detail = event
        expected_valid = state == "verified"
        assert (source, checksum) == ("delay", digest)
        assert ("verified" in detail) == expected_valid
        assert cache.current(CUTOFF) == (digest, expected_valid)


def test_notice_before_first_report(tmp_path):
    assert main(["--date", str(CUTOFF), "--pending-notice", "delay"], tmp_path) == 1
    with open_cache(tmp_path) as cache:
        assert cache.db.execute(
            "SELECT source FROM events WHERE status='PENDING_PUBLICATION'"
        ).fetchone() == ("delay",)
