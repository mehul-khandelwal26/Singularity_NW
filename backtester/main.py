"""Replay Horizon v1 target portfolios and write one closing equity per session."""
import argparse
import csv
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from .portfolio import amount, number_of, precision
from .weights import read_prices


@precision(80)
def read_targets(path):
    """Only dates with rows request a rebalance. A header alone means no trades."""
    targets = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows, None) != ["date", "ticker", "weight"]:
            raise ValueError("Expected date,ticker,weight")
        for stamp, ticker, text in rows:
            day = date.fromisoformat(stamp)
            portfolio = targets.setdefault(day, {})
            weight = number_of(text)
            if day.isoformat() != stamp or not ticker or ticker.strip() != ticker:
                raise ValueError(f"Invalid date or ticker on line {rows.line_num}")
            if ticker in portfolio or weight < 0:
                raise ValueError(f"Duplicate ticker or negative weight on line {rows.line_num}")
            portfolio[ticker] = weight
    for day, portfolio in targets.items():
        if sum(portfolio.values()) > Decimal("1.000000001"):
            raise ValueError(f"Target weights exceed 100% on {day}")
    return targets


def rebalance(cash, shares, quotes, targets, cost):
    # Only quoted holdings can finance trades. Freeze the opening value
    # before any fees or changes in quantity, including sales to zero.
    tradable = sorted((shares.keys() | targets.keys()) & quotes.keys())
    opening_value = cash
    for ticker in tradable:
        opening_value += shares.get(ticker, 0) * quotes[ticker][0]

    # Fees can leave negative cash when all invested holdings are halted.
    # With no spendable capital, a positive weight cannot open a short.
    opening_value = max(opening_value, Decimal(0))
    for ticker in tradable:
        opening = quotes[ticker][0]
        weight = targets.get(ticker, 0)
        quantity = weight * opening_value / opening
        change = quantity - shares.get(ticker, 0)
        if not change:
            continue
        traded_value = change * opening
        cash -= traded_value + abs(traded_value) * cost
        if quantity:
            shares[ticker] = quantity
        else:
            shares.pop(ticker, None)
    return cash


@precision(60)
def replay(prices, targets, cash, cost):
    cash = amount(cash)
    cost = number_of(cost)
    if cost < 0:
        raise ValueError("Cost must be nonnegative")
    shares = {}
    last_close = {}
    curve = []
    decisions = iter(sorted(targets))
    pending = next(decisions, None)
    for day in sorted(prices):
        quotes = prices[day]
        # Several decisions can share an execution open after a market break.
        latest = None
        while pending is not None and pending < day:
            latest = targets[pending]
            pending = next(decisions, None)
        if latest is not None:
            cash = rebalance(cash, shares, quotes, latest, cost)

        equity = cash
        for ticker, quantity in shares.items():
            if ticker in quotes:
                last_close[ticker] = quotes[ticker][1]
            equity += quantity * last_close[ticker]
        curve.append((day, equity))
    return curve


def run(prices, weights, cash, cost, out):
    out = Path(out)
    if out.is_symlink() or out.resolve() in (Path(prices).resolve(), Path(weights).resolve()):
        raise ValueError("Use a separate output path")
    if out.exists() and not out.is_file():
        raise ValueError("Expected an equity file path")
    bars = read_prices(prices)
    targets = read_targets(weights)
    curve = replay(bars, targets, cash, cost)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        staged = Path(temp) / "equity.csv"
        with staged.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["date", "equity"])
            for day, equity in curve:
                writer.writerow([day, format(equity, "f")])
        staged.replace(out)
    return curve


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices", type=Path, required=True)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--cash", required=True)
    parser.add_argument("--cost", required=True, help="Fraction of traded value per side")
    parser.add_argument("--out", type=Path, required=True, help="Closing equity CSV file")
    try:
        run(**vars(parser.parse_args()))
    except (ValueError, OSError, ArithmeticError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
