"""Require consistent raw quotes, adjusted windows and reviewed event terms."""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from backtester import hold, lab, study, verify, weights
from backtester.engine import simulate
from backtester.tests.test_r5 import DAYS, feed, split
from data.portfolio_terms import SCHEMES


def change_adjusted(market, index, **changes):
    original = market.history

    def history(symbol, start, *, as_of, adjusted=False):
        rows = original(symbol, start, as_of=as_of, adjusted=adjusted)
        if adjusted and symbol == "Q":
            rows[index] = dict(rows[index], **changes)
        return rows

    market.history = history


@pytest.mark.parametrize("index, changes", [
    (-1, dict(high=101, close=101)),
    (0, dict(low=98, close=98)),
    (1, dict(open=99, low=99)),
    (1, dict(high=102)),
    (-1, dict(volume=0)),
    (0, dict(isin="OTHER")),
    (0, dict(open=50, high=50, low=50, close=50, volume=2000, factor=2)),
])
def test_consistent_candle_must_still_agree_with_source(index, changes):
    m = feed([100]*3)
    m._grid["Q", DAYS[2]]["consecutive_eq"] = 3
    assert study.signal(m, "Q", DAYS[:3]) == 0
    change_adjusted(m, index, **changes)
    with pytest.raises(ValueError, match="disagree|adjustment factor"):
        study.signal(m, "Q", DAYS[:3])


@pytest.mark.parametrize("mode", ["current", "past", "cached"])
def test_disagreement_cannot_turn_flat_prices_into_twenty_percent_weight(mode):
    days = tuple(date(2024, 2, 1) + timedelta(days=i) for i in range(10))
    m = feed([100]*10, symbols="QR", days=days)
    for symbol in "QR":
        m._grid[symbol, days[-1]]["consecutive_eq"] = 10
    bars = weights.local_prices(m, days, "QR")
    assert not any(weights.allocate(weights.signals("QR", bars, days, m)["blend"]).values())
    if mode == "cached":
        bars[days[-1]]["Q"] = (100, 99, 1000)
    elif mode == "past":
        change_adjusted(m, 0, low=99, close=99)
    else:
        change_adjusted(m, -1, high=101, close=101)
    with pytest.raises(ValueError, match="disagree|changed"):
        weights.signals("QR", bars, days, m)


def test_real_lab_and_held_shares_reject_coherent_wrong_prices(tmp_path):
    m = feed([100]*5)
    change_adjusted(m, 0, high=101, close=101)
    with pytest.raises(ValueError, match="disagree"):
        lab.real_lab(m, "Q", DAYS[0], DAYS[4], tmp_path / "lab")
    assert not (tmp_path / "lab").exists()
    with pytest.raises(ValueError, match="disagree"):
        simulate(m, ["Q"], DAYS[0], DAYS[4], lambda _: {}, cash=1000, initial_targets={"Q": 5})


def test_confirmed_split_rounding_and_prior_date_use_the_correct_basis():
    # 100.000000000000000003 / 4 publishes at 25.000000000000000001.
    m = feed([Decimal("100.000000000000000003"), 25, 26], events=[split(1, 0, 2)])
    m._grid["Q", DAYS[2]]["consecutive_eq"] = 3
    assert study.signal(m, "Q", DAYS[:3]) == 5
    change_adjusted(m, 0, close=25, low=25)
    with pytest.raises(ValueError, match="disagree"):
        study.signal(m, "Q", DAYS[:3])


MINDTREE = next(s for s in SCHEMES if s.origin == "MINDTREE")
EX = date.fromisoformat(MINDTREE.suspension)


def check_merger(scheme, units, expected):
    terms = [(scheme.origin, scheme.category, scheme, scheme.event_id)]
    journal = [dict(ticker=scheme.origin, type=scheme.category, source=scheme.event_id,
                    before="5", after="0", gross_dividend="0")]
    verify.check_events(str(EX), terms, journal, units, expected)


def test_original_terms_and_an_equal_copy_preserve_entitlement():
    units, expected = {"MINDTREE": 5}, {}
    check_merger(replace(MINDTREE, legs=(replace(MINDTREE.legs[0]),)), units, expected)
    assert not units
    assert expected == {(MINDTREE.event_id, "primary"): Fraction(73, 20)}


@pytest.mark.parametrize("updates", [
    dict(ratio="2:1"), dict(isin="WRONG"), dict(ticker="OTHER"),
    dict(fraction_policy="discard"), dict(listing="2022-12-06"),
])
def test_same_id_does_not_authorize_modified_terms(updates, tmp_path):
    changed = replace(MINDTREE, legs=(replace(MINDTREE.legs[0], **updates),))
    assert changed.event_id == MINDTREE.event_id
    days = (EX - timedelta(days=1), EX, EX + timedelta(days=1))
    m = feed([100]*3, symbols=["MINDTREE"], days=days)
    terms = {EX: [("MINDTREE", "merger", changed, changed.event_id)]}
    with pytest.raises(ValueError, match="altered scheme"):
        hold.hold(m, ["MINDTREE"], days[0], days[-1], terms, tmp_path)
    assert not list(tmp_path.iterdir())
    units, expected = {"MINDTREE": 5}, {}
    with pytest.raises(ValueError, match="altered scheme"):
        check_merger(changed, units, expected)
    assert units == {"MINDTREE": 5} and not expected


@pytest.mark.parametrize("kind", ["split", "dividend"])
def test_catalogue_id_cannot_be_relabelled_as_a_simple_action(kind):
    terms = [("MINDTREE", kind, 2, MINDTREE.event_id)]
    with pytest.raises(ValueError, match="Wrong scheme"):
        verify.check_events(str(EX), terms, [], {}, {})
