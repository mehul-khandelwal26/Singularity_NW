"""Exposure, entitlement and corrupted-report cases from the extended PR review."""
import csv
from datetime import date
from decimal import Decimal as D
from fractions import Fraction

import pytest

from backtester import verify
from backtester.engine import simulate
from backtester.hold import hold, write_table
from backtester.report import export, summarize
from data.market import Market
from data.share_basis import PendingAdjustment


DAYS = tuple(date(2024, 1, i) for i in range(1, 6))


def market(*, split=False, price=100):
    bars, grid = [], {}
    for i, day in enumerate(DAYS):
        value = price if i else 100
        bars.append(dict(security_id="A", symbol="A", isin="A", date=day,
                         series="EQ", open=value, high=value, low=value, close=value,
                         volume=100, turnover=1000))
        grid["A", day] = dict(schedule_permitted=True, restriction="",
                              distribution_reset=False, pending_adjustment=split and i in (2, 3))
    event = dict(category="split", security_id="A", eligible="True", status="ready",
                 ex_date=str(DAYS[2]), announcement=str(DAYS[0]), confirmation_session=str(DAYS[4]),
                 series="EQ", identity="resolved", review="", ratio="2:1", factor="2",
                 old_face="10", new_face="5", source_id="split")
    return Market({"A": "A"}, DAYS, bars, grid, [event] if split else [], [])


def test_share_change_query_obeys_close_and_open_disclosure():
    m = market(split=True)
    assert m.share_changes("A", as_of=DAYS[1]) == {}
    assert m.share_changes("A", as_of=DAYS[2], opening=True) == {}
    assert m.share_changes("A", as_of=DAYS[2]) == {DAYS[2]: None}
    assert m.share_changes("A", as_of=DAYS[4], opening=True) == {DAYS[2]: None}
    assert m.share_changes("A", as_of=DAYS[4]) == {DAYS[2]: Fraction(2)}


def test_ex_date_open_exit_still_has_pending_exposure():
    with pytest.raises(PendingAdjustment):
        simulate(market(split=True), ["A"], DAYS[0], DAYS[2],
                 lambda row: {"A": 0} if row.day == DAYS[1] else {},
                 cash=1000, initial_targets={"A": 5})


@pytest.mark.parametrize("end", DAYS[2:])
@pytest.mark.parametrize("reenter", [False, True])
def test_no_entitlement_after_full_exit(end, reenter):
    result = simulate(market(split=True), ["A"], DAYS[0], end,
                      lambda row: {"A": 5 if reenter and row.day >= DAYS[1] else 0},
                      cash=1000, initial_targets={"A": 5})
    final = result.days[-1]
    if reenter:
        assert final.positions["A"].shares == 5 and final.equity == D("998.50")
    else:
        assert not final.positions and final.equity == final.cash == 999


def test_same_day_dividend_uses_pre_split_shares_in_both_orders(tmp_path):
    events = [("A", "split", Fraction(2), "split"), ("A", "dividend", D(3), "cash")]
    for folder, terms in [(tmp_path / "one", events), (tmp_path / "two", events[::-1])]:
        report = hold(market(price=50), ["A"], DAYS[0], DAYS[1], {DAYS[1]: terms},
                      folder, cash=1000, fee_rate=0)
        assert report["dividends"] == 15 and report["final"] == 1015
        assert list(verify.read(folder / "marks.csv"))[-1]["units"] == "10"
        units = {"A": 5}
        assert verify.check_events(str(DAYS[1]), terms, verify.read(folder / "events.csv"),
                                   units, {}) == 15
        assert units == {"A": 10}
    assert (tmp_path / "one/events.csv").read_bytes() == (tmp_path / "two/events.csv").read_bytes()


def test_ambiguous_multiple_unit_changes_require_review(tmp_path):
    events = [("A", "split", Fraction(2), "split"), ("A", "bonus", Fraction(2), "bonus")]
    with pytest.raises(ValueError, match="basis"):
        hold(market(), ["A"], DAYS[0], DAYS[1], {DAYS[1]: events}, tmp_path)


def modify(path, index, **values):
    rows = list(verify.read(path))
    rows[index].update(values)
    with path.open("w", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.parametrize("field,bad", [
    ("date", "2024-01-02x"), ("date", "2024-01-02"), ("realized", 123456),
    ("unrealized", 1), ("daily_return", 99), ("drawdown", 99), ("cash", 900),
])
def test_intraday_tampering_on_idle_session(tmp_path, field, bad):
    folder = tmp_path / "intraday"
    m = market()
    result = simulate(m, ["A"], DAYS[0], DAYS[-1], lambda _: {}, intraday=True,
                      cash=1000, initial_targets={"A": 5})
    export(result, folder)
    prices = {(str(day), "A"): dict(open=100, close=100, volume=100) for day in DAYS}
    info = dict(summarize(result), final=999, rejected=0)
    summary = dict(first=str(DAYS[0]), last=str(DAYS[-1]), sessions=5, shares=5,
                   cash=1000, intraday=info)
    args = folder, prices, {(str(DAYS[0]), "A")}, summary, D(".001"), D(0)
    assert verify.check_scenario(*args, market=m) == 2
    modify(folder / "equity.csv", 2, **{field: bad})
    with pytest.raises(ValueError, match="2024-01-03"):
        verify.check_scenario(*args, market=m)


@pytest.mark.parametrize("fault", ["shares", "dividend", "source", "omitted", "repeated"])
def test_overnight_checks_terms_even_when_totals_agree(tmp_path, monkeypatch, fault):
    events = {DAYS[1]: [("A", "dividend", D(3), "cash")]}
    monkeypatch.setattr(verify, "catalogue", lambda: events)
    hold(market(), ["A"], DAYS[0], DAYS[1], events, tmp_path, cash=1000)
    for name in ("claim_marks", "gap_marks", "recipient_income"):
        write_table(tmp_path / (name + ".csv"), "date", [])
    prices = {(str(day), "A"): dict(open="100.000", close=100) for day in DAYS[:2]}
    summary = dict(first=str(DAYS[0]), last=str(DAYS[1]), sessions=2, shares=5,
                   symbols=1, cash=1000, overnight_all=dict(final="1014.50", claims=0))
    path = tmp_path / "modeled_equity.csv"
    write_table(path, "date cash originals dividends whole fractions prelisting income "
                "stale_in_originals equity daily_return drawdown", [
                    (DAYS[0], "499.5", 500, 0, 0, 0, 0, 0, 0, "999.5", "-0.0005", "0.0005"),
                    (DAYS[1], "499.5", 500, 15, 0, 0, 0, 0, 0, "1014.5",
                     D("1014.5")/D("999.5")-1, 0)])
    verify.check_overnight(tmp_path, prices, summary)
    journal = tmp_path / "events.csv"
    shares, dividend = 5, 15
    if fault == "shares":
        shares = 500
        modify(journal, 0, after=shares)
        modify(tmp_path / "marks.csv", 1, units=shares)
    elif fault == "dividend":
        dividend = 150
        modify(journal, 0, gross_dividend=dividend)
    elif fault == "source":
        modify(journal, 0, source="unknown")
    else:
        header, line = journal.read_text().splitlines()
        copies = 0 if fault == "omitted" else 2
        journal.write_text(header + "\n" + (line + "\n") * copies)
        dividend *= copies
    total = D("499.5") + 100 * shares + dividend
    summary["overnight_all"]["final"] = total
    modify(path, 1, originals=100*shares, dividends=dividend, equity=total,
           daily_return=total/D("999.5")-1)
    modify(tmp_path / "equity.csv", 1, accrued_dividends=dividend, equity=total)
    with pytest.raises(ValueError, match="2024-01-02"):
        verify.check_overnight(tmp_path, prices, summary)
