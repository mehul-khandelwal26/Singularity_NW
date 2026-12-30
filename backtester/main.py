"""Run the Horizon backtest command on a supplied scenario and daily weights."""
import argparse
import csv
import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from .engine import Rejection, Result, Trade, _snapshot
from .portfolio import Portfolio, number_of, precision
from .report import export, summarize
from .weights import CAP, execute_session, read_prices


@precision(128, exact=True)
def read_targets(path, prices):
    """Accept the strategy's observed grid and the study's zero-padded grid."""
    targets = {d: {} for d in prices}
    universe = {s for bars in prices.values() for s in bars}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows, None) != ["date", "ticker", "weight"]:
            raise ValueError("Expected date,ticker,weight")
        for stamp, ticker, text in rows:
            day = date.fromisoformat(stamp)
            weight = number_of(text)
            if (day.isoformat() != stamp or day not in prices or ticker not in universe
                    or ticker in targets[day] or not 0 <= weight <= CAP
                    or (weight and ticker not in prices[day])):
                raise ValueError(f"Invalid or duplicate target on line {rows.line_num}")
            targets[day][ticker] = weight
    for day, quotes in prices.items():
        if not quotes.keys() <= targets[day].keys():
            raise ValueError(f"Missing target on {day}")
        if sum(targets[day].values()) > 1:
            raise ValueError(f"Target weights exceed 100% on {day}")
    return targets


@precision(128, exact=True)
def replay(prices, targets, cash, cost):
    """Order by session and ticker so input row order cannot affect a fill."""
    account = Portfolio(cash, cost)
    initial = previous = peak = account.cash
    history, trades, rejected = [], [], []
    pending = {}
    for day in sorted(prices):
        execute_session(
            account, pending, prices[day],
            on_fill=lambda *args: trades.append(Trade(day, *args)),
            on_reject=lambda *args: rejected.append(Rejection(day, *args)),
        )
        current = _snapshot(account, day, {}, previous, peak)
        history.append(current)
        previous = current.equity
        peak = max(peak, previous)
        pending = dict(sorted(targets[day].items()))
    return Result(initial, tuple(history), tuple(trades), tuple(rejected))


def run(prices, weights, cash, cost, out):
    out = Path(out)
    if out.is_symlink() or out.resolve() in (Path(prices).resolve(), Path(weights).resolve()):
        raise ValueError("Use a separate output path")
    single = out.suffix.lower() == ".csv"
    if out.exists() and not (single and out.is_file() or
                             not single and out.is_dir() and not any(out.iterdir())):
        raise ValueError("Expected an equity CSV path or an empty report directory")
    bars = read_prices(prices)
    targets = read_targets(weights, bars)
    result = replay(bars, targets, cash, cost)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp) / "report"
        export(result, stage)
        if single:
            (stage / "equity.csv").replace(out)
        else:
            summary = dict(summarize(result), initial=result.initial_cash,
                           final=result.days[-1].equity, sessions=len(result.days),
                           fills=len(result.trades), rejected=len(result.rejected))
            (stage / "summary.json").write_text(
                json.dumps(summary, default=str, sort_keys=True, indent=2) + "\n",
                encoding="utf-8")
            if out.exists():
                out.rmdir()
            stage.rename(out)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices", required=True, type=Path, help="Seven-column scenario CSV")
    parser.add_argument("--weights", required=True, type=Path, help="Daily date,ticker,weight CSV")
    parser.add_argument("--cash", required=True, help="Positive initial cash")
    parser.add_argument("--cost", required=True, help="Fraction of traded value per side, e.g. 0.001")
    parser.add_argument("--out", required=True, type=Path, help="Report directory or equity .csv")
    args = parser.parse_args()
    try:
        run(**vars(args))
    except (ValueError, OSError, ArithmeticError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
