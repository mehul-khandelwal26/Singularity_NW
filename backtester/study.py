"""Reproduce the frozen three-close experiments and corporate-action audit."""
import argparse
import json
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from data.bhavcopy.calendar import FIRST
from data.cleaning import END, EVALUATION
from data.market import load
from data.snapshot import publication
from data.share_basis import PendingAdjustment
from .engine import check_target, simulate
from .hold import catalogue, hold, validate_boundaries, write_table
from .overnight import resolve
from .portfolio import amount, precision
from .report import chart, export, summarize
from .quotes import adjusted_closes, checked_sessions, permitted, session_dates, volume_of

CASH = 1000000
SHARES = 5


@precision(60)
def signal(market, ticker, window):
    """None means no usable three-close window. Zero is a valid flat target."""
    window = session_dates(window)
    if len(window) != 3:
        raise ValueError("Expected exactly three sessions")
    day = window[-1]
    status = market.status(ticker, day)
    if status["consecutive_eq"] < 3 or not permitted(market, ticker, day):
        return None
    try:
        bars = tuple(market.history(ticker, window[0], as_of=day, adjusted=True))
    except PendingAdjustment:
        return None
    if tuple(b["date"] for b in bars) != tuple(window):
        return None
    closes = list(map(Fraction, adjusted_closes(market, ticker, window, bars)))
    if not volume_of(bars[-1]["volume"]):
        return None
    return SHARES if 3 * closes[-1] > sum(closes) else 0


def _calendar(market, start, end):
    calendar = checked_sessions(market, FIRST, end)
    sessions = checked_sessions(market, start, end)
    if not sessions or sessions != tuple(day for day in calendar if day >= start):
        raise ValueError("Empty or inconsistent evaluation sessions")
    return calendar, len(calendar) - len(sessions)


def decisions(market, symbols, start, end):
    symbols = tuple(symbols)
    if not symbols or len(set(symbols)) != len(symbols):
        raise ValueError("Expected distinct study symbols")
    calendar, first = _calendar(market, start, end)
    if start < EVALUATION or first < 3:
        raise ValueError("Need three earlier sessions and evaluation dates")
    orders = {}
    for i in range(first, len(calendar)):
        window = calendar[i-3:i]
        orders[window[-1]] = {s: signal(market, s, window) for s in symbols}
    return orders


def replay(market, symbols, start, end, orders, *, intraday, baseline=False,
           fee="0.001", slip=0):
    if type(baseline) is not bool:
        raise ValueError("baseline must be a boolean")
    symbols = tuple(symbols)
    schedule, first = _calendar(market, start, end)
    prior = schedule[first-1:-1]
    if not first or tuple(orders) != prior:
        raise ValueError("Expected one decision per preceding close")

    def targets(day):
        row = orders[day]
        selected = {}
        for symbol in symbols:
            target = row[symbol]
            if target is not None:
                check_target(symbol, target)
                selected[symbol] = SHARES if baseline else target
        return selected

    return simulate(market, symbols, start, end, lambda snapshot: targets(snapshot.day),
                    initial_targets=targets(prior[0]), cash=CASH, fee_rate=fee,
                    slippage_bps=slip, intraday=intraday)


def periods(result):
    # No resets of cash, trading state or open holdings between calendar periods.
    previous = result.initial_cash
    for label, start, stop in (("build", 2021, 2023), ("validation", 2024, 2024),
                               ("test", 2025, 2026)):
        rows = [row for row in result.days if start <= row.day.year <= stop]
        if rows:
            yield (label, rows[0].day, rows[-1].day, len(rows), previous,
                   rows[-1].equity, (rows[-1].equity - previous) / previous)
            previous = rows[-1].equity


@precision(128, exact=True)
def dividend_report(result, events, folder):
    """Gross accrual on overnight units. Never add it to strategy buying power."""
    events = validate_boundaries(events, [d.day for d in result.days],
                                 symbols={s for d in result.days for s in d.positions})
    total = Decimal(0)
    rows = []
    previous = {}
    for day in result.days:
        credit = Decimal(0)
        for ticker, kind, terms, source in events.get(day.day, ()):
            if ticker in previous:
                if kind != "dividend":
                    raise ValueError(f"Unresolved overnight event {source}")
                credit += previous[ticker].shares * amount(terms)
        total += credit
        rows.append((day.day, day.equity, credit, total, day.equity + total))
        previous = day.positions
    write_table(folder / "income.csv", "date price_equity dividend accrued gross_equity", rows)
    return {"dividends": total, "gross_final": rows[-1][-1]}


@precision()
def run(market, folder):
    if folder.exists() and any(folder.iterdir()):
        raise ValueError(f"Choose an empty study folder: {folder}")
    symbols = tuple(sorted(market.universe))
    sessions = checked_sessions(market, EVALUATION, END)
    orders = decisions(market, symbols, EVALUATION, END)
    folder.mkdir(parents=True, exist_ok=True)
    write_table(folder / "signals.csv", "decision_date execution_date ticker target",
                ((day, fill, s, row[s]) for (day, row), fill in zip(orders.items(), sessions, strict=True)
                 for s in symbols))
    report = dict(schema=2, first=sessions[0], last=sessions[-1], sessions=len(sessions),
                  symbols=len(symbols), cash=CASH, shares=SHARES,
                  unavailable=sum(v is None for row in orders.values() for v in row.values()))
    events = validate_boundaries(catalogue(), sessions)
    scenarios = {
        "intraday": {},
        "intraday_baseline": dict(baseline=True),
        "no_fee": dict(fee="0"),
        "double_fee": dict(fee="0.002"),
        "slippage_5bps": dict(slip=5),
        "overnight_infy": {},
    }
    for name, settings in scenarios.items():
        intraday = name != "overnight_infy"
        basket = symbols if intraday else ("INFY",)
        result = replay(market, basket, EVALUATION, END, orders, intraday=intraday, **settings)
        for day in result.days:
            if day.cash < 0 or day.equity != result.initial_cash + day.realized + day.unrealized:
                raise ArithmeticError(f"Ledger mismatch on {day.day}")
            if intraday and day.positions:
                raise ArithmeticError("Unclosed intraday position")
        export(result, folder / name)
        write_table(folder / name / "periods.csv", "period first last sessions initial final return",
                    periods(result))
        report[name] = dict(summarize(result), final=result.days[-1].equity,
                            fills=len(result.trades), rejected=len(result.rejected),
                            tickers_filled=len({t.ticker for t in result.trades}))
        if not intraday:
            report[name].update(dividend_report(result, events, folder / name))
    for name, basket in (("hold_all", symbols), ("hold_infy", ["INFY"]),
                         ("share_changes", ["JUBLFOOD", "BPCL", "MAZDOCK", "NAUKRI",
                                            "COFORGE", "METROPOLIS"])):
        report[name] = hold(market, basket, EVALUATION, END, events, folder / name)
    report["overnight_all"] = resolve(folder / "hold_all", events, CASH)
    (folder / "summary.json").write_text(json.dumps(report, default=str, indent=2) + "\n",
                                         encoding="utf8")
    chart(folder)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/study"))
    args = parser.parse_args()
    with publication():
        print(json.dumps(run(load(), args.output), default=str, indent=2))
