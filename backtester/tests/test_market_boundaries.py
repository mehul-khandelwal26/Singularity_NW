"""Reject invalid provider calendars, raw prices, permissions and weight grids."""
from datetime import timedelta
from decimal import Decimal

import pytest

from backtester import engine, hold, study, weights
from backtester.tests.test_study import Feed


def simulate(m):
    return engine.simulate(m, ["A"], m.start, m.end, lambda _: {"A": 5},
                           initial_targets={"A": 5}, cash=1000, intraday=True)


@pytest.mark.parametrize("case", ["repeat", "reverse", "early", "late", "invalid"])
def test_bad_calendar_refused_before_fills(case, tmp_path):
    m = Feed()
    days = m.days[3:]
    calendar = {"repeat": (m.start, *days), "reverse": days[::-1],
                "early": (m.days[2], *days), "late": (*days, m.end+timedelta(days=1)),
                "invalid": (str(m.start), *days[1:])}[case]
    m.sessions = lambda *_: iter(calendar)
    m.history = lambda *_a, **_kw: pytest.fail("read prices before calendar validation")
    with pytest.raises(ValueError, match="session"):
        simulate(m)
    with pytest.raises(ValueError, match="session"):
        hold.hold(m, ["A"], m.start, m.end, {}, tmp_path)
    assert not list(tmp_path.iterdir())


def test_single_pass_calendar_and_symbols():
    m = Feed()
    original = m.sessions
    expected = simulate(m)
    m.sessions = lambda *args: iter(original(*args))
    assert simulate(m) == expected
    rows = weights.local_prices(m, iter(m.days), iter(m.universe))
    assert len(rows) == 6 and all(set(r) == {"A", "B"} for r in rows.values())


def test_inconsistent_warmup_and_trading_calendar():
    m = Feed()
    original = m.sessions
    m.sessions = lambda a, b: original(a, b)[:-1] if a == m.start else original(a, b)
    with pytest.raises(ValueError, match="inconsistent"):
        study.decisions(m, m.universe, m.start, m.end)


@pytest.mark.parametrize("value", ["False", "True", 0, 1, None])
def test_permission_must_be_boolean(value, tmp_path):
    m = Feed()
    m.schedule = lambda *_: {"schedule_permitted": value}
    for attempt in (lambda: simulate(m),
                    lambda: study.signal(m, "A", m.days[:3]),
                    lambda: hold.hold(m, ["A"], m.start, m.end, {}, tmp_path),
                    lambda: weights.local_prices(m, m.days, m.universe)):
        with pytest.raises(ValueError, match="permission"):
            attempt()


@pytest.mark.parametrize("bad", [{"high": 102}, {"low": 101}, {"high": "NaN"},
                                  {"low": 0}, {"open": -1}, {"close": "Infinity"}])
def test_raw_price_boundaries(bad, tmp_path):
    m = Feed()
    m.bars["A", m.start].update(bad)
    with pytest.raises(ValueError, match="price|OHLC"):
        simulate(m)
    with pytest.raises(ValueError, match="price|OHLC"):
        hold.hold(m, ["A"], m.start, m.end, {}, tmp_path)
    with pytest.raises(ValueError, match="price|OHLC"):
        weights.local_prices(m, m.days, m.universe)


def test_slippage_can_cross_raw_bar_range():
    m = Feed()
    m.bars["A", m.start].update(high=103, low=100)
    z = engine.simulate(m, ["A"], m.start, m.start, lambda _: {},
                        cash=1000, initial_targets={"A": 1}, slippage_bps=500)
    assert z.trades[0].price == Decimal(105)


def test_truncated_weights_with_iterator(tmp_path):
    path = tmp_path / "weights.csv"
    days = Feed.days[3:]
    weights.write_table(path, "date ticker weight", [(days[0], "A", ".1")])
    with pytest.raises(ValueError, match="Expected target"):
        weights.validate_weights(path, iter(days), iter(["A"]))
    weights.write_table(path, "date ticker weight", [(d, "A", ".1") for d in days])
    weights.validate_weights(path, iter(days), iter(["A"]))


@pytest.mark.parametrize("days,symbols", [(Feed.days, ["A", "A"]), (Feed.days, ["B", "A"]),
                                          (Feed.days[::-1], ["A"]), (Feed.days*2, ["A"]),
                                          ([], ["A"]), (Feed.days, []), (Feed.days, [" A"])])
def test_grid_rejects_invalid_axes(days, symbols, tmp_path):
    path = tmp_path / "weights.csv"
    weights.write_table(path, "date ticker weight", [(d, s, "0") for d in days for s in symbols])
    with pytest.raises(ValueError):
        weights.validate_weights(path, days, symbols)
