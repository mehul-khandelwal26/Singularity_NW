"""Contract 1 daily targets and a chronological, next-open intraday comparison."""
import argparse
import csv
from collections import defaultdict, deque
from datetime import date
from decimal import Decimal as D, ROUND_DOWN
from pathlib import Path
from statistics import mean, stdev
from tempfile import TemporaryDirectory

from .portfolio import Portfolio, amount, number_of, precision
from .tables import write_table
from data.share_basis import PendingAdjustment

FIELDS = "date ticker open high low close volume".split()
CAP = D("0.20")
CASH = D(1000000)
FEE = D("0.001")
MODELS = ("blend", "short", "long")


def read_prices(path):
    """Read a fixed-universe scenario. Missing rows remain missing."""
    bars = defaultdict(dict)
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows, None) != FIELDS:
            raise ValueError("Expected " + ",".join(FIELDS))
        for stamp, symbol, op, hi, lo, close, volume in rows:
            day = date.fromisoformat(stamp)
            if (day.isoformat() != stamp or not symbol or symbol.strip() != symbol
                    or symbol in bars[day] or not volume.isascii() or not volume.isdecimal()):
                raise ValueError(f"Invalid or duplicate quote on line {rows.line_num}")
            op, hi, lo, close = map(amount, (op, hi, lo, close))
            if not lo <= min(op, close) <= max(op, close) <= hi:
                raise ValueError(f"Bad OHLC on line {rows.line_num}")
            bars[day][symbol] = (op, close, int(volume))
    if not bars:
        raise ValueError("No scenario prices")
    return bars


def local_prices(market, days, symbols):
    bars = {}
    for day in days:
        row = bars[day] = {}
        for s in symbols:
            bar = market.history(s, day, as_of=day)
            if (bar and bar[0]["series"] == "EQ"
                    and market.schedule(s, day)["schedule_permitted"]):
                row[s] = amount(bar[0]["open"]), amount(bar[0]["close"]), bar[0]["volume"]
    return bars


@precision()
def signals(symbols, bars, window, market):
    """Compare returns over three and ten closes using the same eligible names."""
    short, long = {}, {}
    if len(window) == 10:
        day = window[-1]
        for s in symbols:
            if s not in bars[day] or not bars[day][s][2]:
                continue
            if market is None:
                if any(s not in bars[d] for d in window):
                    continue
                closes = [bars[d][s][1] for d in window]
            else:
                if market.status(s, day)["consecutive_eq"] < len(window):
                    continue
                try:
                    rows = market.history(s, window[0], as_of=day, adjusted=True)
                except PendingAdjustment:
                    continue
                if [r["date"] for r in rows] != window:
                    continue
                closes = [amount(r["close"]) for r in rows]
            short[s] = (closes[-1] - closes[-3]) / closes[-3]
            long[s] = (closes[-1] - closes[0]) / closes[0]
    a, b = standardize(short), standardize(long)
    return dict(short=a, long=b, blend={s: (a[s] + b[s])/2 for s in a})


def standardize(values):
    if len(set(values.values())) < 2:
        return {s: D(0) for s in values}
    center, spread = mean(values.values()), stdev(values.values())
    return {s: (x - center) / spread for s, x in values.items()}


@precision(80)
def allocate(scores, returns=()):
    """Normalize positive scores, leave cap excess in cash, scale down only."""
    positive = {s: max(D(0), number_of(x)) for s, x in scores.items()}
    total = sum(positive.values(), D(0))
    scale = D(1)
    if len(returns) >= 20:
        risk = stdev(list(returns)[-20:]) * D(252).sqrt()
        if risk:
            scale = min(scale, D("0.15") / risk)
    return {s: (min(CAP, x/total)*scale if total else D(0)).quantize(
            D("1e-12"), rounding=ROUND_DOWN) for s, x in positive.items()}


@precision(128, exact=True)
def execute(cash, weights, quotes):
    """Opening budgets are fixed before any check of full-day volume."""
    if any(not 0 <= w <= CAP for w in weights.values()) or sum(weights.values()) > 1:
        raise ValueError("Target violates allocation limits")
    account = Portfolio(cash, FEE)
    orders = {}
    skipped = 0
    for s, w in weights.items():
        if not w:
            continue
        if s not in quotes:
            skipped += 1
            continue
        op = quotes[s][0]
        orders[s] = int((cash * w) // (op * (1 + FEE)))
    for s, qty in orders.items():
        op, close, volume = quotes[s]
        if not qty or volume < 2*qty:
            skipped += 1
            continue
        account.trade(s, qty, op)
    positions = account.positions
    for s, position in positions.items():
        account.trade(s, -position.shares, quotes[s][1])
    return account.cash, account.fees, len(positions), skipped


@precision(128, exact=True)
def validate_weights(path, days, symbols):
    """Require a full, ordered decision grid, including zero targets."""
    with Path(path).open(newline="", encoding="utf8") as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows, None) != ["date", "ticker", "weight"]:
            raise ValueError("Invalid weights header")
        for day in days:
            total = D(0)
            for symbol in symbols:
                row = next(rows, [])
                if len(row) != 3 or row[:2] != [str(day), symbol]:
                    raise ValueError(f"Expected target for {symbol} on {day}")
                weight = number_of(row[2])
                if not 0 <= weight <= CAP:
                    raise ValueError(f"Invalid target for {symbol} on {day}")
                total += weight
            if total > 1:
                raise ValueError(f"Leverage on {day}")
        if next(rows, None) is not None:
            raise ValueError("Unexpected extra weights")


@precision(80)
def evaluate(bars, folder, *, market=None, start=None):
    """Expand the training interval each year. Keep a separate live account."""
    days = sorted(bars)
    symbols = sorted(market.universe if market else {s for row in bars.values() for s in row})
    if not symbols or not days or (start and days[-1] < start):
        raise ValueError("No eligible sessions or tickers")
    names = (*MODELS, "selected")
    cash = dict.fromkeys(names, CASH)
    returns = {name: deque(maxlen=20) for name in names}
    pending = {name: {} for name in names}
    ledger, folds = [], []
    selected, year = MODELS[0], None
    with (folder / "weights.csv").open("w", newline="", encoding="utf8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["date", "ticker", "weight"])
        for i, day in enumerate(days):
            if start and day < start:
                continue
            if year != day.year:
                # At the first close of a year use only results through last year.
                selected = max(MODELS, key=cash.get)
                year = day.year
                folds.append((day, days[i-1] if ledger else "", selected,
                              *(cash[m] for m in MODELS)))
            for name in names:
                initial = cash[name]
                final, fees, trades, skipped = execute(initial, pending[name], bars[day])
                cash[name] = final
                returns[name].append((final - initial) / initial)
                ledger.append((day, name, initial, final, fees, trades, skipped))
            scores = signals(symbols, bars, days[max(0, i-9):i+1], market)
            for name in names:
                pending[name] = allocate(scores[selected if name == "selected" else name], returns[name])
            for s in symbols:
                writer.writerow([day, s, format(pending["selected"].get(s, D(0)), "f")])
    validate_weights(folder / "weights.csv", [d for d in days if not start or d >= start], symbols)
    write_table(folder / "ledger.csv", "date model initial final fees round_trips skipped", ledger)
    write_table(folder / "walk_forward.csv", "decision_date training_end selected blend short long", folds)
    return cash


def run(output, *, prices=None):
    if output.exists():
        raise ValueError("Use a fresh output directory")
    market = start = None
    if prices is None:
        from data.bhavcopy.calendar import FIRST
        from data.cleaning import END, EVALUATION
        from data.market import load
        market, start = load(), EVALUATION
        bars = local_prices(market, market.sessions(FIRST, END), sorted(market.universe))
    else:
        bars = read_prices(prices)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "study"
        stage.mkdir()
        totals = evaluate(bars, stage, market=market, start=start)
        stage.rename(output)
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--local", action="store_true", help="Verified frozen market with adjusted lookbacks")
    source.add_argument("--prices", type=Path, help="Seven-column scenario with comparable OHLC prices")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    for model, final in run(args.output, prices=args.prices).items():
        print(model, format(final, ".2f"))
