from datetime import date
from decimal import Decimal

import pytest

from data.identity import CHANGES, CUTOFF, resolve
from data.observations import Observation

BEFORE = date(2021, 11, 10)
AFTER = date(2021, 11, 11)
MEMBERS = {"ANGELONE": {"ticker": "ANGELONE", "close": Decimal(10)}}
OLD = Observation(BEFORE, "ANGELBRKG", "EQ", "INE732I01013", 10, 10, 10, 10, 1, 10, "TejHQ")
NEW = OLD._replace(date=AFTER, ticker="ANGELONE")
LAST = NEW._replace(date=CUTOFF)
DAYS = {BEFORE, AFTER, CUTOFF}


def test_rename_preserves_source_and_orders_dates():
    histories, report = resolve(MEMBERS, [LAST, OLD, NEW], DAYS)
    assert histories["ANGELONE"] == [OLD, NEW, LAST]
    assert report[0]["raw_eq"] == 2
    assert report[0]["linked_eq"] == 3
    assert report[0]["status"] == "verified rename"


@pytest.mark.parametrize("bad", [
    OLD._replace(ticker="ANGELONE"),
    OLD._replace(isin="INE002A01018"),
    OLD._replace(series="XX"),
])
def test_unexpected_transition(bad):
    other = OLD._replace(ticker="OTHER", isin="INE009A01021")
    with pytest.raises(ValueError, match="Unexpected identity"):
        resolve(MEMBERS, [bad, NEW, LAST, other], DAYS)


def test_duplicate_day():
    with pytest.raises(ValueError, match="Overlapping"):
        resolve(MEMBERS, [OLD, OLD, NEW, LAST], DAYS)


def test_gap_despite_market_coverage():
    other = OLD._replace(ticker="OTHER", isin="INE002A01018")
    with pytest.raises(ValueError, match="Incomplete"):
        resolve(MEMBERS, [other, NEW, LAST], DAYS)


def test_third_alias_requires_review():
    extra = OLD._replace(ticker="OTHER")
    histories, report = resolve(MEMBERS, [OLD, NEW, LAST, extra], DAYS)
    assert not histories
    assert report[0]["status"] == "review"


@pytest.mark.parametrize("ticker", ["CESC", "IRCTC", "AFFLE", "KPRMILL"])
def test_split_dates_are_distinct_and_history_is_held(ticker):
    change = CHANGES[ticker]
    member = {ticker: {"ticker": ticker, "close": Decimal(10)}}
    first = OLD._replace(ticker=ticker, date=change.effective, isin=change.old_isin)
    second = first._replace(date=change.first_new_identity, isin=change.new_isin)
    rows = [first, second, second._replace(date=CUTOFF)]
    histories, report = resolve(member, rows, {row.date for row in rows})
    assert report[0]["effective"] < report[0]["first_new_identity"]
    assert report[0]["linked_eq"] is None
    assert ticker not in histories


def test_unknown_change_is_not_linked():
    member = {"TEST": {"ticker": "TEST", "close": Decimal(10)}}
    first = OLD._replace(ticker="TEST")
    last = LAST._replace(ticker="TEST", isin="INE002A01018")
    histories, report = resolve(member, [first, last], {BEFORE, CUTOFF})
    assert not histories
    assert report[0]["status"] == "review"


@pytest.mark.parametrize("updates,message", [
    ({"effective": BEFORE}, "Rename effective date"),
    ({"new_isin": "INE002A01018"}, "Invalid rename identity"),
    ({"kind": "unknown"}, "Unknown event type"),
    ({"source": " "}, "Missing event evidence"),
])
def test_invalid_rename_configuration(monkeypatch, updates, message):
    change = CHANGES["ANGELONE"]._replace(**updates)
    monkeypatch.setitem(CHANGES, "ANGELONE", change)
    with pytest.raises(ValueError, match=message):
        resolve(MEMBERS, [OLD, NEW, LAST], DAYS)


def test_rename_needs_explicit_approval(monkeypatch):
    change = CHANGES["ANGELONE"]._replace(approved=False)
    monkeypatch.setitem(CHANGES, "ANGELONE", change)
    histories, report = resolve(MEMBERS, [OLD, NEW, LAST], DAYS)
    assert not histories
    assert report[0]["status"] == "review"
    assert report[0]["linked_eq"] is None


def test_mapping_controls_both_grouping_and_approval(monkeypatch):
    change = CHANGES["ANGELONE"]._replace(old_ticker="PREVIOUS")
    monkeypatch.setitem(CHANGES, "CURRENT", change)
    member = {"CURRENT": {"ticker": "CURRENT", "close": Decimal(10)}}
    rows = [OLD._replace(ticker="PREVIOUS"), NEW._replace(ticker="CURRENT"),
            LAST._replace(ticker="CURRENT")]
    histories, report = resolve(member, iter(rows), DAYS)
    assert histories["CURRENT"] == rows
    assert report[0]["raw_absent"] == 1
    assert report[0]["linked_absent"] == 0
    assert report[0]["history_complete"]
    assert report[0]["status"] == "verified rename"


def test_old_symbol_cannot_also_be_a_member():
    members = dict(MEMBERS, ANGELBRKG={"ticker": "ANGELBRKG", "close": Decimal(10)})
    with pytest.raises(ValueError, match="Ambiguous predecessor"):
        resolve(members, [OLD, NEW, LAST], DAYS)


@pytest.mark.parametrize("ticker", ["AFFLE", "CESC", "IRCTC", "KPRMILL"])
def test_split_effective_date_cannot_be_identity_date(monkeypatch, ticker):
    change = CHANGES[ticker]
    member = {ticker: {"ticker": ticker, "close": Decimal(10)}}
    old = OLD._replace(ticker=ticker, date=change.effective, isin=change.old_isin)
    new = old._replace(date=change.first_new_identity, isin=change.new_isin)
    rows = [old, new, new._replace(date=CUTOFF)]
    wrong = change._replace(effective=change.first_new_identity)
    monkeypatch.setitem(CHANGES, ticker, wrong)
    with pytest.raises(ValueError, match="split date relationship"):
        resolve(member, rows, {row.date for row in rows})


def test_split_cannot_skip_a_trading_session_or_be_approved(monkeypatch):
    change = CHANGES["CESC"]
    member = {"CESC": {"ticker": "CESC", "close": Decimal(10)}}
    first = OLD._replace(ticker="CESC", date=date(2021, 9, 16), isin=change.old_isin)
    old = first._replace(date=date(2021, 9, 17))
    new = old._replace(date=date(2021, 9, 20), isin=change.new_isin)
    rows = [first, old, new, new._replace(date=CUTOFF)]
    days = {row.date for row in rows}
    monkeypatch.setitem(CHANGES, "CESC", change._replace(effective=first.date))
    with pytest.raises(ValueError, match="split date relationship"):
        resolve(member, rows, days)
    monkeypatch.setitem(CHANGES, "CESC", change._replace(approved=True))
    with pytest.raises(ValueError, match="Invalid split configuration"):
        resolve(member, rows, days)


def test_unknown_ticker_and_isin_change_leaves_gap():
    member = {"TEST": {"ticker": "TEST", "close": Decimal(10)}}
    unrelated = OLD._replace(ticker="OTHER", isin="INE002A01018")
    last = LAST._replace(ticker="TEST")
    histories, report = resolve(member, [unrelated, last], {BEFORE, CUTOFF})
    result, = report
    assert not histories
    assert result["status"] == "review"
    assert result["old_ticker"] == result["old_isin"] == ""
    assert result["missing_sessions"] == str(BEFORE)
    assert result["linked_absent"] == 1
    assert not result["history_complete"]
    assert result["linked_eq"] is None


def test_series_change_is_not_a_gap():
    member = {"TEST": {"ticker": "TEST", "close": Decimal(10)}}
    other = OLD._replace(ticker="OTHER", isin="INE002A01018")
    first = OLD._replace(ticker="TEST", series="BE")
    last = LAST._replace(ticker="TEST")
    histories, report = resolve(member, [other, first, last], {BEFORE, CUTOFF})
    assert histories["TEST"] == [first, last]
    assert report[0]["history_complete"]
    assert report[0]["linked_be"] == report[0]["linked_eq"] == 1


def test_stream_rejects_future_row_before_consuming_more():
    def stream():
        yield from [OLD, NEW, LAST]
        yield LAST._replace(date=date(2021, 12, 1))
        pytest.fail("Read beyond the first invalid observation")

    with pytest.raises(ValueError, match="Unexpected observation"):
        resolve(MEMBERS, stream(), DAYS)
