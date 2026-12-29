"""Regression tests for the independent audit of 5614951."""
from collections import defaultdict
from datetime import date
from decimal import Decimal as D, Inexact, Rounded, localcontext
from pathlib import Path

import pytest

from backtester import lab, study, verify
from backtester.engine import simulate
from backtester.hold import hold
from backtester.report import summarize, weight_changes
from data.cleaning import security_report
from data.market import Market
from data.share_basis import PendingAdjustment, ShareBasis

DAYS = tuple(date(2024, 2, i) for i in (5, 6, 7, 8, 9, 12, 13, 14, 15))


def split(ex, notice, confirmed):
    return dict(security_id="Q", category="split", ratio="4:1", old_face="8", new_face="2",
                factor="4", source_id=str(ex), announcement=str(DAYS[notice]),
                confirmation_session=str(DAYS[confirmed]), ex_date=str(DAYS[ex]),
                eligible="True", identity="resolved", review="", status="ready", series="EQ")


def feed(prices, *, symbols="Q", events=(), disclose=None, days=DAYS):
    days = days[:len(prices)]
    bars, grid = [], {}
    for s in symbols:
        rows = {}
        for day, value in zip(days, prices, strict=True):
            op, close = value if isinstance(value, tuple) else (value, value)
            rows[day] = dict(date=day, symbol=s, frozen=s, isin=s, security_id=s,
                             series="EQ", open=op, close=close, high=max(op, close),
                             low=min(op, close), turnover=1000, volume=1000)
            grid[s, day] = dict(schedule_permitted=True, restriction="",
                                distribution_reset=False, pending_adjustment=False)
        bars.extend(rows.values())
        if disclose and s == "Q":
            out = defaultdict(list)
            book = ShareBasis(rows.values(), events, days[-1], {}, [s], sessions=days)
            schemes = [dict(category="demerger", information_from=days[disclose],
                            ex_date=str(days[2]))]
            security_report(s, s, rows, days, [], book, schemes, {}, {}, {}, out)
            grid.update({(s, r["date"]): r for r in out["coverage"]})
    return Market({s: s for s in symbols}, days, bars, grid, events, [])


@pytest.mark.parametrize("buy,sell,exposed", [(0, 1, False), (0, 2, True), (0, 3, True),
                                             (2, 7, False), (3, 7, False)])
def test_late_distribution_uses_actual_exposure(buy, sell, exposed):
    market = feed([120, 120] + [30]*7, disclose=6)
    seen = []

    def decide(row):
        seen.append(row.day)
        return {"Q": 7 if buy <= DAYS.index(row.day)+1 < sell else 0}

    def run():
        return simulate(market, ["Q"], DAYS[0], DAYS[-1], decide, cash=5000,
                        fee_rate=0, initial_targets={"Q": 7 if buy == 0 else 0})

    if exposed:
        with pytest.raises(ValueError, match="distribution.*2024-02-07"):
            run()
        assert seen == list(DAYS[:6])
    else:
        assert run().days[-1].equity == 5000


def test_disclosed_distribution_rechecked_after_restoration():
    market = feed([480, 120] + [30]*7, events=[split(1, 5, 6)], disclose=4)
    with pytest.raises(ValueError, match="distribution.*2024-02-07"):
        simulate(market, ["Q"], DAYS[0], DAYS[-1], lambda _: {"Q": 0},
                 cash=5000, fee_rate=0, initial_targets={"Q": 7})


def test_late_ex_date_only_becomes_visible_at_disclosure_close():
    market = feed([120, 120] + [30]*7, disclose=6)
    assert not market.status("Q", DAYS[6], opening=True)["distribution_ex_dates"]
    assert market.status("Q", DAYS[6])["distribution_ex_dates"] == (DAYS[2],)


@pytest.mark.parametrize("delay", [1, 2])
@pytest.mark.parametrize("reverse", [True, False])
def test_pending_second_split_stops_before_restored_balance_reaches_strategy(delay, reverse):
    events = [split(2, 4, 5), split(3, 3, 5+delay)]
    market = feed([480, 480, 120] + [30]*6, symbols="QR",
                  events=events[::-1] if reverse else events)
    seen = []

    def decide(row):
        seen.append(row.day)
        return {"Q": 0, "R": int(row.equity < 4000)} if row.day >= DAYS[1] else {}

    with pytest.raises(PendingAdjustment, match="2024-02-08"):
        simulate(market, ["Q", "R"], DAYS[0], DAYS[-1], decide,
                 cash=5000, fee_rate=0, initial_targets={"Q": 7})
    assert seen == list(DAYS[:5])


def test_reentry_does_not_clear_pending_exposure():
    market = feed([480, 480, 120] + [30]*6, events=[split(2, 4, 5), split(3, 3, 6)])
    seen = []

    def decide(row):
        seen.append(row.day)
        return {DAYS[1]: {"Q": 0}, DAYS[4]: {"Q": 1}}.get(row.day, {})

    with pytest.raises(PendingAdjustment, match="2024-02-08"):
        simulate(market, ["Q"], DAYS[0], DAYS[-1], decide,
                 cash=5000, fee_rate=0, initial_targets={"Q": 7})
    assert seen == list(DAYS[:5])


@pytest.mark.parametrize("first,second,expected", [
    ("101.690", "100.0996", "2024-02-06 was INR -15.90"),
    ("98.510", "100.1004", "2024-02-06 was INR +15.90"),
    ("101.690", "100.100", "2024-02-05 was INR +15.90"),
])
def test_lab_ranks_unrounded_changes(tmp_path, first, second, expected):
    market = feed([(100, D(first)), D(second), D(second), 100, 100])
    lab.real_lab(market, "Q", DAYS[0], DAYS[4], tmp_path)
    assert expected in (tmp_path / "observations.txt").read_text()


def test_lab_failure_keeps_previous_result_and_cleans_staging(tmp_path, monkeypatch):
    dest = tmp_path / "submission"

    def run(price, folder=dest):
        return lab.real_lab(feed([price]*5), "Q", DAYS[0], DAYS[4], folder)

    run(100)
    original = {p.name: p.read_bytes() for p in dest.iterdir()}
    with pytest.raises(ValueError, match="Insufficient cash"):
        run(13678)
    market = feed([100]*5)
    history = market.history

    def malformed(*args, **kwargs):
        rows = list(history(*args, **kwargs))
        rows[0] = dict(rows[0], open=-1)
        return rows

    monkeypatch.setattr(market, "history", malformed)
    with pytest.raises(ValueError, match="Bad price"):
        lab.real_lab(market, "Q", DAYS[0], DAYS[4], dest)
    with pytest.raises(ValueError, match="fresh"):
        run(101)
    assert {p.name: p.read_bytes() for p in dest.iterdir()} == original
    real_write = Path.write_text

    def interrupt(path, *args, **kwargs):
        if path.name == "observations.txt":
            raise OSError("simulated write failure")
        return real_write(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", interrupt)
    with pytest.raises(OSError, match="simulated"):
        run(100, tmp_path / "new")
    assert list(tmp_path.iterdir()) == [dest]


@pytest.mark.parametrize("change", [-1, 0, 1])
def test_small_gain_on_large_principal(change):
    capital = 10**30
    market = feed([(capital, capital+change)])
    result = simulate(market, ["Q"], DAYS[0], DAYS[0], lambda _: {}, cash=capital,
                      fee_rate=0, initial_targets={"Q": 1}, intraday=True)
    stats = summarize(result)
    assert stats["win_rate"] == int(change > 0)
    assert stats["total_return"] == result.days[0].daily_return == D(change)/capital
    assert next(study.periods(result))[-1] == D(change)/capital
    assert stats["daily_sharpe_low95"] is stats["daily_sharpe_high95"] is None


def test_tiny_gain_after_partial_exit():
    price = 10**30
    result = simulate(feed([price, price, price+1]), ["Q"], DAYS[0], DAYS[2],
                      lambda row: {"Q": int(row.day == DAYS[0])}, cash=2*price,
                      fee_rate=0, initial_targets={"Q": 2})
    stats = summarize(result)
    assert result.days[-1].realized == stats["closed_trades"] == stats["win_rate"] == 1


def test_tiny_change_preserves_volatility_and_compounding():
    dates = (DAYS[0], date(2026, 2, 5))
    result = simulate(feed([100, 101], days=dates), ["Q"], *dates, lambda _: {},
                      cash=10**30, fee_rate=0, initial_targets={"Q": 1})
    stats = summarize(result)
    assert abs(stats["daily_volatility"] - D("1e-30") / D(2).sqrt()) < D("1e-55")
    assert abs(stats["daily_sharpe"] - 1/D(2).sqrt()) < D("1e-26")
    assert abs(stats["cagr"] - D("1e-30")*D("365.25")/731) < D("1e-56")


def test_interval_and_weight_turnover():
    m = feed([100, 100, 100], symbols="AB")
    result = simulate(m, m.universe, DAYS[0], DAYS[2], lambda _: {"A": 0, "B": 10},
                      cash=1000, fee_rate=0, initial_targets={"A": 10})
    assert weight_changes(result.days) == [D(".5"), 1, 0]
    stats = summarize(result)
    assert stats["mean_weight_turnover"] == D(".5")
    assert stats["daily_sharpe_low95"] is stats["daily_sharpe_high95"] is None
    intraday = simulate(feed([(100, 110), 100]), ["Q"], DAYS[0], DAYS[1], lambda _: {},
                        cash=1000, fee_rate=0, initial_targets={"Q": 1}, intraday=True)
    info = summarize(intraday)
    assert info["turnover"] > 0 and info["mean_weight_turnover"] == 0
    for field, sign in [("daily_sharpe_low95", -1), ("daily_sharpe_high95", 1)]:
        expected = 1/D(2).sqrt() + sign*D("1.96")*D("0.625").sqrt()
        assert abs(info[field]-expected) < D("1e-25")
        with pytest.raises(ValueError, match=field):
            verify.check_metrics({field: 0}, {field: info[field]}, "fixture")


@pytest.mark.parametrize("mode", ["False", [], 0, 1, None])
def test_intraday_requires_bool(mode):
    with pytest.raises(ValueError, match="boolean"):
        simulate(feed([100]), ["Q"], DAYS[0], DAYS[0], lambda _: {}, cash=500, intraday=mode)


@pytest.mark.parametrize("cash", [1, 10**25])
def test_size_before_funding(cash):
    with pytest.raises(ValueError, match="target"):
        simulate(feed([100]), ["Q"], DAYS[0], DAYS[0], lambda _: {},
                 cash=cash, initial_targets={"Q": 10**18+1}, intraday=True)


@pytest.mark.parametrize("scale", [18, 19, 40])
@pytest.mark.parametrize("trap", [True, False])
def test_price_rounding_isolated(scale, trap):
    price = D("100." + "0"*(scale-1) + "1")
    with localcontext() as ctx:
        ctx.traps[Inexact] = ctx.traps[Rounded] = trap
        result = simulate(feed([price]*2), ["Q"], DAYS[0], DAYS[1], lambda _: {},
                          initial_targets={"Q": 1}, fee_rate=0, cash=1000)
        assert result.days[-1].equity == 1000 and ctx.traps[Inexact] == trap


def test_real_lab_forbids_warmup(tmp_path):
    with pytest.raises(ValueError, match="Warm-up"):
        lab.real_lab(None, "Q", date(2021, 12, 18), DAYS[4], tmp_path)
    dates = tuple(date(2021, 12, day) for day in range(20, 25))
    lab.real_lab(feed([100]*5, days=dates), "Q", dates[0], dates[-1], tmp_path)
    assert (tmp_path / "actual.txt").read_text().startswith("2021-12-20")


def test_snapshot_cannot_inflate_sale():
    def decide(row):
        with pytest.raises(TypeError):
            vars(row.positions["Q"])["shares"] = 1000
        return {"Q": 0}

    result = simulate(feed([100, 100]), ["Q"], DAYS[0], DAYS[1], decide,
                      cash=1000, fee_rate=0, initial_targets={"Q": 1})
    assert result.days[-1].cash == 1000 and result.trades[-1].shares == -1


@pytest.mark.parametrize("rate", ["-3", "0", "NaN", "Infinity"])
def test_invalid_normalized_dividends(tmp_path, rate):
    events = [("Q", "dividend", D(rate), "d")]
    with pytest.raises(ValueError, match="amount|precision"):
        hold(feed([100, 100]), ["Q"], DAYS[0], DAYS[1], {DAYS[1]: events}, tmp_path)
    with pytest.raises(ValueError, match="amount|precision"):
        verify.check_events(str(DAYS[1]), events, [], {"Q": 5}, {})


def test_signed_order_priority_and_ties():
    m = feed([10, 10], symbols="FEDCBA")
    r = simulate(m, m.universe, DAYS[0], DAYS[1],
                 lambda _: dict(A=0, B=0, C=0, D=7, E=1, F=1),
                 cash=130, fee_rate=0, initial_targets=dict(A=2, B=9, C=2))
    assert [(t.ticker, t.shares) for t in r.trades if t.day == DAYS[1]] == [
        ("B", -9), ("A", -2), ("C", -2), ("E", 1), ("F", 1), ("D", 7)]
