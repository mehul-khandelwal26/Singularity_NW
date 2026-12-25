import hashlib
import json
from datetime import timedelta
from unittest.mock import MagicMock

import pytest

from data import action_sources as source


def test_alias_is_only_a_candidate():
    universe = [dict(ticker="OLD", cutoff_isin="A")]
    history = [dict(symbol="NEW", isin="A", valid_from=source.FIRST, valid_to=source.END)]
    actions = [dict(symbol="NEW", isin="B", ex_date=source.END),
               dict(symbol="OLD", isin="A", ex_date=source.FIRST),
               dict(symbol="OLD", isin="A", ex_date=source.END + timedelta(days=1))]
    rows, symbols = source.candidates(universe, history, actions)
    assert symbols == {"OLD", "NEW"}
    assert len(rows) == 2
    assert rows[0]["match"] == "possible alias"
    assert rows[0]["isin_differs"]
    assert not rows[1]["isin_differs"]
    assert "match" not in actions[0]


def test_csv_counts_duplicates(tmp_path):
    path = tmp_path / "sample.csv"
    path.write_text("SYMBOL,SERIES,EX-DATE,PURPOSE\nABC,EQ,15-Dec-2023,Bonus 1:1\n"
                    "ABC,EQ,01-Nov-2026,Meeting\n")
    row = dict(symbol="ABC", ex_date=source.CSV_START, raw_subject=" bonus 1:1 ")
    matched, extra, absent = source.compare_csv(path, [row, row], {"ABC"})
    assert matched.total() == extra.total() == 1
    assert not absent


def test_alias_dates_flag_review_without_dropping_candidates():
    universe = [dict(ticker="OLD", cutoff_isin="A")]
    history = [dict(symbol="NEW", isin="A", valid_from=source.CSV_START, valid_to=source.END)]
    dates = [source.CSV_START - timedelta(days=1), source.CSV_START, source.END]
    actions = [dict(symbol="NEW", isin="A", ex_date=day) for day in dates]
    rows, _ = source.candidates(universe, history, actions)
    assert [row["outside_alias_period"] for row in rows] == [True, False, False]


@pytest.mark.parametrize("series", ["BE", "BZ", ""])
def test_non_eq_cannot_confirm_eq_event(tmp_path, series):
    path = tmp_path / "sample.csv"
    path.write_text(f"SYMBOL,SERIES,EX-DATE,PURPOSE\nABC,{series},15-Dec-2023,Bonus\n")
    row = dict(symbol="ABC", ex_date=source.CSV_START, raw_subject="Bonus")
    with pytest.raises(ValueError, match="NSE"):
        source.compare_csv(path, [row], {"ABC"})


def test_conflicting_revision_preserved(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "FILES", {"test": (3, hashlib.sha256(b"abc").hexdigest())})
    (tmp_path / "test").write_bytes(b"abc")
    source.acquire(tmp_path)
    path = tmp_path / "manifest.json"
    entries = json.loads(path.read_text())
    entries["test"]["revision"] = "other"
    path.write_text(json.dumps(entries))
    with pytest.raises(ValueError, match="Conflicting"):
        source.acquire(tmp_path, True)
    assert json.loads(path.read_text()) == entries


def test_download_reuse_and_corruption(tmp_path, monkeypatch):
    digest = hashlib.sha256(b"abc").hexdigest()
    monkeypatch.setattr(source, "FILES", {"test": (3, digest)})
    get = MagicMock()
    get.return_value.__enter__.return_value.iter_content.return_value = [b"abc"]
    monkeypatch.setattr(source.requests, "get", get)
    with pytest.raises(FileNotFoundError):
        source.acquire(tmp_path)
    source.acquire(tmp_path, True)
    source.acquire(tmp_path, True)
    get.assert_called_once()
    record = json.loads((tmp_path / "manifest.json").read_text())["test"]
    assert record["retrieved_utc"] and record["sha256"] == digest
    (tmp_path / "test").write_bytes(b"def")
    with pytest.raises(ValueError, match="differs"):
        source.acquire(tmp_path, True)
    assert (tmp_path / "test").read_bytes() == b"def"


@pytest.mark.parametrize("body", [b"x", b"abcd", b"bad"])
def test_failed_download_is_not_published(tmp_path, monkeypatch, body):
    digest = hashlib.sha256(b"abc").hexdigest()
    monkeypatch.setattr(source, "FILES", {"test": (3, digest)})
    get = MagicMock()
    get.return_value.__enter__.return_value.iter_content.return_value = [body]
    monkeypatch.setattr(source.requests, "get", get)
    with pytest.raises(ValueError):
        source.acquire(tmp_path, True)
    assert not (tmp_path / "test").exists()
