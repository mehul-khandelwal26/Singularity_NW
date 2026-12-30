"""Hand-calculated cases for the Horizon v1 portfolio rules."""
import csv
from decimal import Decimal

import pytest

from backtester import main
from backtester.tests.test_scenario import inputs


FRI = "2026-01-02"
SAT = "2026-01-03"
SUN = "2026-01-04"
MON = "2026-01-05"
TUE = "2026-01-06"
WED = "2026-01-07"


def quote(day, symbol, opening, close):
    return day, symbol, opening, max(opening, close), min(opening, close), close, 1


def curve(folder, prices, weights, cost=0):
    p, w = inputs(folder, prices, weights)
    output = folder / "equity"
    main.run(p, w, 1000, cost, output)
    with output.open(newline="") as stream:
        rows = csv.reader(stream)
        assert next(rows) == ["date", "equity"]
        return [(day, Decimal(value)) for day, value in rows]


def test_first_open_weekend_and_final_decisions(tmp_path):
    # R1, R3, R8, R9, R11. Sunday replaces Saturday, then the position drifts.
    prices = [quote(TUE, "A", 120, 130), quote(FRI, "A", 100, 110),
              quote(MON, "A", 100, 120)]
    weights = [(TUE, "A", "0"), (SUN, "A", ".25"), ("2026-01-01", "A", "1"),
               (SAT, "A", "0"), (WED, "A", "1")]
    assert curve(tmp_path, prices, weights) == [(FRI, 1100), (MON, 1050), (TUE, 1075)]


def test_switch_uses_one_opening_value_and_only_charges_changes(tmp_path):
    # R2, R4–R6. Friday buys 2.5 B at 200. Monday V = 495 + 2.5 * 300.
    # Sell 750 and buy 622.50 of A. The two fees total 13.725.
    prices = [quote(FRI, "B", 200, 190), quote(MON, "A", 100, 110),
              quote(MON, "B", 300, 400), quote(TUE, "A", 100, 100)]
    weights = [("2026-01-01", "B", ".5"), (FRI, "A", ".5")]
    assert curve(tmp_path, prices, weights, ".01") == [
        (FRI, 970), (MON, Decimal("1293.525")), (TUE, Decimal("1231.275"))]


def test_unchanged_position_has_no_fee(tmp_path):
    prices = [quote(FRI, "A", 100, 100), quote(MON, "A", 125, 125)]
    # Buying four shares costs 400 plus 100 in fees. At Monday's open
    # the same four shares already represent half the portfolio.
    weights = [("2026-01-01", "A", ".4"), (FRI, "A", ".5")]
    assert curve(tmp_path, prices, weights, ".25") == [(FRI, 900), (MON, 1000)]


def test_missing_holding_cannot_fund_buys_and_skipped_order_lapses(tmp_path):
    # R7, R10. A stays at 600 on Monday. Only 500 can buy B.
    prices = [quote(FRI, "A", 100, 120), quote(MON, "B", 50, 60),
              quote(TUE, "A", 140, 150), quote(TUE, "B", 60, 70)]
    weights = [("2026-01-01", "A", ".5"), (FRI, "B", "1")]
    assert curve(tmp_path, prices, weights) == [(FRI, 1100), (MON, 1200), (TUE, 1450)]


def test_full_investment_deducts_fees_without_resizing(tmp_path):
    prices = [quote(FRI, "A", 80, 88), quote(MON, "A", 100, 101)]
    weights = [("2026-01-01", "A", "1"), (FRI, "A", "0")]
    assert curve(tmp_path, prices, weights, ".01") == [
        (FRI, 1090), (MON, Decimal("1227.5"))]


def test_fee_debit_during_halt_does_not_create_short_position(tmp_path):
    prices = [quote(FRI, "A", 100, 100), quote(MON, "B", 20, 40)]
    weights = [("2026-01-01", "A", "1"), (FRI, "B", "1")]
    assert curve(tmp_path, prices, weights, ".01") == [(FRI, 990), (MON, 990)]


def test_header_only_windows_files_and_weight_tolerance(tmp_path):
    prices = [quote(FRI, "A", 100, 110)]
    p, w = inputs(tmp_path, prices, [])
    for path in (p, w):
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    out = tmp_path / "result"
    main.run(p, w, 1000, ".01", out)
    assert out.read_text().splitlines() == ["date,equity", FRI + ",1000"]
    weights = [("2026-01-01", "A", "1.000000001")]
    assert curve(tmp_path, prices, weights) == [(FRI, Decimal("1100.0000001"))]


@pytest.mark.parametrize("weights", [
    [(FRI, "A", "-.01")], [(FRI, "A", "NaN")], [(FRI, "A", ".1")] * 2,
    [(FRI, "A", ".8"), (FRI, "B", ".2000000011")],
])
def test_invalid_weight_preserves_previous_result(tmp_path, weights):
    p, w = inputs(tmp_path, [quote(FRI, "A", 100, 110)], weights)
    out = tmp_path / "result"
    out.write_text("prior")
    with pytest.raises(ValueError):
        main.run(p, w, 1000, 0, out)
    assert out.read_text() == "prior"
