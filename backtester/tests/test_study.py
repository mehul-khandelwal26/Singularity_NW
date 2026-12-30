import csv
from datetime import date, timedelta
from decimal import Decimal as D
from fractions import Fraction

import pytest

from backtester.engine import simulate
from backtester.hold import hold
from backtester.portfolio import Portfolio
from backtester.study import decisions, periods, replay, signal
from backtester.tests.test_r5 import feed
from data.portfolio_terms import SCHEMES
from data.share_basis import PendingAdjustment


class Feed:
    universe = ("A", "B")
    days = tuple(date(2021, 12, d) for d in (15, 16, 17, 20, 21, 22))
    start, end = days[3], days[-1]

    def __init__(self):
        self.bars = {(s, d): dict(date=d, open=100, close=100+i, volume=100, series="EQ", factor=1)
                     for s in self.universe for i, d in enumerate(self.days)}
        self.blocked = set()
        self.pending = False

    def sessions(self, start, end):
        return tuple(d for d in self.days if start <= d <= end)

    def history(self, ticker, start, *, as_of, adjusted=False):
        if adjusted and self.pending:
            raise PendingAdjustment("unknown")
        return [self.bars[ticker, d] for d in self.sessions(start, as_of)
                if (ticker, d) in self.bars]

    def status(self, ticker, day):
        return {"consecutive_eq": 3, "pending_adjustment": False, "distribution_reset": False}

    def schedule(self, ticker, day):
        return {"schedule_permitted": (ticker, day) not in self.blocked}


def test_warmup_and_future_data_isolation():
    m = Feed()
    plans = decisions(m, m.universe, m.start, m.end)
    assert plans[m.days[2]] == {"A": 5, "B": 5}
    assert m.end not in plans
    m.bars["A", m.end]["close"] = 7
    assert plans == decisions(m, m.universe, m.start, m.end)
    m.bars["A", m.start]["close"] = 10
    updated = decisions(m, m.universe, m.start, m.end)
    assert updated[m.days[2]] == plans[m.days[2]]
    assert updated[m.start]["A"] == 0


def test_unavailable_lookbacks_are_not_flat_signals():
    m = Feed()
    m.pending = True
    assert signal(m, "A", m.days[:3]) is None
    m.pending = False
    del m.bars["A", m.days[1]]
    assert signal(m, "A", m.days[:3]) is None


@pytest.mark.parametrize("reason", ["restricted", "missing", "non-EQ", "no volume"])
def test_precommitted_intraday_exit_and_rejections(reason):
    m = Feed()
    plans = decisions(m, m.universe, m.start, m.end)
    key = "A", m.start
    if reason == "restricted":
        m.blocked.add(key)
    elif reason == "missing":
        del m.bars[key]
    elif reason == "non-EQ":
        m.bars[key]["series"] = "BE"
    else:
        m.bars[key]["volume"] = 0
    r = replay(m, m.universe, m.start, m.end, plans, intraday=True)
    assert [item.reason for item in r.rejected] == [reason]
    assert [(t.ticker, t.session, t.price) for t in r.trades[:2]] == [
        ("B", "open", 100), ("B", "close", 103)]
    assert all(d.cash == d.equity and not d.positions for d in r.days)
    assert r.days[0].cash == D("1000013.985")
    assert list(periods(r))[0][-1] == r.total_return


def test_no_same_day_recycling_and_adverse_costs():
    m = Feed()
    r = simulate(m, m.universe, m.start, m.start, lambda _: {}, cash=600,
                 initial_targets={"B": 5, "A": 5}, intraday=True, slippage_bps=100)
    assert r.rejected[0].ticker == "B"
    assert r.rejected[0].reason == "insufficient cash"
    assert [t.price for t in r.trades] == [101, D("101.97")]


def test_split_bonus_and_dividend_order(tmp_path):
    m = Feed()
    events = {m.start: [("A", "dividend", D(100), "pre-entry")],
              m.days[4]: [("A", "split", Fraction(2), "split")],
              m.end: [("A", "dividend", D(3), "income"),
                      ("A", "dividend", D(2), "special")]}
    m.bars["A", m.days[4]]["close"] = 50
    m.bars["A", m.end]["close"] = 45
    report = hold(m, ["A"], m.start, m.end, events, tmp_path, cash=1000, fee_rate=0)
    assert report["events"] == 3 and report["dividends"] == 50
    assert report["final"] == 1000
    with (tmp_path / "equity.csv").open() as stream:
        assert list(csv.DictReader(stream))[-1]["cash"] == "500"


def test_fractional_change_cannot_destroy_cost():
    p = Portfolio(1000)
    p.trade("A", 5, 100)
    old = p.positions["A"]
    with pytest.raises(ValueError):
        p.change_units("A", Fraction(1, 2))
    assert p.positions["A"] == old
    p.change_units("A", Fraction(2))
    assert p.quantity("A") == 10 and p.positions["A"].cost == old.cost


@pytest.mark.parametrize("origin,count", [("MINDTREE", 1), ("TATACOFFEE", 2), ("VEDL", 4)])
def test_claims_remain_unpriced_and_separate(origin, count, tmp_path):
    scheme = next(x for x in SCHEMES if x.origin == origin)
    ex = date.fromisoformat(scheme.ex or scheme.suspension or scheme.record)
    days = (ex - timedelta(days=1), ex, ex + timedelta(days=1))
    m = feed([100]*3, symbols=[origin], days=days)
    events = {ex: [(origin, scheme.category, scheme, scheme.event_id)]}
    report = hold(m, [origin], days[0], days[-1], events, tmp_path)
    assert report["claims"] == count and report["final"] is None
    assert report["unvalued_days"] == 2
    with (tmp_path / "claims.csv").open() as stream:
        claims = list(csv.DictReader(stream))
    assert len({row["leg"] for row in claims}) == count
    if origin == "MINDTREE":
        assert claims[0]["fraction"] == "13/20"


def test_unpriced_gap_and_duplicate_event(tmp_path):
    m = Feed()
    del m.bars["A", m.days[4]]
    report = hold(m, ["A"], m.start, m.end, {}, tmp_path)
    assert report["unvalued_days"] == 1 and report["final"] is not None
    with pytest.raises(ValueError, match="Repeated"):
        hold(m, ["A"], m.start, m.end, {m.end: [("A", "dividend", D(1), "dup")]*2}, tmp_path)


def test_signal_schedule_must_end_before_last_fill():
    m = Feed()
    plans = decisions(m, m.universe, m.start, m.end)
    plans[m.end] = plans.pop(m.days[2])
    with pytest.raises(ValueError, match="preceding close"):
        replay(m, m.universe, m.start, m.end, plans, intraday=True)


def test_dividends_are_separate_from_trading_cash(tmp_path):
    from backtester.study import dividend_report
    m = Feed()
    result = simulate(m, ["A"], m.start, m.end, lambda row: {"A": 0},
                      cash=1000, initial_targets={"A": 5}, fee_rate=0)
    events = {d: [("A", "dividend", D(2), str(d))] for d in m.days[3:]}
    assert dividend_report(result, events, tmp_path) == {"dividends": 10, "gross_final": 1010}
    assert result.days[-1].cash == 1000


def test_audit_detects_wrong_fill_price(tmp_path):
    from backtester.report import export
    from backtester.verify import check_scenario
    m = Feed()
    plans = decisions(m, m.universe, m.start, m.end)
    result = replay(m, m.universe, m.start, m.end, plans, intraday=True)
    folder = tmp_path / "intraday"
    export(result, folder)
    prices = {(str(d), s): bar for (s, d), bar in m.bars.items()}
    expected = {(str(d), s) for d in m.days[3:] for s in m.universe}
    summary = dict(cash=1000000, shares=5, sessions=3, first=str(m.start), last=str(m.end),
                   intraday=dict(final=result.days[-1].equity, fees=result.days[-1].fees,
                                 closed_trades=6, rejected=0))
    assert check_scenario(folder, prices, expected, summary, D(".001"), 0) == 12
    prices[str(m.start), "A"]["open"] = 99
    with pytest.raises(ValueError, match="Price or fee"):
        check_scenario(folder, prices, expected, summary, D(".001"), 0)
