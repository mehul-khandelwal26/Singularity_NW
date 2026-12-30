"""Run the submission command on synthetic prices, including a late listing."""
import csv
import subprocess
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory


def run_strategy(folder, count):
    prices = folder / "scenario.csv"
    output = folder / "targets.csv"
    expected = []
    with prices.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow("date ticker open high low close volume".split())
        for day in range(1, count + 1):
            stamp = f"2025-03-{day:02}"
            symbols = ["AAA", "BBB"]
            if day > 10:
                symbols.append("NEW")
            for symbol in symbols:
                close = 100
                if symbol == "AAA":
                    close += day
                writer.writerow([stamp, symbol, 100, 120, 90, close, 500])
                expected.append((stamp, symbol))

    subprocess.run([
        sys.executable, "-S", "-m", "strategy.main",
        "--data", str(prices), "--out", str(output),
    ], check=True, timeout=30)
    with output.open(newline="", encoding="utf-8") as stream:
        reader = csv.reader(stream)
        assert next(reader) == ["date", "ticker", "weight"]
        rows = list(reader)
    assert [(day, symbol) for day, symbol, weight in rows] == expected
    totals = defaultdict(Decimal)
    for day, symbol, weight in rows:
        value = Decimal(weight)
        assert 0 <= value <= Decimal("0.2")
        totals[day] += value
    assert max(totals.values()) <= 1
    return rows


def test_submission_strategy():
    with TemporaryDirectory() as temp:
        full = run_strategy(Path(temp), 12)
        prefix = run_strategy(Path(temp), 10)
    assert full[:len(prefix)] == prefix
    assert all(Decimal(row[2]) == 0 for row in prefix[:18])
    assert prefix[18][:2] == ["2025-03-10", "AAA"]
    assert Decimal(prefix[18][2]) == Decimal("0.2")


def test_submission_backtest():
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        run_strategy(folder, 12)
        command = [
            sys.executable, "-S", "-m", "backtester.main",
            "--prices", str(folder / "scenario.csv"), "--weights", str(folder / "targets.csv"),
            "--cash", "10000", "--cost", "0.001", "--out",
        ]
        # Buy 20 at 100, pay 2 and mark at 111. Next open V is 9998.
        # Sell 0.004 shares for 0.40, pay 0.0004 and mark 19.996 at 112.
        expected = [Decimal(10000)] * 10 + [Decimal("10218"), Decimal("10237.9516")]
        for name in ("curve.csv", "curve"):
            output = folder / name
            subprocess.run(command + [str(output)], check=True, timeout=30)
            with output.open(encoding="utf8", newline="") as stream:
                rows = csv.reader(stream)
                assert next(rows) == ["date", "equity"]
                for i, (stamp, equity) in enumerate(rows, start=1):
                    assert stamp == f"2025-03-{i:02}"
                    assert Decimal(equity) == expected[i - 1]
                assert rows.line_num == 13


if __name__ == "__main__":
    test_submission_strategy()
    test_submission_backtest()
