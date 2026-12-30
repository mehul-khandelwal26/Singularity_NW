"""Regression cases for the independent audit of cdf12cb."""
import csv
from datetime import date, timedelta
from decimal import Decimal as D, localcontext

import pytest

from backtester import hold, overnight, study, weights
from backtester.engine import simulate
from backtester.tests.test_r5 import DAYS, feed, split
from data.share_basis import PendingAdjustment


def scenario(tmp_path, count, first, seventh, execution="10", perturb=False):
    source = tmp_path / "prices.csv"
    with source.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(weights.FIELDS)
        for i in reversed(range(12)):
            for k in reversed(range(count)):
                px = execution if i == 10 else "10"
                if k == 0:
                    px = {0: first, 7: seventh}.get(i, px)
                if perturb and k == 1 and i == 7:
                    px = "10." + "0"*39 + "1"
                writer.writerow([date(2025, 1, 1) + timedelta(days=i), str(k),
                                 px, px, px, px, 10**6])
    return source


@pytest.mark.parametrize("count,first", [(2, 11), (30, 12), (60, 11), (72, 11)])
def test_opposing_momentum_is_cash(tmp_path, count, first):
    path = scenario(tmp_path, count, first, 7)
    out = tmp_path / "result"
    totals = weights.run(out, prices=path)
    with (out / "weights.csv").open() as f:
        rows = [r for r in csv.DictReader(f) if r["date"] == "2025-01-10"]
    assert len(rows) == count and all(D(r["weight"]) == 0 for r in rows)
    with (out / "ledger.csv").open() as f:
        trade_day = next(r for r in csv.DictReader(f)
                         if r["date"] == "2025-01-11" and r["model"] == "selected")
    assert int(trade_day["round_trips"]) == 0 and D(trade_day["fees"]) == 0
    assert D(trade_day["final"]) == weights.CASH
    assert totals["short"] < weights.CASH


def test_opposite_nonbinary_panels_and_real_small_difference(tmp_path):
    # Reversing an affine transform must negate every standardized value.
    a = {"X": D("1.1"), "Y": D("-0.3"), "Z": D("7.9")}
    b = {s: 5 - 3*x for s, x in reversed(list(a.items()))}
    assert weights.standardize(b) == {s: -x for s, x in weights.standardize(a).items()}
    bars = weights.read_prices(scenario(tmp_path, 5, 12, 7, perturb=True))
    panel = weights.signals(list("43210"), bars, sorted(bars)[:10], None)
    assert max(weights.allocate(panel["blend"]).values()) > 0


@pytest.mark.parametrize("suffix", ["0"*40, "0"*39+"1"])
def test_fee_precision_survives_next_open(tmp_path, suffix):
    price = "10." + suffix
    path = scenario(tmp_path, 2, 9, 7, price)
    result = weights.run(tmp_path / "out", prices=path)
    with localcontext(prec=100):
        expected = weights.CASH - 19980 * D(price) * D(".002")
    assert result["selected"] == expected


def run_exit(market, callback, **kwargs):
    return simulate(market, ["Q"], DAYS[0], DAYS[-1], callback,
                    initial_targets={"Q": 4}, cash=8000, fee_rate=0, **kwargs)


@pytest.mark.parametrize("factory", [iter, tuple, list])
def test_single_pass_terms_and_ex_open_sale(factory, tmp_path):
    market = feed([40]*9)
    result = run_exit(market, lambda row: {"Q": 0})
    def terms():
        return {DAYS[1]: factory([("Q", "dividend", "1.5", "one"),
                                  ("Q", "dividend", ".5", "two")])}
    assert study.dividend_report(result, terms(), tmp_path)["gross_final"] == 8008
    basket = hold.hold(market, ["Q"], DAYS[0], DAYS[-1], terms(), tmp_path,
                       cash=8000, shares=4, fee_rate=0)
    assert basket["dividends"] == 8 and basket["events"] == 2
    changes = {DAYS[1]: factory([("Q", "split", 2, "split")])}
    with pytest.raises(ValueError, match="Unresolved"):
        study.dividend_report(result, changes, tmp_path)


def test_generator_preserves_pre_change_dividend(tmp_path):
    terms = iter([("Q", "split", 2, "s"), ("Q", "dividend", 2, "d")])
    basket = hold.hold(feed([40]+[20]*8), ["Q"], DAYS[0], DAYS[-1],
                       {DAYS[1]: terms}, tmp_path, cash=8000, shares=4, fee_rate=0)
    assert basket["final"] == 8008 and basket["events"] == 2


@pytest.mark.parametrize("value", ["1__0", "_2", "3_", "1_._2", " 7", "７", "1e_2", "2\n"])
def test_no_permissive_decimal_coercion(value, tmp_path):
    def events():
        return {DAYS[2]: iter([("LTI", "dividend", 3, "a"),
                               ("LTI", "dividend", value, "b")])}
    with pytest.raises(ValueError, match="amount"):
        overnight.supplementary_income(events())
    with pytest.raises(ValueError, match="amount"):
        hold.hold(feed([40]*9), ["Q"], DAYS[0], DAYS[-1], events(), tmp_path)
    path = scenario(tmp_path, 2, value, 7)
    with pytest.raises(ValueError):
        weights.run(tmp_path / "bad", prices=path)
    assert not (tmp_path / "bad").exists()


@pytest.mark.parametrize("source", ["a", "a ", " a", "", None])
def test_source_integrity_before_eligibility(source, tmp_path):
    def terms():
        return {DAYS[1]: iter([("Q", "dividend", 1, "a")]),
                DAYS[6]: iter([("LTI", "dividend", 1, source)])}
    with pytest.raises(ValueError, match="source"):
        overnight.supplementary_income(terms())
    with pytest.raises(ValueError, match="source"):
        study.dividend_report(run_exit(feed([40]*9), lambda _: {"Q": 0}), terms(), tmp_path)


def test_partial_pending_map_stops_before_callback():
    m = feed([240, 240, 60]+[15]*6, events=[split(2, 3, 6), split(3, 4, 8)])
    m.share_changes = None
    original = m.history
    def subset(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except PendingAdjustment as exc:
            pending = {d: v for d, v in exc.changes.items() if v is None}
            raise PendingAdjustment("incomplete", changes=pending) from exc
    m.history = subset
    seen = []
    with pytest.raises(PendingAdjustment, match="incomplete"):
        run_exit(m, lambda row: seen.append(row.day) or ({"Q": 0} if row.day == DAYS[1] else {}))
    assert seen == list(DAYS[:4])


@pytest.mark.parametrize("legacy", [True, False])
@pytest.mark.parametrize("pause", [True, False])
def test_provisional_exit_and_safe_resumption(legacy, pause):
    m = feed([120, 120]+[30]*7, events=[split(2, 3, 6)])
    if legacy:
        m.share_changes = None
    seen = {}
    def callback(row):
        seen[row.day] = row
        return {"Q": 0} if row.day == DAYS[1] else {}
    result = run_exit(m, callback, pause_on_pending=pause)
    for day in DAYS[4:6]:
        if pause:
            assert day not in seen
        else:
            assert seen[day].pending_adjustments == (("Q", DAYS[2]),)
    assert not seen[DAYS[6]].pending_adjustments
    assert seen[DAYS[6]].positions["Q"].shares == 12
    assert result.days[-1].equity == 8000 and [t.shares for t in result.trades] == [4, -4]


def test_disappearing_pending_boundary_cannot_clear_exposure():
    m = feed([120, 120]+[30]*7, events=[split(2, 3, 6)])
    original = m.share_changes
    m.share_changes = lambda symbol, **kw: ({} if kw["as_of"] == DAYS[5]
                                            else original(symbol, **kw))
    with pytest.raises(PendingAdjustment):
        run_exit(m, lambda row: {"Q": 0} if row.day == DAYS[1] else {})


def test_historical_audit_can_stage_outside_checkout(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from backtester.tests import historical_audit as audit

    source = tmp_path / "external"
    source.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(audit.study, "load", lambda: object())

    def exit_result(market, symbols, *args, **kwargs):
        price = {"JUBLFOOD": "99797.425", "RELIANCE": "99951.02225"}[symbols[0]]
        return SimpleNamespace(days=[SimpleNamespace(positions={}, cash=D(price))])

    class Staged(Exception):
        pass

    def check_copy(folder, *args):
        assert folder.is_dir() and folder.parent.parent == source.parent
        raise Staged

    monkeypatch.setattr(audit, "simulate", exit_result)
    monkeypatch.setattr(audit, "coordinated", check_copy)
    with pytest.raises(Staged):
        audit.run(source)
    assert list(tmp_path.iterdir()) == [source]
