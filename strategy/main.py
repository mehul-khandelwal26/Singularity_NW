"""Write daily targets from the supplied scenario using the fixed blend model."""
import argparse
import csv
from pathlib import Path

from backtester.weights import allocate, read_prices, signals


def write_weights(prices, output):
    bars = read_prices(prices)
    days = sorted(bars)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["date", "ticker", "weight"])
        for index, day in enumerate(days):
            # A ticker first seen tomorrow must not change today's output.
            symbols = sorted(bars[day])
            window = days[max(0, index - 9):index + 1]
            scores = signals(symbols, bars, window, market=None)
            targets = allocate(scores["blend"])
            for symbol in symbols:
                weight = targets.get(symbol, 0)
                writer.writerow([day, symbol, format(weight, "f")])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    write_weights(args.data, args.out)
