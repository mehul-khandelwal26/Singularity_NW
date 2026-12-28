from datetime import date
from decimal import Decimal as D

import pytest

from backtester.engine import simulate
from backtester.portfolio import Portfolio
from backtester.report import export, summarize


class Market:
    universe = ("A", "B")
    days = tuple(date(2025, 1, day) for day in (2, 3, 6, 7, 8))

    def __init__(self):
        self.bars = {
            day: dict(open=opening, close=close, series="EQ", volume=100, factor=1)
            for day, opening, close in zip(self.days, [100, 102, 109, 100, 110],
                                           [100, 110, 99, 108.9, 108.9])
        }
        self.blocked = set()
        self.pending = set()

    def sessions(self, start, end):
        return tuple(day for day in self.days if start <= day <= end)

    def history(self, ticker, start, *, as_of, adjusted=False):
        return [self.bars[d] for d in self.sessions(start, as_of) if d in self.bars]

    def schedule(self, ticker, day):
        return {"schedule_permitted": day not in self.blocked}

    def status(self, ticker, day):
        return {"pending_adjustment": day in self.pending, "distribution_reset": False}


def run(market, decide):
    return simulate(market, market.universe, market.days[0], market.days[-1], decide, cash=1000)


def test_lab_rule_a():
    m = Market()
    result = run(m, lambda row: {"A": 0 if row.day == m.days[3] else 5})
    assert [row.equity for row in result.days] == list(map(D, ["1000", "1039.49", "984.49",
                                                             "1033.99", "1038.94"]))
    assert [t.shares for t in result.trades] == [5, -5]
    assert result.days[2].unrealized == D("-15.51")
    assert result.days[-1].fees == D("1.06")
    assert result.days[-1].realized == D("38.94")
    assert result.total_return == D("0.03894")
    assert result.max_drawdown == D(55) / D("1039.49")
    assert result.days[1].positions["A"].shares == 5
    assert not result.days[-1].positions


def test_lab_rule_b_uses_next_open():
    m = Market()
    closes = []

    def decide(row):
        closes.append(row.closes["A"])
        buy = len(closes) >= 3 and closes[-1] > sum(closes[-3:]) / 3
        return {"A": 5 if buy else 0}

    result = run(m, decide)
    assert len(result.trades) == 1
    assert result.trades[0].day == m.days[4]
    assert result.trades[0].price == 110
    assert result.days[-1].equity == D("993.95")


def test_average_cost_and_partial_sale():
    p = Portfolio(1000, fee_rate=0)
    p.trade("A", 2, 100)
    p.trade("A", 2, 120)
    p.trade("A", -1, 130)
    assert p.positions["A"].cost == 330
    assert p.realized == 20
    assert p.equity({"A": 115}) == 1035
    with pytest.raises(ValueError):
        p.equity({})


@pytest.mark.parametrize("shares,price", [(10, 100), (-1, 100), (1.5, 1), (True, 1),
                                          (0, 1), (1, 0), (1, "NaN"), (1, "Infinity")])
def test_rejected_trade_leaves_account_unchanged(shares, price):
    p = Portfolio(1000)
    with pytest.raises(ValueError):
        p.trade("A", shares, price)
    assert p.cash == 1000 and not p.positions and p.fees == p.realized == 0


@pytest.mark.parametrize("issue", ["missing", "restricted", "BE", "zero volume"])
def test_invalid_execution(issue):
    m = Market()
    day = m.days[1]
    if issue == "missing":
        del m.bars[day]
    elif issue == "restricted":
        m.blocked.add(day)
    elif issue == "BE":
        m.bars[day]["series"] = "BE"
    else:
        m.bars[day]["volume"] = 0
    with pytest.raises(ValueError, match="Cannot execute"):
        run(m, lambda row: {"A": 1})


@pytest.mark.parametrize("issue", ["missing", "pending", "split"])
def test_unsafe_overnight_valuation(issue):
    m = Market()
    if issue == "missing":
        del m.bars[m.days[2]]
    elif issue == "pending":
        m.pending.add(m.days[2])
    else:
        m.bars[m.days[1]]["factor"] = 2
    with pytest.raises(ValueError, match="Cannot carry|Corporate action"):
        run(m, lambda row: {"A": 1})


def test_switch_uses_sale_proceeds_before_buying():
    m = Market()
    result = run(m, lambda row: {"A": 9} if row.day == m.days[0] else {"A": 0, "B": 9})
    assert [(t.ticker, t.shares) for t in result.trades] == [("A", 9), ("A", -9), ("B", 9)]
    for row in result.days:
        assert row.equity == result.initial_cash + row.realized + row.unrealized


def test_warmup_is_read_only():
    with pytest.raises(ValueError, match="Warm-up"):
        simulate(Market(), ["A"], date(2021, 1, 1), Market.days[-1], lambda row: {}, cash=10)


def test_early_benchmark_and_report(tmp_path):
    market = Market()
    market.bars[market.days[0]]["open"] = 98
    result = simulate(market, ["A"], market.days[0], market.days[-1],
                      lambda row: {"A": 0} if row.day == market.days[-2] else {},
                      cash=1000, initial_targets={"A": 5})
    assert result.days[-1].equity == D("1058.96")
    stats = summarize(result)
    assert stats["closed_trades"] == stats["win_rate"] == 1
    assert stats["cagr"] is None
    assert stats["turnover"] == D(1040) / (sum(d.equity for d in result.days) / 5)
    export(result, tmp_path)
    assert len((tmp_path / "equity.csv").read_text().splitlines()) == 6
    assert len((tmp_path / "trades.csv").read_text().splitlines()) == 3


def test_slippage_and_partial_sales():
    m = Market()
    targets = iter([2, 1, 0, 0])
    result = simulate(m, ["A"], m.days[0], m.days[-1], lambda _: {"A": next(targets)},
                      cash=1000, slippage_bps=100, fee_rate=0)
    assert [t.price for t in result.trades] == [D("103.02"), D("107.91"), D("99")]
    stats = summarize(result)
    assert stats["closed_trades"] == 1 and stats["win_rate"] == 1


def test_cash_and_open_positions():
    stats = summarize(run(Market(), lambda _: {}))
    assert stats["daily_volatility"] == stats["turnover"] == 0
    assert stats["daily_sharpe"] is stats["win_rate"] is None
    assert summarize(run(Market(), lambda _: {"A": 1}))["closed_trades"] == 0


def test_future_price_cannot_change_past():
    m = Market()
    def rule(row):
        return {"A": int(row.closes["A"] >= 100)}
    original = run(m, rule)
    m.bars[m.days[-1]].update(open=90, close=80)
    changed = run(m, rule)
    assert original.days[:-1] == changed.days[:-1]
    assert original.days[-1] != changed.days[-1]
