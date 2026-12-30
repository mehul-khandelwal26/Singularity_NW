"""Reject contradictory data before it changes signals, claims or benchmark trades."""
from datetime import date, timedelta
from fractions import Fraction

import pytest

from backtester import hold, lab, study, verify, weights
from backtester.engine import simulate
from backtester.portfolio import MAX_SHARES
from backtester.quotes import check_adjusted
from backtester.tests.test_r5 import DAYS, feed
from backtester.tests.test_study import Feed
from data.portfolio_terms import SCHEMES


def corrupt_adjusted_close(market, ticker, price):
    history = market.history

    def read(symbol, *args, **kwargs):
        rows = history(symbol, *args, **kwargs)
        if symbol == ticker and kwargs.get("adjusted"):
            rows[-1] = dict(rows[-1], close=price)
        return rows

    market.history = read


def test_impossible_adjusted_close_cannot_turn_flat_signal_into_buy():
    m = feed([100, 100, 95])
    m._grid["Q", DAYS[2]]["consecutive_eq"] = 3
    assert study.signal(m, "Q", DAYS[:3]) == 0
    corrupt_adjusted_close(m, "Q", 120)
    with pytest.raises(ValueError, match="Impossible OHLC"):
        study.signal(m, "Q", DAYS[:3])


def test_impossible_adjusted_close_cannot_create_weight():
    days = tuple(date(2024, 1, 1) + timedelta(days=i) for i in range(10))
    m = feed([100]*10, symbols="AB", days=days)
    for symbol in "AB":
        m._grid[symbol, days[-1]]["consecutive_eq"] = 10
    bars = weights.local_prices(m, days, "AB")
    assert not any(weights.allocate(weights.signals("AB", bars, days, m)["blend"]).values())
    corrupt_adjusted_close(m, "A", 101)
    with pytest.raises(ValueError, match="Impossible OHLC"):
        weights.signals("AB", bars, days, m)


def test_lab_and_overnight_carry_check_adjusted_prices(tmp_path):
    m = feed([100]*5)
    corrupt_adjusted_close(m, "Q", 99)
    with pytest.raises(ValueError, match="Impossible OHLC"):
        lab.real_lab(m, "Q", DAYS[0], DAYS[4], tmp_path / "lab")
    assert not (tmp_path / "lab").exists()
    with pytest.raises(ValueError, match="Impossible OHLC"):
        simulate(m, ["Q"], DAYS[0], DAYS[4], lambda view: {},
                 cash=1000, initial_targets={"Q": 5})


@pytest.mark.parametrize("bad", [dict(low=101), dict(high=99), dict(open=0),
                                 dict(close="NaN"), dict(factor=True), dict(factor=0),
                                 dict(volume=Fraction(-1, 2))])
def test_close_only_adapters_check_supplied_fields(bad):
    m = Feed()
    row = dict(close=100, volume=Fraction(3, 2), factor=Fraction(3, 2))
    assert check_adjusted(m, "A", m.days[0], row, m.end) == 100
    with pytest.raises(ValueError):
        check_adjusted(m, "A", m.days[0], row | bad, m.end)


@pytest.mark.parametrize("fault", ["ticker", "category", "source", "date", "terms"])
def test_invalid_scheme_rejected_by_ledger_and_verifier(fault, tmp_path):
    scheme = next(s for s in SCHEMES if s.origin == "MINDTREE")
    days = tuple(date(2022, 11, d) for d in (22, 23, 24))
    day = days[2] if fault == "date" else days[1]
    ticker = "RELIANCE" if fault == "ticker" else scheme.origin
    kind = "demerger" if fault == "category" else scheme.category
    source = "unknown" if fault == "source" else scheme.event_id
    terms = [(ticker, kind, None if fault == "terms" else scheme, source)]
    m = feed([100]*3, symbols=[ticker], days=days)
    with pytest.raises(ValueError, match="Wrong scheme"):
        hold.hold(m, [ticker], days[0], days[-1], {day: terms}, tmp_path)
    assert not list(tmp_path.iterdir())
    units, claims = {ticker: 5}, {}
    with pytest.raises(ValueError, match="Wrong scheme"):
        verify.check_events(str(day), terms, [], units, claims)
    assert units == {ticker: 5} and not claims


def test_validate_events_before_filtering_for_current_holdings():
    scheme = next(s for s in SCHEMES if s.origin == "MINDTREE")
    day = "2022-11-23"
    with pytest.raises(ValueError, match="Wrong scheme"):
        verify.check_events(day, [("OTHER", "merger", scheme, scheme.event_id)], [], {}, {})
    with pytest.raises(ValueError, match="share factor"):
        verify.check_events(day, [("OTHER", "split", scheme, scheme.event_id)], [], {}, {})
    with pytest.raises(ValueError, match="Repeated"):
        verify.check_events(day, [("OTHER", "split", 2, "same"),
                                  ("OTHER", "dividend", 1, "same")], [], {}, {})


@pytest.mark.parametrize("bad", [-1, "", False, 7.5, MAX_SHARES + 1])
@pytest.mark.parametrize("baseline", [False, True])
def test_invalid_replay_target_cannot_become_a_baseline_purchase(bad, baseline):
    m = Feed()
    for day in m.days[2:5]:
        plans = study.decisions(m, ["A"], m.start, m.end)
        plans[day]["A"] = bad
        with pytest.raises(ValueError, match="Invalid target for A"):
            study.replay(m, ["A"], m.start, m.end, plans, intraday=True, baseline=baseline)


def test_unavailable_and_flat_targets_have_distinct_baseline_behavior():
    m = Feed()
    plans = {day: {"A": target, "B": 5}
             for day, target in zip(m.days[2:5], (None, 0, 2), strict=True)}
    for baseline, expected in [(False, [(m.end, 2)]), (True, [(m.days[4], 5), (m.end, 5)])]:
        result = study.replay(m, ["A"], m.start, m.end, plans, intraday=True, baseline=baseline)
        assert [(t.day, t.shares) for t in result.trades if t.shares > 0] == expected
