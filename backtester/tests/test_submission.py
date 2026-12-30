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
        report = folder / "reports"
        command = [
            sys.executable, "-S", "-m", "backtester.main",
            "--prices", str(folder / "scenario.csv"), "--weights", str(folder / "targets.csv"),
            "--cash", "10000", "--cost", "0.001", "--out",
        ]
        subprocess.run(command + [str(report)], check=True, timeout=30)
        with (report / "equity.csv").open(encoding="utf8") as stream:
            rows = list(csv.DictReader(stream))
        assert len(rows) == 12 and all(Decimal(r["equity"]) == 10000 for r in rows[:10])
        # First nonzero decision on day 10. Buy 19 at 100 and sell at 111 on day 11.
        assert Decimal(rows[10]["equity"]) == Decimal("10204.991")
        with (report / "trades.csv").open(encoding="utf8") as stream:
            fills = list(csv.DictReader(stream))
        assert len(fills) == 4 and fills[0]["date"] == "2025-03-11"
        assert [f["signed_shares"] for f in fills] == ["19", "-19", "20", "-20"]
        single = folder / "curve.csv"
        subprocess.run(command + [str(single)], check=True, timeout=30)
        assert single.read_bytes() == (report / "equity.csv").read_bytes()


if __name__ == "__main__":
    test_submission_strategy()
    test_submission_backtest()
