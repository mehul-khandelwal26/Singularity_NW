"""Independent audit of f1c1e9d, including older market adapters."""
from datetime import date
from decimal import Decimal as D, localcontext

import pytest

from backtester import overnight, study, verify
from backtester.engine import simulate
from backtester.report import summarize, weight_changes
from backtester.tests.test_r5 import DAYS, feed, split
from data.share_basis import PendingAdjustment


def exit_at_ex(market, decide=None):
    return simulate(market, ["Q"], DAYS[0], DAYS[-1], decide or exit_order,
                    cash=8000, initial_targets={"Q": 4}, fee_rate=0)


def exit_order(row):
    return {"Q": 0} if row.day == DAYS[1] else {}


@pytest.mark.parametrize("dates", [None, (), [], ["bad"], [DAYS[8]], [date(2024, 2, 10)]])
def test_reset_requires_usable_ex_dates(dates):
    m = feed([90, 90]+[40]*7, disclose=6)
    cell = m._grid["Q", DAYS[6]]
    if dates is None:
        del cell["distribution_ex_dates"]
    else:
        cell["distribution_ex_dates"] = dates
    with pytest.raises(ValueError, match="distribution dates"):
        exit_at_ex(m)


def test_two_distributions_reported_at_once():
    m = feed([90, 90]+[40]*7, disclose=6)
    m._grid["Q", DAYS[6]]["distribution_ex_dates"] = [DAYS[4], DAYS[2]]
    with pytest.raises(ValueError, match=str(DAYS[2])):
        exit_at_ex(m)
    # A sale one day before both events really does close the position.
    assert exit_at_ex(m, lambda _: {"Q": 0}).days[-1].equity == 8000


@pytest.mark.parametrize("legacy", [False, True])
def test_overlapping_notices_never_publish_stale_equity(legacy):
    m = feed([240, 240, 60]+[15]*6, events=[split(2, 3, 6), split(3, 4, 8)])
    if legacy:
        m.share_changes = None
    seen = []

    def decide(row):
        seen.append(row.day)
        return exit_order(row)

    with pytest.raises(PendingAdjustment, match=str(DAYS[3])):
        exit_at_ex(m, decide)
    assert seen == list(DAYS[:6])
    assert exit_at_ex(m, lambda _: {"Q": 0}).days[-1].equity == 8000


def test_legacy_unknown_pending_does_not_guess_or_run_callback(monkeypatch):
    m = feed([90]*9)
    m.share_changes = None
    history = m.history
    seen = []

    def blocked(ticker, start, *, as_of, adjusted=False):
        if adjusted and as_of == DAYS[4]:
            raise PendingAdjustment("No boundaries available")
        return history(ticker, start, as_of=as_of, adjusted=adjusted)

    monkeypatch.setattr(m, "history", blocked)
    with pytest.raises(PendingAdjustment, match="No boundaries"):
        exit_at_ex(m, lambda r: seen.append(r.day) or exit_order(r))
    assert seen[-1] == DAYS[3]


@pytest.mark.parametrize("legacy", [True, False])
def test_second_confirmation_first_replays_both_changes(legacy):
    m = feed([240, 240, 60]+[15]*6, events=[split(2, 5, 7), split(3, 3, 5)])
    if legacy:
        m.share_changes = None
    r = exit_at_ex(m)
    assert [t.shares for t in r.trades] == [4, -4]
    assert r.days[-1].positions["Q"].shares == 48
    assert r.days[-1].equity == 8000


def test_strategy_has_no_references_to_the_journal():
    def corrupt(row):
        if row.positions:
            with pytest.raises(TypeError):
                row.positions["Q"] = None
            object.__setattr__(row.positions["Q"], "shares", 123)
            object.__setattr__(row, "positions", {})
            object.__setattr__(row, "equity", D(0))
        return exit_order(row)

    m = feed([90]*9)
    untouched = exit_at_ex(m)
    result = exit_at_ex(m, corrupt)
    assert result == untouched and result.trades[-1].shares == -4
    assert summarize(result) == summarize(untouched)
    with pytest.raises(ValueError, match="Unresolved distribution"):
        exit_at_ex(feed([90, 90]+[40]*7, disclose=6), corrupt)


@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_near_equal_returns_and_stock_weights(delta):
    base = 10**32
    m = feed([(base, 2*base), 4*base+delta])
    r = simulate(m, ["Q"], DAYS[0], DAYS[1], lambda _: {}, cash=base,
                 initial_targets={"Q": 1}, fee_rate=0)
    stats = summarize(r)
    assert stats["daily_volatility"] == abs(delta) / (D(2)*base*D(2).sqrt())
    assert (stats["daily_sharpe"] is None) == (delta == 0)
    assert (stats["daily_sharpe_low95"] is None) == (delta == 0)
    assert (r.days[0].daily_return == r.days[1].daily_return) == (delta == 0)
    m = feed([base, base+delta])
    r = simulate(m, ["Q"], DAYS[0], DAYS[1], lambda _: {}, cash=2*base,
                 initial_targets={"Q": 1}, fee_rate=0)
    assert weight_changes(r.days)[1] == D(abs(delta))/(4*(2*base+delta))


@pytest.mark.parametrize("credit", ["2", "1e-40"])
def test_exact_income_on_large_capital(credit, tmp_path):
    principal = 10**34
    r = simulate(feed([40]*2), ["Q"], DAYS[0], DAYS[1], lambda _: {"Q": 0},
                 cash=principal, fee_rate=0, initial_targets={"Q": 4})
    info = study.dividend_report(r, {DAYS[1]: [("Q", "dividend", D(credit), "a")]}, tmp_path)
    with localcontext(prec=128):
        assert info["gross_final"] - principal == 4*D(credit) == info["dividends"]


def test_small_basket_preserves_tiny_dividend(tmp_path, monkeypatch):
    monkeypatch.setattr(overnight, "supporting_prices", lambda: {})
    monkeypatch.setattr(overnight, "supplementary_income", lambda events: {})
    monkeypatch.setattr(overnight.bse, "prices", lambda: {})
    initial = 10**34
    with localcontext(prec=128):
        final = initial + D("1e-40")
    study.write_table(tmp_path / "claims.csv", "event leg", [])
    study.write_table(tmp_path / "marks.csv", "date ticker units series close",
                      [(d, "Q", 1, "EQ", 1) for d in DAYS[:2]])
    study.write_table(tmp_path / "equity.csv", "date cash accrued_dividends equity",
                      [(DAYS[0], initial-1, 0, initial), (DAYS[1], initial-1, "1e-40", final)])
    info = overnight.resolve(tmp_path, {}, initial)
    assert info["final"] == final and info["total_return"] == D("1e-74")


@pytest.mark.parametrize("value", [0, -1, D("NaN"), D("Infinity")])
def test_recipient_checks_each_component_before_summing(value):
    with pytest.raises(ValueError, match="amount|precision"):
        overnight.supplementary_income({DAYS[0]: [("LTI", "dividend", 10, "first"),
                                                   ("LTI", "dividend", value, "other")]})


@pytest.mark.parametrize("initial", [0, 4])
def test_duplicate_dividend_even_on_exit_or_without_position(initial, tmp_path):
    r = simulate(feed([40]*3), ["Q"], DAYS[0], DAYS[2], lambda _: {"Q": 0},
                 cash=8000, fee_rate=0, initial_targets={"Q": initial})
    a = ("Q", "dividend", 2, "a")
    for events in ({DAYS[1]: [a, a]}, {DAYS[1]: [a], DAYS[2]: [a]}):
        with pytest.raises(ValueError, match="Repeated"):
            study.dividend_report(r, events, tmp_path)
    events = {DAYS[1]: [a, ("Q", "dividend", 2, "b")]}
    assert study.dividend_report(r, events, tmp_path)["dividends"] == 4*initial


@pytest.mark.parametrize("side", [-1, 1])
def test_verify_unit_price_before_multiplication(tmp_path, side):
    when = str(DAYS[0])
    with localcontext(prec=64):
        price = D(717) + side*D("1e-28")
    study.write_table(tmp_path / "entries.csv", "date ticker shares price fee",
                      [(when, "Q", 5, price, "3.585")])
    info = dict(overnight_all={}, first=when, last=when, sessions=1, cash=8000, shares=5)
    with pytest.raises(ValueError, match="Bad opening holding"):
        verify.check_overnight(tmp_path, {(when, "Q"): {"open": "717.00"}}, info, terms={})
