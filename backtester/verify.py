"""Check exported intraday ledgers against the raw EQ file without the simulator."""
import argparse
import csv
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal as D
from fractions import Fraction
from pathlib import Path

from data import dataset
from data.market import load
from data.portfolio_terms import SCHEMES
from .report import chart


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def require(valid, message):
    if not valid:
        raise ValueError(message)


def check_scenario(folder, prices, expected, summary, fee_rate, slip, *, market=None, audit=None):
    """Rebuild the expected order sequence from signals, never from fill order."""
    cash = D(summary["cash"])
    amount = summary["shares"]
    fees = D(0)
    requests = defaultdict(list)
    for day, ticker in expected:
        requests[day].append(ticker)
    transactions = defaultdict(list)
    for fill in read(folder / "trades.csv"):
        transactions[fill["date"]].append(fill)
    rejects = {}
    for row in read(folder / "rejected.csv"):
        key = row["date"], row["ticker"]
        require(key in expected and key not in rejects and int(row["signed_shares"]) == amount,
                f"Unexpected rejection {key}")
        rejects[key] = row["reason"]
    rejection_count = len(rejects)
    filled = 0
    days = []
    for row in read(folder / "equity.csv"):
        day = row["date"]
        days.append(day)
        available = cash
        winners = []
        # The study submits equal size orders, so ties are alphabetical.
        for ticker in sorted(requests.pop(day, [])):
            key = day, ticker
            bar = prices.get(key)
            reason = None
            cost = None
            before = available
            if market is not None and not market.schedule(ticker, date.fromisoformat(day))["schedule_permitted"]:
                reason = "restricted"
            elif bar is None:
                # The raw EQ export alone cannot distinguish BE from a gap.
                require(market is not None, f"Cannot verify missing observation {key}")
                status = market.status(ticker, date.fromisoformat(day))
                require(not status["observed"] or status["series"] != "EQ", f"Missing EQ export {key}")
                reason = "non-EQ" if status["observed"] else "missing"
            elif bar.get("series", "EQ") != "EQ":
                reason = "non-EQ"
            else:
                price = D(str(bar["open"])) * (1 + slip)
                cost = (price * amount) * (1 + fee_rate)
                if cost > available:
                    reason = "insufficient cash"
                else:
                    available -= cost
                    volume = D(str(bar["volume"]))
                    if volume < 2 * amount:
                        reason = "no volume" if volume == 0 else "insufficient volume"
            actual = rejects.pop(key, None)
            require(actual == reason,
                    f"Wrong rejection {key}: expected {reason}, got {actual}, budget {before}, cost {cost}")
            if reason is None:
                winners.append(ticker)
            elif audit is not None:
                audit.append((day, ticker, reason, before, cost))

        fills = transactions.pop(day, [])
        require(len(fills) == 2 * len(winners), f"Incorrect fill count on {day}")
        for i, fill in enumerate(fills):
            entry = i < len(winners)
            ticker = winners[i % len(winners)]
            session = "open" if entry else "close"
            qty = amount if entry else -amount
            key = day, ticker
            require((fill["ticker"], fill["session"], int(fill["signed_shares"])) ==
                    (ticker, session, qty), f"Execution order mismatch {key}")
            price = D(str(prices[key][session])) * (1 + slip if entry else 1 - slip)
            cost = abs(qty) * price * fee_rate
            require(price == D(fill["price"]) and cost == D(fill["fee"]), f"Price or fee {key}")
            fees += cost
            cash -= price * qty + cost
            require(cash >= 0, f"Borrowing on {day}")
        filled += len(winners)
        require(cash == D(row["equity"]) == D(row["cash"])
                and fees == D(row["fees"]), f"Balance on {day}")
    info = summary[folder.name]
    require(len(days) == summary["sessions"] and days == sorted(set(days))
            and days[0] == summary["first"] and days[-1] == summary["last"]
            and not transactions and not requests and not rejects
            and cash == D(info["final"]) and fees == D(info["fees"])
            and filled == info["closed_trades"] and rejection_count == info["rejected"],
            f"Order mismatch in {folder}")
    return 2 * filled


def check_overnight(folder, prices, summary):
    """Rebuild unit balances and valuation totals independently of hold()."""
    stats = summary["overnight_all"]
    days = sorted({day for day, _ in prices if summary["first"] <= day <= summary["last"]})
    cash = D(summary["cash"])
    units = {}
    for row in read(folder / "entries.csv"):
        day, symbol = row["date"], row["ticker"]
        qty = int(row["shares"])
        value = D(prices[day, symbol]["open"]) * qty
        require(day == days[0] and symbol not in units and qty == summary["shares"]
                and D(row["fee"]) == value / 1000 and D(row["price"]) * qty == value,
                f"Bad opening holding {symbol}")
        units[symbol] = qty
        cash -= value + value / 1000
    require(len(units) == summary["symbols"], "Incomplete basket")
    def group(file, field="date"):
        result = defaultdict(list)
        for item in read(folder / file):
            result[item[field]].append(item)
        return result

    schemes = {s.event_id: s for s in SCHEMES}
    expected = {}
    events = group("events.csv", "boundary")
    marks = group("marks.csv")
    claims = group("claim_marks.csv")
    payouts = group("recipient_income.csv")
    gaps = {(r["date"], r["ticker"]): r for r in read(folder / "gap_marks.csv")}
    original_income = income = D(0)
    daily = list(read(folder / "modeled_equity.csv"))
    require([row["date"] for row in daily] == days, "Missing or duplicate overnight dates")
    for row in daily:
        day = row["date"]
        for item in events.pop(day, []):
            sym = item["ticker"]
            require(int(item["before"]) == units[sym], f"Eligibility error {day} {sym}")
            if item["source"] in schemes:
                scheme = schemes[item["source"]]
                for leg in scheme.legs:
                    ratio = Fraction(leg.ratio.replace(":", "/"))
                    expected[scheme.event_id, leg.leg_id] = units[sym] * ratio
            units[sym] = int(item["after"])
            if not units[sym]:
                del units[sym]
            original_income += D(item["gross_dividend"])
        originals = D(0)
        seen = set()
        for mark in marks.pop(day, []):
            sym = mark["ticker"]
            require(sym not in seen and units.get(sym) == int(mark["units"]), f"Unit error {day} {sym}")
            seen.add(sym)
            if (day, sym) in prices:
                price = D(prices[day, sym]["close"])
                require(mark["series"] == "EQ" and price == D(mark["close"]), "EQ price mismatch")
            else:
                gap = gaps.pop((day, sym))
                price = D(gap["close"])
                require(gap["price_date"] <= day and price > 0
                        and price * units[sym] == D(gap["value"]), "Invalid gap valuation")
            originals += price * units[sym]
        require(seen == units.keys(), f"Incomplete marks {day}")
        covered = set()
        whole = fractions = pending = D(0)
        for item in claims.pop(day, []):
            key = item["event"], item["leg"]
            qty = int(item["whole"])
            value = D(item["whole_value"])
            require(value == qty * D(item["close"]), f"Claim price mismatch {key}")
            if item["leg"] == "bundle":
                keys = {(key[0], leg.leg_id) for leg in schemes[key[0]].legs}
                require(all(leg.listing > day and qty == expected[key[0], leg.leg_id]
                            for leg in schemes[key[0]].legs), "Invalid prelisting bundle")
                pending += value
            else:
                keys = {key}
                require(qty + Fraction(item["fraction"]) == expected[key], f"Ratio mismatch {key}")
                whole += value
                fractions += D(item["fraction_value"])
            require(not covered.intersection(keys), f"Repeated claim {day}")
            covered.update(keys)
        require(covered == expected.keys(), f"Missing claim on {day}")
        for payment in payouts.pop(day, []):
            income += D(payment["dividend"]) * int(payment["units"])
        totals = (cash, originals, original_income, whole, fractions, pending, income)
        fields = "cash originals dividends whole fractions prelisting income".split()
        require(tuple(D(row[k]) for k in fields) == totals and D(row["equity"]) == sum(totals),
                f"Overnight ledger mismatch {day}")
    require(not any((marks, gaps, claims, payouts, events)) and len(expected) == stats["claims"]
            and D(daily[-1]["equity"]) == D(stats["final"]), "Incomplete overnight ledger")
    print(len(days), "overnight valuations and", len(expected), "claim legs reconciled")


def verify(folder):
    summary = json.loads((folder / "summary.json").read_text())
    market = load()
    prices = {(r["date"], r["ticker"]): r for r in read(dataset.OUTPUT)}
    dates = sorted({day for day, _ in prices})
    prior = dict(zip(dates[1:], dates))
    universe = {s for _, s in prices}
    seen, eligible, entries = set(), set(), set()
    for row in read(folder / "signals.csv"):
        key = day, ticker = row["execution_date"], row["ticker"]
        require(key not in seen and ticker in universe and prior.get(day) == row["decision_date"]
                and summary["first"] <= day <= summary["last"]
                and row["target"] in ("", "0", str(summary["shares"])), f"Invalid signal {key}")
        seen.add(key)
        if row["target"]:
            eligible.add(key)
            if int(row["target"]):
                entries.add(key)
    require(len(universe) == summary["symbols"] and len(seen) == len(universe) * summary["sessions"]
            and len(seen - eligible) == summary["unavailable"], "Incomplete universe")
    for name, rate, slip in (("intraday", ".001", "0"), ("intraday_baseline", ".001", "0"),
                             ("no_fee", "0", "0"), ("double_fee", ".002", "0"),
                             ("slippage_5bps", ".001", ".0005")):
        expected = eligible if name == "intraday_baseline" else entries
        audit = []
        count = check_scenario(folder / name, prices, expected, summary, D(rate), D(slip),
                               market=market, audit=audit)
        shortages = [cost - cash for _, _, reason, cash, cost in audit if reason == "insufficient cash"]
        print(name, count, "fills reconciled,", len(audit), "rejections verified,",
              len(shortages), "cash shortages, smallest INR", min(shortages, default=0))
    check_overnight(folder / "hold_all", prices, summary)
    chart(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/study"))
    verify(parser.parse_args().output)
