"""Contract 1 daily targets and a chronological, next-open intraday comparison."""
import argparse
import csv
from collections import defaultdict, deque
from collections.abc import Mapping
from datetime import date
from decimal import Decimal as D
from functools import cached_property
from fractions import Fraction
from pathlib import Path
from statistics import mean, stdev
from tempfile import TemporaryDirectory

from .allocation import CAP, allocate_ticks, centered
from .portfolio import Portfolio, amount, number_of, precision
from .quotes import (adjusted_closes, checked_prices, checked_sessions, daily_bar,
                     permitted, session_dates, volume_of)
from .tables import write_table
from data.share_basis import PendingAdjustment

FIELDS = "date ticker open high low close volume".split()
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
            op, close = checked_prices(dict(open=op, high=hi, low=lo, close=close),
                                       f"on line {rows.line_num}")
            bars[day][symbol] = (op, close, int(volume))
    if not bars:
        raise ValueError("No scenario prices")
    return bars


def local_prices(market, days, symbols):
    symbols = tuple(symbols)
    bars = {}
    for day in session_dates(days):
        row = bars[day] = {}
        for s in symbols:
            bar = daily_bar(market, s, day)
            if bar and bar["series"] == "EQ" and permitted(market, s, day):
                row[s] = amount(bar["open"]), amount(bar["close"]), bar["volume"]
    return bars


@precision(96)
def signals(symbols, bars, window, market):
    """Compare returns over three and ten closes using the same eligible names."""
    window = tuple(window)
    if len(window) > 10 or any(a >= b for a, b in zip(window, window[1:])):
        raise ValueError("Expected up to ten increasing sessions")
    short, long = {}, {}
    if len(window) == 10:
        day = window[-1]
        for s in symbols:
            if s not in bars[day] or not volume_of(bars[day][s][2]):
                continue
            if market is None:
                if any(s not in bars[d] for d in window):
                    continue
                closes = [bars[d][s][1] for d in window]
            else:
                if market.status(s, day)["consecutive_eq"] < len(window):
                    continue
                try:
                    rows = tuple(market.history(s, window[0], as_of=day, adjusted=True))
                except PendingAdjustment:
                    continue
                if tuple(r["date"] for r in rows) != tuple(window):
                    continue
                closes = adjusted_closes(market, s, window, rows, execution=bars)
            last = Fraction(closes[-1])
            short[s] = last / Fraction(closes[-3]) - 1
            long[s] = last / Fraction(closes[0]) - 1
    a, b = centered(short), centered(long)
    return dict(short=_Scores(a), long=_Scores(b), blend=_Scores(a, b))


class _Scores(Mapping):
    """Expose decimal scores for inspection, retaining exact inputs for orders."""
    def __init__(self, left, right=None):
        self.left = left
        self.right = right

    @cached_property
    @precision(96)
    def values_by_symbol(self):
        a = standardize(self.left)
        if self.right is None:
            return a
        b = standardize(self.right)
        return {s: (a[s]+b[s])/2 for s in a}

    def __getitem__(self, key):
        return self.values_by_symbol[key]

    def __iter__(self):
        return iter(self.left)

    def __len__(self):
        return len(self.left)


def standardize(values):
    if len(set(values.values())) < 2:
        return {s: D(0) for s in values}
    # Translation and positive scaling preserve z-scores. Use the same anchor
    # for both horizons and exact ratios before rounding. Opposite affine
    # panels then become exact negatives, even for repeating returns.
    anchor = Fraction(values[min(values)])
    span = Fraction(max(values.values())) - Fraction(min(values.values()))
    scaled = {}
    for s, value in values.items():
        ratio = (Fraction(value) - anchor) / span
        scaled[s] = D(ratio.numerator) / ratio.denominator
    center, spread = mean(scaled.values()), stdev(scaled.values())
    return {s: (x - center) / spread for s, x in scaled.items()}


@precision(80)
def allocate(scores, returns=()):
    """Normalize positive scores, leave cap excess in cash, scale down only."""
    if isinstance(scores, _Scores):
        return allocate_ticks(scores.left, scores.right or {}, returns)
    values = {s: number_of(x) if not isinstance(x, D) else x for s, x in scores.items()}
    if any(not x.is_finite() or abs(x.as_tuple().exponent) > 10000 for x in values.values()):
        raise ValueError("Invalid score")
    places = max([0] + [-v.as_tuple().exponent for v in values.values()])
    return allocate_ticks({s: int(Fraction(v)*10**places) for s, v in values.items()},
                          {}, returns)


def execute(cash, weights, quotes):
    """Opening budgets are fixed before any check of full-day volume."""
    return execute_session(Portfolio(cash, FEE), weights, quotes)


@precision(128, exact=True)
def execute_session(account, weights, quotes, *, on_fill=None, on_reject=None):
    """Run one flat-to-flat session, optionally recording the actual fills."""
    if account.positions:
        raise ValueError("Intraday weight execution must start in cash")
    # Keep the ledger across sessions. Cash from exact fee arithmetic can
    # legitimately have more decimal places than an external starting amount.
    cash, prior_fees = account.cash, account.fees
    if any(not 0 <= w <= CAP for w in weights.values()) or sum(weights.values()) > 1:
        raise ValueError("Target violates allocation limits")
    orders = {}
    skipped = 0
    for s, w in weights.items():
        if not w:
            continue
        if s not in quotes:
            skipped += 1
            if on_reject:
                on_reject(s, 0, "missing")
            continue
        op = quotes[s][0]
        orders[s] = int((cash * w) // (op * (1 + account.fee_rate)))
    for s, qty in orders.items():
        op, close, volume = quotes[s]
        if not qty or volume_of(volume) < 2*qty:
            skipped += 1
            if on_reject:
                on_reject(s, qty, "insufficient volume" if qty else "below one share")
            continue
        fee = account.trade(s, qty, op)
        if on_fill:
            on_fill(s, qty, op, fee, "open")
    positions = account.positions
    for s, position in positions.items():
        price = quotes[s][1]
        fee = account.trade(s, -position.shares, price)
        if on_fill:
            on_fill(s, -position.shares, price, fee, "close")
    return account.cash, account.fees - prior_fees, len(positions), skipped


@precision(128, exact=True)
def validate_weights(path, days, symbols):
    """Require a full, ordered decision grid, including zero targets."""
    days = session_dates(days)
    symbols = tuple(symbols)
    if (not days or not symbols
            or any(not isinstance(s, str) or not s or s != s.strip() for s in symbols)
            or any(a >= b for a, b in zip(symbols, symbols[1:]))):
        raise ValueError("Expected nonempty weight grid with distinct ascending tickers")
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
    accounts = {name: Portfolio(CASH, FEE) for name in names}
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
                selected = max(MODELS, key=lambda m: accounts[m].cash)
                year = day.year
                folds.append((day, days[i-1] if ledger else "", selected,
                              *(accounts[m].cash for m in MODELS)))
            for name in names:
                initial = accounts[name].cash
                final, fees, trades, skipped = execute_session(accounts[name], pending[name], bars[day])
                returns[name].append(Fraction(final) / Fraction(initial) - 1)
                ledger.append((day, name, initial, final, fees, trades, skipped))
            scores = signals(symbols, bars, days[max(0, i-9):i+1], market)
            for name in names:
                pending[name] = allocate(scores[selected if name == "selected" else name], returns[name])
            for s in symbols:
                writer.writerow([day, s, format(pending["selected"].get(s, D(0)), "f")])
    validate_weights(folder / "weights.csv", [d for d in days if not start or d >= start], symbols)
    write_table(folder / "ledger.csv", "date model initial final fees round_trips skipped", ledger)
    write_table(folder / "walk_forward.csv", "decision_date training_end selected blend short long", folds)
    return {name: account.cash for name, account in accounts.items()}


def run(output, *, prices=None):
    if output.exists():
        raise ValueError("Use a fresh output directory")
    market = start = None
    if prices is None:
        from data.bhavcopy.calendar import FIRST
        from data.cleaning import END, EVALUATION
        from data.market import load
        market, start = load(), EVALUATION
        bars = local_prices(market, checked_sessions(market, FIRST, END), sorted(market.universe))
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
