from datetime import date
from decimal import Decimal

import pytest

from data import actions, compare, hybrid, security_history
from data.bhavcopy.manifest import open_cache
from data.tests.test_tejhq import ROW, write_year

CUTOFF = date(2026, 10, 30)
NEXT = date(2026, 11, 2)
SPECIAL = date(2026, 11, 8)


def accept(root, path, day):
    with open_cache(root) as cache:
        cache.reconcile(day, folder=path.parent)
    assert compare.accepted_archive(root, day)


def test_cross_source_weekend_and_decimals(tmp_path, make_zip):
    root = tmp_path / "raw"
    prices = root / "tejhq"
    prices.mkdir(parents=True)
    # A stray later Parquet row must never overlap the official extension.
    write_year(prices, [dict(ROW, date=CUTOFF), dict(ROW, date=NEXT)], year=2026)

    def add_be(body):
        return body + "\n2026-11-02,OTHER,BE,INE000A01004,10,12,9,11.1234567890123456789,2,22"

    path = make_zip(NEXT, modern=True, count=1000, change=add_be)
    accept(root, path, NEXT)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    rows = list(hybrid.read_observations(CUTOFF, NEXT, root=root))
    assert len(rows) == 1002
    assert rows[0].source == "TejHQ" and rows[0].date == CUTOFF
    assert all(row.source == "NSE" and row.date == NEXT for row in rows[1:])
    assert rows[-1].series == "BE"
    assert rows[-1].close == Decimal("11.1234567890123456789")
    assert rows[-1].volume == 2 and rows[-1].turnover == 22
    assert list(hybrid.read_observations(CUTOFF, NEXT, root=root, eq_only=True)) == rows[:-1]
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before


def test_missing_extension_blocks_even_the_first_row(tmp_path, make_zip):
    path = make_zip(NEXT, modern=True, count=1000)
    root = tmp_path / "raw"
    accept(root, path, NEXT)
    make_zip(date(2026, 11, 3), modern=True, count=1000)
    with pytest.raises(FileNotFoundError, match="2026-11-03"):
        next(hybrid.read_observations(CUTOFF, date(2026, 11, 3), root=root))


def test_special_session_and_replaced_cache(tmp_path, make_zip):
    root = tmp_path / "raw"
    path = make_zip(SPECIAL, modern=True, count=1000)
    accept(root, path, SPECIAL)
    assert len(list(hybrid.read_observations(SPECIAL, SPECIAL, root=root))) == 1000
    cached, _ = compare.accepted_archive(root, SPECIAL)
    changed = make_zip(SPECIAL, modern=True, count=1001)
    cached.write_bytes(changed.read_bytes())
    with pytest.raises(ValueError, match="checksum"):
        next(hybrid.read_observations(SPECIAL, SPECIAL, root=root))


def test_duplicate_non_eq_does_not_escape_validation(tmp_path, make_zip):
    extra = "\n2026-11-02,TEST,BZ,INE000A01004,10,12,9,11,100,1100"
    path = make_zip(NEXT, modern=True, count=1000, change=lambda body: body + extra * 2)
    root = tmp_path / "raw"
    accept(root, path, NEXT)
    with pytest.raises(ValueError, match="Duplicate NSE"):
        next(hybrid.read_observations(NEXT, NEXT, root=root))


def test_closed_day_needs_no_files(tmp_path):
    saturday = date(2026, 10, 31)
    assert list(hybrid.read_observations(saturday, saturday, root=tmp_path)) == []


def test_archive_identity_and_action_without_provider_history():
    bar = dict(ROW, date=NEXT)
    members = {"ABC": bar["isin"]}
    daily, _ = security_history.build(members, [], [NEXT], [bar])
    assert daily["ABC", NEXT]["status"] == "confirmed"
    notice = {"SYMBOL": "ABC", "SERIES": "EQ", "EX-DATE": "02-Nov-2026",
              "RECORD DATE": "02-Nov-2026", "PURPOSE": "Interim Dividend - Rs 1.50 Per Share",
              "COMPANY NAME": "ABC Ltd", "source_id": "NSE#2"}
    event, = actions.extension_events([notice], [NEXT], daily)
    assert event["cash"] == Decimal("1.50") and not event["eligible"]
    assert event["trading_isin"] == bar["isin"] and not event["isin"]
    with pytest.raises(ValueError, match="Review NSE action"):
        list(actions.extension_events([dict(notice, PURPOSE="Bonus 1:1")], [NEXT], daily))
    changed = dict(bar, isin="unexpected")
    daily, _ = security_history.build(members, [], [NEXT], [changed])
    with pytest.raises(ValueError, match="identity"):
        list(actions.extension_events([notice], [NEXT], daily))


def test_research_projection_rejects_decimal_loss(monkeypatch):
    from data.observations import Observation

    row = Observation(NEXT, "ABC", "EQ", ROW["isin"], 10, 12, 9,
                      Decimal("11.1234567890123456789"), 2, 22, "NSE")
    monkeypatch.setattr(hybrid, "archive_rows", lambda archives: [row])
    with pytest.raises(ValueError, match="Lossy close"):
        list(hybrid.extension_rows({"ABC"}, set(), NEXT, archives={NEXT: None}))


def test_revision_after_capture_cannot_relabel_archive_rows(tmp_path, make_zip, monkeypatch):
    root = tmp_path / "raw"
    path = make_zip(NEXT, modern=True, count=1000)
    accept(root, path, NEXT)
    archives = hybrid.extension_archives(root, [NEXT])
    cached, checksum = archives[NEXT]
    assert hybrid.verified_hashes(root, archives) == {str(NEXT): checksum}

    # Simulate a new accepted version between capture and consumption.
    monkeypatch.setattr(compare, "accepted_archive", lambda root, day: (cached, "a" * 64))
    rows = list(hybrid.extension_rows({"ABC0"}, set(), NEXT, archives=archives))
    assert [row["symbol"] for row in rows] == ["ABC0"]
    with pytest.raises(ValueError, match="changed during the audit"):
        hybrid.verified_hashes(root, archives)


def test_pipeline_excludes_imports_during_rebuild(tmp_path, monkeypatch):
    from filelock import Timeout
    from data import pipeline

    root = tmp_path / "raw"
    root.mkdir()
    monkeypatch.setattr(actions, "DATA", tmp_path)
    monkeypatch.setattr(compare, "RAW", root)

    def attempt_import(path):
        with open_cache(root):
            pytest.fail("Cache writer entered during rebuild")

    monkeypatch.setattr(pipeline.universe, "freeze", attempt_import)
    with pytest.raises(Timeout):
        pipeline.rebuild()
    with open_cache(root):
        pass


def test_captured_archives_must_cover_the_requested_sessions():
    with pytest.raises(ValueError, match="extension calendar"):
        list(hybrid.extension_rows({"TEST"}, set(), NEXT, archives={}))
