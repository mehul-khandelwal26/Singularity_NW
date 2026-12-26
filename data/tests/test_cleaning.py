from collections import defaultdict
from datetime import date, timedelta

import pyarrow as pa
import pytest

from data import cleaning
from data.share_basis import ShareBasis

DAYS = [date(2024, 1, 1) + timedelta(days=i) for i in range(5)]


def bar(day, series="EQ", **updates):
    row = dict(date=day, symbol="X", isin="A", frozen="X", security_id="A", series=series,
               open=100, close=100, low=90, high=130, volume=1, turnover=100)
    row.update(updates)
    return row


def report(rows, events=(), schemes=()):
    book = ShareBasis(rows, events, DAYS[-1], {})
    bars = {row["date"]: row for row in rows}
    gaps = {}
    for day in DAYS:
        if day not in bars:
            gaps["A", day] = dict(date=day, reason="no trading observation")
    out = defaultdict(list)
    cleaning.security_report("A", "X", bars, DAYS, [2, 3], book, schemes, gaps, {}, {}, out)
    assert not gaps
    return out


def test_early_gap_requires_evidence_and_is_only_inferred():
    classify = cleaning.classify
    assert classify(DAYS[0], DAYS[1], DAYS[1], None, "no trading observation")[1] == "inferred"
    assert classify(DAYS[0], DAYS[1], None, None, "no trading observation")[0] == "unexplained"
    assert classify(DAYS[0], None, None, None, "unexpected identifier")[0] == "identity review"


def test_suspension_and_discontinuation_do_not_remove_rows_or_leak_backwards():
    rows = [bar(d) for d in DAYS[:2]]
    scheme = dict(suspension=str(DAYS[2]), effective=str(DAYS[3]), category="merger", event_id="m")
    observed = report(rows, schemes=[scheme])
    assert observed["coverage"] == report(rows)["coverage"]
    assert len(observed["coverage"]) == 5
    assert [r["category"] for r in observed["missing_observations"]] == [
        "suspended", "discontinued", "discontinued"]


def test_gap_resets_without_filling_and_future_bars_do_not_change_prefix():
    rows = [bar(d) for d in DAYS if d != DAYS[2]]
    result = report(rows)
    grid = result["coverage"]
    assert [r["consecutive_eq"] for r in grid] == [1, 2, 0, 1, 2]
    assert not grid[2]["observed"] and not grid[2]["trading_candidate"]
    assert result["warmup"][1]["first_ready_close"] is None
    assert report(rows[:2])["coverage"][:2] == grid[:2]


def test_series_and_zero_volume():
    rows = [bar(d, s) for d, s in zip(DAYS, ["EQ", "BE", "BZ", "EQ", "EQ"])]
    rows[-1]["volume"] = 0
    out = report(rows)
    assert len(out["series_transitions"]) == 3
    assert [r["indicator_input"] for r in out["coverage"]] == [True, False, False, True, True]
    assert not out["coverage"][-1]["trading_candidate"]
    assert out["financial_anomalies"][0]["retained"]


@pytest.mark.parametrize("updates", [dict(open=0), dict(close=None), dict(high=99),
                                     dict(low=110), dict(close=float("nan")), dict(volume=-1),
                                     dict(turnover=float("inf")), dict(turnover=-1),
                                     dict(adjusted_close=50), dict(factor=2), dict(series="BZ")])
def test_invalid_source(updates):
    with pytest.raises(ValueError):
        cleaning.check_source([bar(DAYS[0], **updates)], DAYS, {("X", "A", DAYS[0]): "EQ"})


@pytest.mark.parametrize("change", [{}, {"close": 101}])
def test_duplicate_and_conflict(change):
    with pytest.raises(ValueError, match="Duplicate"):
        cleaning.check_source([bar(DAYS[0]), bar(DAYS[0], **change)], DAYS,
                              {("X", "A", DAYS[0]): "EQ"})


def test_off_calendar_or_unexpected_security():
    for row in (bar(DAYS[-1]), bar(DAYS[0], symbol="OTHER"), bar(DAYS[0], isin="OTHER")):
        with pytest.raises(ValueError, match="Off-calendar"):
            cleaning.check_source([row], DAYS[:1], {("X", "A", DAYS[0]): "EQ"})


def test_review_move_without_correction():
    row = bar(DAYS[1], close=125)
    finding = cleaning.anomaly(bar(DAYS[0]), row, 0, ["split source"])
    assert finding["move_percent"] == 25 and finding["events"] == "split source"
    assert finding["retained"] and row["close"] == 125


@pytest.mark.parametrize("kind,ratio", [("split", "2:1"), ("bonus", "1:1")])
def test_share_confirmation_and_rename_preserve_history(kind, ratio):
    event = dict(category=kind, ratio=ratio, old_face="10", new_face="5", factor="2",
                 ex_date=str(DAYS[2]), confirmation_session=str(DAYS[3]), security_id="A",
                 source_id="id", eligible="True", status="ready", identity="resolved",
                 review="", series="EQ")
    rows = [bar(day) for day in DAYS]
    rows[3].update(symbol="NEW", isin="B")
    grid = report(rows, [event])["coverage"]
    assert grid[:2] == report(rows)["coverage"][:2]
    assert grid[2]["pending_adjustment"] and not grid[2]["ready_3"]
    assert grid[3]["ready_3"] and grid[3]["symbol"] == "NEW" and grid[3]["isin"] == "B"


def test_demerger_only_resets_when_disclosed():
    scheme = dict(category="demerger", ex_date=str(DAYS[2]), information_from=DAYS[1])
    rows = [bar(d) for d in DAYS]
    assert report(rows, schemes=[scheme])["coverage"][2]["consecutive_eq"] == 1
    scheme["information_from"] = DAYS[4]
    grid = report(rows, schemes=[scheme])["coverage"]
    assert grid[:4] == report(rows)["coverage"][:4]
    assert grid[4]["distribution_reset"] and grid[4]["consecutive_eq"] == 3


def test_future_scheme_cannot_erase_an_earlier_boundary():
    rows = [bar(d) for d in DAYS]
    first = dict(category="demerger", ex_date=str(DAYS[1]), information_from=DAYS[0])
    second = dict(category="demerger", ex_date=str(DAYS[4]), information_from=DAYS[3])
    grid = report(rows, schemes=[first, second])["coverage"]
    assert grid[:4] == report(rows, schemes=[first])["coverage"][:4]
    assert [r["consecutive_eq"] for r in grid] == [1, 1, 2, 3, 1]


def test_suspension_alone_does_not_end_a_continuing_line():
    scheme = dict(category="demerger", effective=str(DAYS[0]),
                  suspension=str(DAYS[2]), event_id="s")
    assert cleaning.classify(DAYS[3], DAYS[0], None, scheme, "no trading observation")[0] == "suspended"


def test_rebuilt_market_contract_requires_all_financial_columns():
    book = ShareBasis([bar(DAYS[0])], [], DAYS[-1], {})
    table = cleaning.adjustments.research_table(book)
    for column in ("open", "volume", "turnover", "adjusted_close", "adjusted_volume"):
        assert not table.drop([column]).equals(cleaning.adjustments.research_table(book))


def test_one_trading_row_cannot_belong_to_two_frozen_keys(monkeypatch):
    rows = [bar(DAYS[0]), bar(DAYS[0], security_id="B", frozen="Y")]
    monkeypatch.setattr(cleaning.security_history, "expected", lambda *args: ("X", "A", None))
    with pytest.raises(ValueError, match="Multiple frozen"):
        cleaning.index_market(pa.Table.from_pylist(rows), {"A": "X", "B": "Y"}, DAYS)


def test_publication_preserves_inputs_and_repeats(tmp_path, monkeypatch):
    root = tmp_path / "adjustments"
    folder = root / "abc"
    folder.mkdir(parents=True)
    raw = tmp_path / "raw"
    universe = tmp_path / "universe.csv"
    source = folder / "adjusted_observations.parquet"
    for path in (raw, universe, source):
        path.write_bytes(b"untouched")
    digest = cleaning.hashlib.sha256(source.read_bytes()).hexdigest()
    pointer = dict(version="abc", hashes={source.name: digest})
    summary = dict(inputs=dict(adjustments=pointer))
    monkeypatch.setattr(cleaning.adjustments, "OUTPUT", root)
    monkeypatch.setattr(cleaning, "OUTPUT", tmp_path / "out")
    monkeypatch.setattr(cleaning, "build", lambda w: ({}, summary, pa.table({"x": [1]})))
    first = cleaning.publish()
    assert cleaning.publish() == first
    assert all(p.read_bytes() == b"untouched" for p in (raw, universe, source))
    pointer["hashes"][source.name] = "changed"
    with pytest.raises(ValueError, match="changed"):
        cleaning.publish()


@pytest.mark.parametrize("windows", [[], [-1], [0], [1.5]])
def test_invalid_lookbacks(windows):
    with pytest.raises(ValueError):
        cleaning.build(windows)
