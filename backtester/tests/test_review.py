"""Reproduction cases from the independent review of a0f11ad."""
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from backtester.engine import Rejection, Result, simulate
from backtester.report import export, summarize
from backtester.verify import check_scenario
from data.market import Market
from data.share_basis import PendingAdjustment

DAYS = tuple(date(2024, 1, i) for i in range(1, 6))


def feed(*, split=False, volume=100, blocked=False):
    bars, grid = [], {}
    for ticker in ("A", "B"):
        for i, day in enumerate(DAYS):
            price = 50 if split and i else 100
            bars.append(dict(security_id=ticker, symbol=ticker, isin=ticker, date=day,
                             series="EQ", open=price, high=price, low=price, close=price,
                             volume=volume if ticker == "A" else 100, turnover=1000))
            grid[ticker, day] = dict(schedule_permitted=not (blocked and ticker == "A"),
                                     restriction="weekly" if blocked else "",
                                     distribution_reset=False, pending_adjustment=split and i == 3)
    event = dict(category="split", security_id="A", eligible="True", status="ready",
                 ex_date=str(DAYS[1]), announcement=str(DAYS[2]), confirmation_session=str(DAYS[4]),
                 series="EQ", identity="resolved", review="", ratio="2:1", factor="2",
                 old_face="10", new_face="5", source_id="late")
    return Market({"A": "A", "B": "B"}, DAYS, bars, grid, [event] if split else [], [])


def test_late_split_reconciles_closed_trade_without_changing_signals():
    seen = []

    def exit_once(row):
        seen.append(row)
        return {"A": 0}

    result = simulate(feed(split=True), ["A"], DAYS[0], DAYS[-1], exit_once,
                      cash=1000, fee_rate=0, initial_targets={"A": 5})
    assert [row.equity for row in seen] == [1000, 750, 750, 750]
    assert [fill.shares for fill in result.trades] == [5, -5]
    assert [row.equity for row in result.days] == [1000]*5
    final = result.days[-1]
    assert final.cash == 750 and final.positions["A"].shares == 5
    assert final.positions["A"].cost == 250 and final.realized == final.unrealized == 0
    assert summarize(result)["closed_trades"] == 0
    assert result.max_drawdown == 0


def test_reconciliation_respects_cutoff_and_actual_fees():
    def run(end):
        return simulate(feed(split=True), ["A"], DAYS[0], end, lambda _: {"A": 0},
                        cash=1000, initial_targets={"A": 5})

    early, confirmed = run(DAYS[2]), run(DAYS[4])
    assert early.trades == confirmed.trades
    assert early.days[-1].equity == D("749.25")
    last = confirmed.days[-1]
    assert last.cash == D("749.25") and last.fees == D("0.75")
    assert last.realized == D("-0.50") and last.unrealized == D("-0.25")
    assert last.equity == D("999.25")


def test_closed_trade_pending_notice_stops_unresolved_report():
    with pytest.raises(PendingAdjustment):
        simulate(feed(split=True), ["A"], DAYS[0], DAYS[3], lambda _: {"A": 0},
                 cash=1000, initial_targets={"A": 5})


def round_trip(market, cash=1000000, targets=None, slip=0):
    return simulate(market, ["A", "B"], DAYS[0], DAYS[0], lambda _: {}, cash=cash,
                    intraday=True, slippage_bps=slip, initial_targets=targets or {"A": 5})


def audit(folder, result, symbols=("A",), volume=100, slip="0", **kwargs):
    export(result, folder)
    day = str(DAYS[0])
    info = dict(final=result.days[0].equity, fees=result.days[0].fees,
                rejected=len(result.rejected), closed_trades=len(result.trades)//2)
    summary = dict(cash=result.initial_cash, shares=5, first=day, last=day,
                   sessions=1, intraday=info)
    prices = {(day, t): dict(open=100, close=100, volume=volume if t == "A" else 100)
              for t in symbols}
    return check_scenario(folder, prices, set(prices), summary, D(".001"), D(slip), **kwargs)


def test_rejects_fake_cash_shortage(tmp_path):
    empty = round_trip(feed(), targets={"A": 0})
    fake = Result(empty.initial_cash, empty.days, (), (Rejection(DAYS[0], "A", 5, "insufficient cash"),))
    with pytest.raises(ValueError, match="rejection"):
        audit(tmp_path / "intraday", fake)


def test_prior_purchases_and_slippage_change_affordability(tmp_path):
    folder = tmp_path / "intraday"
    orders = {"B": 5, "A": 5}
    funded = round_trip(feed(), 1001, orders)
    assert audit(folder, funded, ("A", "B")) == 4
    short = round_trip(feed(), 1001, orders, slip=5)
    assert [r.ticker for r in short.rejected] == ["B"]
    assert audit(folder, short, ("A", "B"), slip="0.0005") == 2
    with pytest.raises(ValueError, match="rejection"):
        audit(folder, short, ("A", "B"))
    reversed_buys = replace(funded, trades=tuple(reversed(funded.trades[:2])) + funded.trades[2:])
    with pytest.raises(ValueError, match="order mismatch"):
        audit(folder, reversed_buys, ("A", "B"))


def test_verify_restrictions_even_with_an_eq_bar(tmp_path):
    restricted = feed(blocked=True)
    result = round_trip(restricted)
    folder = tmp_path / "intraday"
    assert audit(folder, result, market=restricted) == 0
    with pytest.raises(ValueError, match="rejection"):
        audit(folder, result, market=feed())
    with pytest.raises(ValueError, match="restricted"):
        audit(folder, round_trip(feed()), market=restricted)


def test_rejects_impossible_reported_round_trip(tmp_path):
    with pytest.raises(ValueError, match="insufficient volume"):
        audit(tmp_path / "intraday", round_trip(feed()), volume=9)


def test_overnight_requires_only_the_single_leg_volume():
    def buy(volume):
        return simulate(feed(volume=volume), ["A"], DAYS[0], DAYS[0], lambda _: {},
                        cash=1000, initial_targets={"A": 5})

    with pytest.raises(ValueError, match="insufficient volume"):
        buy(4)
    assert buy(5).days[-1].positions["A"].shares == 5


@pytest.mark.parametrize("volume", [0, 1, 5, 9, 10])
def test_volume_limits_both_legs_without_changing_opening_budget(tmp_path, volume):
    result = round_trip(feed(volume=volume), 600, {"B": 5, "A": 5})
    assert [t.shares for t in result.trades] == ([5, -5] if volume == 10 else [])
    reasons = {r.ticker: r.reason for r in result.rejected}
    assert reasons["B"] == "insufficient cash"
    if volume < 10:
        assert reasons["A"] == ("no volume" if not volume else "insufficient volume")
    assert audit(tmp_path / "intraday", result, ("A", "B"), volume) == len(result.trades)
