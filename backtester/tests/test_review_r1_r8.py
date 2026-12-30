"""Adversarial regressions from the follow-up audit of cdf12cb."""
import csv
from datetime import date, timedelta
from decimal import Decimal as D
from fractions import Fraction

import pytest

from backtester import hold, lab, study, weights
from backtester.engine import simulate
from backtester.tests.test_r5 import DAYS, feed, split
from data.share_basis import PendingAdjustment


@pytest.mark.parametrize("offset", range(8))
def test_relabeling_cannot_change_volume_decision(tmp_path, offset):
    # Identical horizons, centered price moves sum to zero. The leading
    # stock's exact 1001/10000 weight buys 1000, which needs 2000 volume.
    moves = [1001, 1415, 378, 1704, 1357, 2788, 1357, -10000]
    path = tmp_path / "prices.csv"
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(weights.FIELDS)
        for i in range(11):
            for j, move in enumerate(moves):
                opening = (D(200) + D(move)/100 if i == 9 else
                           D(100) if i == 10 else D(200))
                limited = i == 10 and j == 0
                close = D(110) if limited else opening
                writer.writerow([date(2025, 1, 1)+timedelta(days=i), (j+offset)%8,
                                 opening, close, opening, close, 1998 if limited else 10**6])
    out = tmp_path / "results"
    assert set(weights.run(out, prices=path).values()) == {D(998360)}
    with (out / "weights.csv").open() as f:
        grid = {r["ticker"]: D(r["weight"]) for r in csv.DictReader(f)
                if r["date"] == "2025-01-10"}
    assert grid == {str((i+offset)%8): min(D(".2"), max(0, D(x)/10000))
                    for i, x in enumerate(moves)}
    with (out / "ledger.csv").open() as f:
        assert all((r["round_trips"], r["skipped"]) == ("6", "1")
                   for r in list(csv.DictReader(f))[-4:])


def test_risk_floor_and_just_below_exact_tick():
    from backtester.allocation import allocate_ticks
    from statistics import variance
    returns = [Fraction(1, 50), Fraction(-1, 50)]*10
    scale2 = Fraction(9, 400)/(252*variance(returns))
    values = dict(A=1, B=9, C=-10)
    target = allocate_ticks(values, values, returns)["A"]
    assert Fraction(target)**2 <= scale2/100 < (Fraction(target)+Fraction(1, 10**12))**2
    below = D("0.0999999999999999999999999999999999999999")
    assert weights.allocate({"A": below, "B": D(".9")})["A"] == D(".099999999999")


def run(m, callback=lambda row: {}, **options):
    kwargs = dict(cash=8000, fee_rate=0, initial_targets={"Q": 4}, pause_on_pending=True)
    return simulate(m, ["Q"], DAYS[0], DAYS[-1], callback, **(kwargs | options))


@pytest.mark.parametrize("mode", ["empty", "confirmed-only", "consistent"])
def test_direct_split_evidence(mode):
    m = feed([120]*2 + [30]*7, events=[split(2, 3, 6)])
    source = m.share_changes
    for d in DAYS:
        m._grid["Q", d]["pending_adjustment"] = None in source("Q", as_of=d).values()

    def changes(s, *, as_of):
        result = dict(source(s, as_of=as_of))
        if mode == "empty":
            return {}
        if mode == "confirmed-only":
            return {k: v for k, v in result.items() if v is not None}
        return result

    m.share_changes = changes
    seen = []

    def decide(row):
        seen.append(row.day)
        return {"Q": 0} if row.day == DAYS[1] else {}

    if mode == "consistent":
        assert run(m, decide).days[-1].equity == 8000
        assert seen == list(DAYS[:4]+DAYS[6:8])
    else:
        with pytest.raises(PendingAdjustment):
            run(m, decide)
        assert seen == list(DAYS[:4])


@pytest.mark.parametrize("bad", ["future", "duplicate", "identity", float("nan"), True, -1, 1.5])
def test_bad_bars_never_fund_trades(tmp_path, bad):
    m = feed([100]*9)
    original = m.history

    def history(*args, **kwargs):
        rows = original(*args, **kwargs)
        if bad == "duplicate":
            return rows*2
        if bad == "future":
            rows[0]["date"] = DAYS[1]
        elif bad == "identity":
            rows[0]["ticker"] = "wrong"
        else:
            rows[0]["volume"] = bad
        return rows

    m.history = history
    with pytest.raises(ValueError):
        run(m, intraday=True)
    with pytest.raises(ValueError):
        hold.hold(m, ["Q"], DAYS[0], DAYS[-1], {}, tmp_path)
    with pytest.raises(ValueError):
        weights.local_prices(m, DAYS, ["Q"])


@pytest.mark.parametrize("symbol", ["Q ", " Q", "", None, " "])
def test_invalid_dividend_key(symbol):
    with pytest.raises(ValueError, match="ticker"):
        hold.validate_boundaries({DAYS[2]: [(symbol, "dividend", 3, "source")]})


def test_study_single_pass_symbols():
    m = feed(list(range(100, 109)))
    for row in m._grid.values():
        row["consecutive_eq"] = 10
    orders = study.decisions(m, iter(["Q"]), DAYS[3], DAYS[-1])
    assert list(orders.values()) == [{"Q": 5}]*6
    result = study.replay(m, iter(["Q"]), DAYS[3], DAYS[-1], orders, intraday=True)
    assert len(result.trades) == 12


@pytest.mark.parametrize("first", [3, -10])
def test_duplicate_targets(first):
    m = feed([100]*9)
    pairs = [("Q", first), ("Q", 3)]
    with pytest.raises(ValueError):
        run(m, initial_targets=iter(pairs))
    with pytest.raises(ValueError):
        run(m, lambda row: pairs)


def test_lab_unterminated_price(tmp_path):
    f = tmp_path / "lab.csv"
    f.write_text("date,open,close\n" + "".join(f"{d},10,10\n" for d in DAYS[:4])
                 + f'{DAYS[4]},10,"10')
    with pytest.raises(csv.Error):
        lab.read_prices(f)


@pytest.mark.parametrize("digit, expected", [("0", 0), ("1", 5)])
def test_three_closes_at_precision_limit(digit, expected):
    m = feed([100]*9)
    m._grid["Q", DAYS[2]]["consecutive_eq"] = 3
    values = [D(10**25)]*2 + [D(str(10**25)+"."+"0"*39+digit)]
    m.history = lambda *a, **kw: [dict(date=d, ticker="Q", close=x, volume=1)
                                  for d, x in zip(DAYS[:3], values)]
    assert study.signal(m, "Q", DAYS[:3]) == expected


def test_cached_pre_notice_map_cannot_mask_later_split():
    m = feed([120]*2 + [30]*7, events=[split(2, 3, 6)])
    stale = m.share_changes("Q", as_of=DAYS[1])
    m.share_changes = lambda s, **kw: stale
    with pytest.raises(PendingAdjustment):
        run(m, lambda row: {"Q": 0} if row.day == DAYS[1] else {})


def test_adjusted_lookback_checks_earliest_identity():
    m = feed([110, 100]+[90]*7)
    m._grid["Q", DAYS[2]]["consecutive_eq"] = 3
    original = m.history

    def swapped(*args, **kw):
        rows = original(*args, **kw)
        if kw.get("adjusted"):
            rows[0].update(ticker="OTHER", close=1)
        return rows

    m.history = swapped
    with pytest.raises(ValueError, match="security"):
        study.signal(m, "Q", DAYS[:3])
    with pytest.raises(ValueError, match="security"):
        run(m)


def test_case_mismatch_cannot_hide_owned_dividend(tmp_path):
    m = feed([100]*9)
    events = {DAYS[1]: [("q", "dividend", 3, "id")]}
    with pytest.raises(ValueError, match="ticker"):
        hold.hold(m, ["Q"], DAYS[0], DAYS[-1], events, tmp_path)
    with pytest.raises(ValueError, match="ticker"):
        study.dividend_report(run(m), events, tmp_path)
    assert hold.validate_boundaries(events, symbols=["q"])[DAYS[1]][0][0] == "q"
