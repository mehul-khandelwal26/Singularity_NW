"""Regression tests for lazy order evaluation and strategy input contracts."""
from datetime import date, timedelta
from decimal import Decimal, Inexact, getcontext, localcontext

import pytest

from backtester import engine, study, weights
from backtester.portfolio import Portfolio
from backtester.tests.test_study import Feed


@pytest.mark.parametrize("initial", [False, True])
@pytest.mark.parametrize("kind", ["generator", "mapping", "division"])
def test_order_iterator_cannot_change_fill_precision(initial, kind):
    m = Feed()
    for row in m.bars.values():
        row["open"] = Decimal("123.456")
        row["close"] = 125

    def orders():
        if kind == "division":
            yield "A", int(Decimal(7) / 3)
        else:
            getcontext().prec = 2
            getcontext().traps[Inexact] = False
            yield "A", 2

    class Targets(dict):
        def items(self):
            return orders()

    def make():
        return Targets(A=2) if kind == "mapping" else orders()

    with localcontext() as ctx:
        ctx.prec = 17
        ctx.traps[Inexact] = True
        result = engine.simulate(m, ["A"], m.start, m.days[4],
                                 lambda _: {} if initial else make(),
                                 initial_targets=make() if initial else None,
                                 intraday=True, fee_rate=0, cash=500)
        assert ctx.prec == 17 and ctx.traps[Inexact]
    assert [t.price for t in result.trades] == [Decimal("123.456"), 125]
    assert result.days[-1].equity == Decimal("503.088")


@pytest.mark.parametrize("bad", [(), Feed.days[:2], Feed.days[:4], Feed.days[:3][::-1],
                                 (Feed.days[0], Feed.days[0], Feed.days[1])])
def test_three_close_window_required(bad):
    m = Feed()
    with pytest.raises(ValueError, match="session"):
        study.signal(m, "A", bad)
    assert study.signal(m, "A", iter(m.days[:3])) == 5


@pytest.mark.parametrize("bad", ["False", "True", 1, 0, None])
def test_baseline_must_be_explicit_boolean(bad):
    m = Feed()
    orders = study.decisions(m, ["A"], m.start, m.end)
    for row in orders.values():
        row["A"] = 0
    with pytest.raises(ValueError, match="baseline"):
        study.replay(m, ["A"], m.start, m.end, orders, baseline=bad, intraday=True)
    assert not study.replay(m, ["A"], m.start, m.end, orders, intraday=True).trades
    assert len(study.replay(m, ["A"], m.start, m.end, orders,
                            baseline=True, intraday=True).trades) == 6


@pytest.mark.parametrize("bad", ["series", "basis", "factor"])
def test_adjusted_provider_cannot_mix_series_or_cutoffs(bad):
    days = tuple(date(2025, 1, 1) + timedelta(days=i) for i in range(10))

    class Provider(Feed):
        fault = False

        def status(self, ticker, day):
            return dict(super().status(ticker, day), consecutive_eq=10)

        def history(self, ticker, start, *, as_of, adjusted=False):
            for d in self.sessions(start, as_of):
                row = dict(date=d, ticker=ticker, open=100, close=100+days.index(d),
                           volume=20, basis=as_of, series="EQ", factor=1)
                if adjusted and self.fault:
                    if bad == "factor" and d == as_of:
                        row["factor"] = 2
                    if bad == "series" and d == start:
                        row["series"] = "BE"
                    if bad == "basis" and d == start:
                        row["basis"] = as_of + timedelta(days=1)
                yield row

    m = Provider()
    m.days = days
    bars = weights.local_prices(m, days, ["A"])
    assert study.signal(m, "A", days[:3]) == 5
    assert set(weights.signals(["A"], bars, days, m)["long"]) == {"A"}
    m.fault = True
    for check in (lambda: study.signal(m, "A", days[:3]),
                  lambda: weights.signals(["A"], bars, days, m),
                  lambda: engine.simulate(m, ["A"], days[0], days[1], lambda _: {},
                                          initial_targets={"A": 1}, cash=500)):
        with pytest.raises(ValueError, match="adjust"):
            check()


@pytest.mark.parametrize("ticker", [" A", "A ", "A\t", " A "])
def test_padded_account_keys_cannot_create_duplicate_positions(ticker):
    account = Portfolio(1000, 0)
    account.trade("A", 1, 100)
    with pytest.raises(ValueError, match="ticker"):
        account.trade(ticker, 2, 100)
    assert account.cash == 900 and list(account.positions) == ["A"]


def test_weight_window_rejects_duplicate_and_surplus_sessions():
    for days in (list(range(11)), list(range(9))+[8], list(range(10))[::-1]):
        with pytest.raises(ValueError, match="session"):
            weights.signals([], {}, days, None)
