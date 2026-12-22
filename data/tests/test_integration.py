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
    days = [day for day, (kind, _) in calendar(START, CUTOFF).items() if kind != "closed"]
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
    assert "60/60 verified" in result and "'CACHED': 59" in result
    assert main(args + ["--verify-only"], root) == 0
    assert "'CACHED': 60" in capsys.readouterr().out
    clean = tmp_path / "clean"
    assert main(load, clean) == 0
    with open_cache(root) as recovered, open_cache(clean) as fresh:
        query = "SELECT day, checksum FROM accepted ORDER BY day"
        assert recovered.db.execute(query).fetchall() == fresh.db.execute(query).fetchall()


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
