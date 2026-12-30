"""A known ex-date with an undisclosed factor suspends decisions until confirmation."""
from decimal import Decimal as D

import pytest

from backtester.engine import simulate
from backtester.tests.test_r5 import DAYS, feed, split
from data.share_basis import PendingAdjustment


def market(*, bonus=False, confirmed=5):
    terms = split(2, 0, confirmed)
    if bonus:
        terms.update(category="bonus", ratio="3:1")
    m = feed([120]*2 + [30]*7, events=[terms])
    for day in DAYS[2:confirmed]:
        m._grid["Q", day]["pending_adjustment"] = True
    return m


def run(m, decide, end=DAYS[-1], **kwargs):
    return simulate(m, ["Q"], DAYS[0], end, decide, cash=2000,
                    initial_targets={"Q": 5}, **kwargs)


@pytest.mark.parametrize("bonus", [False, True])
@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("pause", [False, True])
def test_resume_only_when_holdings_and_cost_are_known(bonus, legacy, pause):
    m = market(bonus=bonus)
    if legacy:
        m.share_changes = None
    seen = {}

    def decide(row):
        seen[row.day] = row
        return {"Q": 0} if row.day == DAYS[5] else {}

    result = run(m, decide, pause_on_pending=pause)
    assert tuple(seen) == DAYS[:2] + DAYS[5:-1]
    assert result.paused_closes == DAYS[2:5]
    assert seen[DAYS[1]].positions["Q"].shares == 5
    assert seen[DAYS[5]].positions["Q"].shares == 20
    assert seen[DAYS[5]].positions["Q"].cost == D("600.6")
    assert all(row.equity == D("1999.4") for row in result.days[:6])
    assert [(t.day, t.shares) for t in result.trades] == [(DAYS[0], 5), (DAYS[6], -20)]
    assert result.days[-1].cash == D("1998.8")
    assert result.days[-1].realized == D("-1.2")


def test_ex_open_exit_preserves_actual_fills_and_restores_only_residual():
    r = run(market(), lambda day: {"Q": 0} if day.day == DAYS[1] else {}, fee_rate=0)
    assert [t.shares for t in r.trades] == [5, -5]
    assert r.days[-1].positions["Q"].shares == 15
    assert r.days[-1].cash == 1550 and r.days[-1].equity == 2000
    assert r.paused_closes == DAYS[2:5]


def test_buying_at_ex_open_is_not_eligible():
    m = market()
    r = simulate(m, ["Q"], DAYS[0], DAYS[-1],
                 lambda row: {"Q": 5} if row.day == DAYS[1] else {}, cash=2000)
    assert r.days[-1].positions["Q"].shares == 5 and not r.paused_closes


@pytest.mark.parametrize("confirmation", [(5, 6), (6, 5), (6, 6)])
def test_overlapping_disclosed_changes_resume_after_both_confirm(confirmation):
    events = [split(2, 0, confirmation[0]), split(3, 1, confirmation[1])]
    m = feed([480]*2+[120]+[30]*6, events=events)
    seen = []
    r = simulate(m, ["Q"], DAYS[0], DAYS[-1], lambda row: seen.append(row) or {},
                 initial_targets={"Q": 2}, cash=2000, fee_rate=0)
    assert [v.day for v in seen] == list(DAYS[:2]+DAYS[6:-1])
    assert r.paused_closes == DAYS[2:6]
    assert [row.positions["Q"].shares for row in r.days] == [2, 2, 8]+[32]*6
    assert all(row.equity == 2000 for row in r.days)
    assert seen[2].positions["Q"].shares == 32


def test_unresolved_end_cannot_publish_and_confirmation_at_end_restates():
    seen = []
    with pytest.raises(PendingAdjustment, match="Unconfirmed"):
        run(market(), lambda row: seen.append(row.day) or {}, end=DAYS[4])
    assert seen == list(DAYS[:2])
    r = run(market(), lambda _: {}, end=DAYS[5])
    assert r.days[-1].positions["Q"].shares == 20


def test_changed_future_confirmation_cannot_affect_earlier_orders():
    views = []
    for confirmation in (4, 7):
        seen = []
        r = run(market(confirmed=confirmation), lambda row: seen.append(row) or {})
        assert seen[2].day == DAYS[confirmation]
        views.append((seen[:2], r.trades))
    assert views[0] == views[1]


def test_late_disclosure_pauses_continuous_holder_only_from_notice():
    m = feed([120]*2+[30]*7, events=[split(2, 3, 6)])
    seen = []
    r = run(m, lambda row: seen.append(row) or {}, fee_rate=0)
    assert [row.day for row in seen] == list(DAYS[:4]+DAYS[6:8])
    assert seen[3].positions["Q"].shares == 5 and seen[3].equity == 1550
    assert r.paused_closes == DAYS[4:6]
    assert seen[4].positions["Q"].shares == 20 and seen[4].equity == 2000
    assert all(row.equity == 2000 for row in r.days)


def test_incomplete_evidence_still_stops_before_callback():
    m = market()
    original = m.history

    def incomplete(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except PendingAdjustment:
            raise PendingAdjustment("missing factor history") from None

    m.history = incomplete
    with pytest.raises(PendingAdjustment, match="missing factor history"):
        run(m, lambda _: {})


def test_pause_is_portfolio_wide_and_does_not_reuse_orders():
    m = feed([120]*2+[30]*7, symbols="QR", events=[split(2, 0, 5)])
    seen = []

    def decide(row):
        seen.append(row.day)
        return {"R": 2} if row.day == DAYS[1] else {"R": 0}

    r = simulate(m, ["Q", "R"], DAYS[0], DAYS[-1], decide, cash=2000,
                 fee_rate=0, initial_targets={"Q": 5})
    assert seen == list(DAYS[:2] + DAYS[5:-1])
    assert [(t.day, t.shares) for t in r.trades if t.ticker == "R"] == [
        (DAYS[2], 2), (DAYS[6], -2)]
