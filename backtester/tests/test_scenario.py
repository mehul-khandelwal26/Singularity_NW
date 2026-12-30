"""Accounting checks for the local whole-share intraday comparison."""
import csv
import json
from decimal import Decimal as D, localcontext
from random import Random

import pytest

from backtester import intraday


def inputs(folder, prices, weights):
    for name, header, rows in [
        ("prices.csv", "date ticker open high low close volume", prices),
        ("weights.csv", "date ticker weight", weights),
    ]:
        with (folder / name).open("w", encoding="utf8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(header.split())
            writer.writerows(rows)
    return folder / "prices.csv", folder / "weights.csv"


DAYS = ("2026-01-02", "2026-01-05", "2026-01-06")
PRICES = [(day, "A", 100, 110, 100, 110, 500) for day in DAYS]
WEIGHTS = [(day, "A", weight) for day, weight in zip(DAYS, (".2", "0", ".19"))]


def test_next_open_cost_charged_twice_and_last_decision_expires(tmp_path):
    prices, weights = inputs(tmp_path, PRICES[::-1], WEIGHTS[::-1])
    out = tmp_path / "details"
    out.mkdir()
    result = intraday.run(prices, weights, 1000, ".001", out)
    assert [row.equity for row in result.days] == [1000, D("1009.79"), D("1009.79")]
    assert [(str(t.day), t.shares, t.fee) for t in result.trades] == [
        (DAYS[1], 1, D(".1")), (DAYS[1], -1, D(".11"))]
    assert all(not d.positions and d.cash == d.equity for d in result.days)
    summary = json.loads((out / "summary.json").read_text())
    assert D(summary["final"]) == result.days[-1].equity
    assert summary["closed_trades"] == 1 and D(summary["fees"]) == D(".21")
    assert intraday.run(prices, weights, 1000, 0, tmp_path / "zero.csv").days[-1].equity == 1020


@pytest.mark.parametrize("bad", ["-0.01", "NaN", "0.20000000000000001", "", "1_0", " 0.1"])
def test_invalid_last_target_cannot_overwrite_output(tmp_path, bad):
    prices, weights = inputs(tmp_path, PRICES, WEIGHTS[:-1]+[(DAYS[-1], "A", bad)])
    out = tmp_path / "curve.csv"
    out.write_bytes(b"prior output")
    with pytest.raises(ValueError):
        intraday.run(prices, weights, 1000, 0, out)
    assert out.read_bytes() == b"prior output"


@pytest.mark.parametrize("bad", [
    WEIGHTS[:-1], WEIGHTS + [WEIGHTS[0]], WEIGHTS + [(DAYS[0], "B", "0")],
    WEIGHTS + [("2026-01-07", "A", "0")], WEIGHTS + [(DAYS[0], " A", "0")],
])
def test_grid_omissions_duplicates_unknown_keys(tmp_path, bad):
    prices, weights = inputs(tmp_path, PRICES, bad)
    with pytest.raises(ValueError):
        intraday.run(prices, weights, 1000, 0, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()


def test_no_leverage_even_on_final_day(tmp_path):
    prices, weights = inputs(tmp_path, [(DAYS[0], s, 1, 1, 1, 1, 10) for s in "ABCDEF"],
                             [(DAYS[0], s, ".2") for s in "ABCDEF"])
    with pytest.raises(ValueError, match="100%"):
        intraday.run(prices, weights, 100, 0, tmp_path / "invalid")


@pytest.mark.parametrize("cash, cost", [(0, 0), (-1, 0), ("NaN", 0), (10, -1), (10, 1), (10, "NaN")])
def test_invalid_capital_or_cost(tmp_path, cash, cost):
    prices, weights = inputs(tmp_path, PRICES, WEIGHTS)
    with pytest.raises(ValueError):
        intraday.run(prices, weights, cash, cost, tmp_path / "invalid")


def test_infeasible_round_trips_and_unavailable_symbols(tmp_path):
    prices = [(DAYS[0], s, 10, 10, 10, 10, 100) for s in "ABCD"]
    prices += [(DAYS[1], s, p, p, p, p, v) for s, p, v in
               [("A", 10, 39), ("B", 10, 40), ("C", 201, 100)]]
    targets = [(d, s, ".2" if d == DAYS[0] else "0") for d, s, *_ in prices]
    p, w = inputs(tmp_path, prices, targets)
    result = intraday.run(p, w, 1000, 0, tmp_path / "result")
    assert [(t.ticker, t.shares) for t in result.trades] == [("B", 20), ("B", -20)]
    assert {t.ticker: t.reason for t in result.rejected} == {
        "A": "insufficient volume", "C": "below one share", "D": "missing"}
    inputs(tmp_path, prices, targets+[(DAYS[1], "D", "0")])
    assert intraday.run(p, w, 1000, 0, tmp_path / "curve.csv") == result
    inputs(tmp_path, prices, targets+[(DAYS[1], "D", ".1")])
    with pytest.raises(ValueError):
        intraday.run(p, w, 1000, 0, tmp_path / "curve.csv")


def test_refuse_input_alias_and_existing_reports(tmp_path):
    p, w = inputs(tmp_path, PRICES, WEIGHTS)
    for dest in [p, w, tmp_path]:
        with pytest.raises(ValueError):
            intraday.run(p, w, 100, 0, dest)


def test_randomized_accounting_against_integer_cents(tmp_path):
    # Prices in cents, ledger in thousandths of a cent, weight in percent.
    rng = Random(713)
    prices, targets, daily = [], [], []
    balance, previous = 100000 * 100000, {}
    for i in range(1, 31):
        day = f"2025-06-{i:02}"
        starting = balance
        current = {}
        for ticker in "ABCDE":
            op, close = rng.randrange(100, 15000), rng.randrange(100, 15000)
            volume = rng.randrange(0, 5000)
            weight = rng.randrange(21)
            current[ticker] = weight
            prices.append((day, ticker, D(op)/100, D(max(op, close))/100,
                           D(min(op, close))/100, D(close)/100, volume))
            targets.append((day, ticker, D(weight)/100))
            qty = starting * previous.get(ticker, 0) // (100 * op * 1001)
            if qty and volume >= 2 * qty:
                balance += qty * (close*999 - op*1001)
        daily.append(D(balance)/100000)
        previous = current
    rng.shuffle(prices)
    rng.shuffle(targets)
    p, w = inputs(tmp_path, prices, targets)
    with localcontext() as ctx:
        ctx.prec = 4
        result = intraday.run(p, w, 100000, ".001", tmp_path / "full")
    assert [row.equity for row in result.days] == daily
    p, w = inputs(tmp_path, [r for r in prices if r[0] <= "2025-06-15"],
                  [r for r in targets if r[0] <= "2025-06-15"])
    early = intraday.run(p, w, 100000, ".001", tmp_path / "prefix")
    assert early.days == result.days[:15]
    assert early.trades == tuple(t for t in result.trades if t.day.day <= 15)
