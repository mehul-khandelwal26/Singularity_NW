"""Replay intraday orders and overnight entitlements from the source records."""
import argparse
import csv
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal as D
from fractions import Fraction
from pathlib import Path
from statistics import mean, stdev

from data import dataset, portfolio_events
from data.cleaning import END, EVALUATION
from data.market import load
from data.portfolio_terms import SCHEMES
from data.share_basis import AUTOMATIC
from . import bse
from .hold import catalogue
from .overnight import fraction_rate, mark_origin, supplementary_income
from .report import chart


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def require(valid, message):
    if not valid:
        raise ValueError(message)


def calendar(prices, summary, market):
    first, last = summary["first"], summary["last"]
    if market is not None:
        days = [str(d) for d in market.sessions(date.fromisoformat(first), date.fromisoformat(last))]
    else:
        days = sorted({d for d, _ in prices if first <= d <= last})
    require(days and days[0] == first and days[-1] == last and len(days) == summary["sessions"],
            "Study dates do not match the trading calendar")
    return days


def check_metrics(info, expected, label):
    for field, value in expected.items():
        if field in info:
            actual = info[field]
            require((actual is None and value is None) or
                    (actual is not None and value is not None and D(actual) == value),
                    f"Incorrect {field} in {label}")


def check_claim_price(item, scheme, leg, when, markets):
    """Check reported values against source quotes and the stated fraction policy."""
    bars = markets[leg.isin]
    price = D(str(bars[when]["close"]))
    part = Fraction(item["fraction"])
    rate, method = (fraction_rate(scheme.origin, leg.leg_id, when, bars)
                    if part else (None, "whole only"))
    expected = (price if rate is None else rate) * part.numerator / part.denominator
    require(price == D(item["close"]) and D(item["fraction_value"]) == expected
            and item["method"] == method, f"Invalid claim price for {leg.isin} on {when}")


def check_scenario(folder, prices, expected, summary, fee_rate, slip, *, market=None, audit=None):
    """Rebuild the expected order sequence from signals, never from fill order."""
    initial = peak = cash = D(summary["cash"])
    turnover = max_drawdown = D(0)
    returns, balances = [], []
    traded = set()
    wins = 0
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
    days = calendar(prices, summary, market)
    for day, row in zip(days, read(folder / "equity.csv"), strict=True):
        require(day == row["date"], f"Expected session {day}, got {row['date']}")
        previous = cash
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
        outlays = {}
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
            turnover += abs(qty) * price
            traded.add(ticker)
            if entry:
                outlays[ticker] = price * qty + cost
            else:
                wins += int(-price * qty - cost > outlays[ticker])
            cash -= price * qty + cost
            require(cash >= 0, f"Borrowing on {day}")
        filled += len(winners)
        require(cash == D(row["equity"]) == D(row["cash"])
                and fees == D(row["fees"]), f"Balance on {day}")
        peak = max(peak, cash)
        drawdown = (peak - cash) / peak
        max_drawdown = max(max_drawdown, drawdown)
        balances.append(cash)
        returns.append(cash / previous - 1)
        # Every position closes daily, so all net changes are realized.
        for field, value in (("realized", cash - initial), ("unrealized", 0),
                             ("daily_return", returns[-1]), ("drawdown", drawdown)):
            require(D(row[field]) == value, f"Incorrect {field} on {day}")
    info = summary[folder.name]
    require(not transactions and not requests and not rejects
            and cash == D(info["final"]) and fees == D(info["fees"])
            and filled == info["closed_trades"] and rejection_count == info["rejected"],
            f"Order mismatch in {folder}")
    volatility = stdev(returns) if len(days) > 1 else None
    elapsed = (date.fromisoformat(days[-1]) - date.fromisoformat(days[0])).days
    check_metrics(info, dict(total_return=cash/initial-1, max_drawdown=max_drawdown,
                             daily_volatility=volatility, turnover=turnover/mean(balances),
                             daily_sharpe=mean(returns)/volatility if volatility else None,
                             win_rate=D(wins)/filled if filled else None,
                             cagr=(cash/initial)**(D("365.25")/elapsed)-1 if elapsed >= 730 else None,
                             fills=2*filled, tickers_filled=len(traded)), folder.name)
    return 2 * filled


def check_events(day, terms, reported, units, expected):
    """Derive each entitlement from the catalogue and the previous closing units."""
    before = units.copy()
    journal = {}
    changed = set()
    dividend = D(0)
    for sym, kind, value, source in terms:
        if sym not in before:
            continue
        qty = after = before[sym]
        credit = D(0)
        require(source not in journal, f"Duplicate source {source} on {day}")
        if kind == "dividend":
            credit = qty * value
            dividend += credit
        else:
            require(sym not in changed, f"Ambiguous share basis on {day} for {sym}")
            changed.add(sym)
            if kind in AUTOMATIC:
                result = qty * Fraction(value)
                require(result > 0 and result.denominator == 1, f"Invalid share change on {day}")
                after = int(result)
            else:
                require(value.event_id == source and value.origin == sym and value.category == kind,
                        f"Wrong scheme on {day} for {sym}")
                for leg in value.legs:
                    expected[source, leg.leg_id] = qty * Fraction(leg.ratio.replace(":", "/"))
                if kind in ("merger", "conversion", "restructuring"):
                    after = 0
            if after:
                units[sym] = after
            else:
                del units[sym]
        journal[source] = sym, kind, qty, after, credit
    for item in reported:
        record = (item["ticker"], item["type"], int(item["before"]), int(item["after"]),
                  D(item["gross_dividend"]))
        require(journal.pop(item["source"], None) == record,
                f"Incorrect event on {day} for {item['ticker']} ({item['source']})")
    require(not journal, f"Missing event on {day}: {list(journal)}")
    return dividend


def check_overnight(folder, prices, summary, *, market=None):
    """Rebuild unit balances and valuation totals independently of hold()."""
    stats = summary["overnight_all"]
    days = calendar(prices, summary, market)
    initial = peak = previous = cash = D(summary["cash"])
    worst = D(0)
    terms = catalogue()
    units = {}
    for row in read(folder / "entries.csv"):
        day, symbol = row["date"], row["ticker"]
        qty = int(row["shares"])
        require((day, symbol) in prices, f"Unknown holding {symbol} on {day}")
        value = D(str(prices[day, symbol]["open"])) * qty
        require(day == days[0] and symbol not in units and qty == summary["shares"]
                and D(row["fee"]) == value / 1000 and D(row["price"]) * qty == value,
                f"Bad opening holding {symbol}")
        units[symbol] = qty
        cash -= value + value / 1000
    require(len(units) == summary["symbols"] and cash >= 0, "Incomplete or unfunded basket")

    def group(file, field="date"):
        result = defaultdict(list)
        for item in read(folder / file):
            result[item[field]].append(item)
        return result

    schemes = {s.event_id: s for s in SCHEMES}
    definitions = {(s.event_id, leg.leg_id): (s, leg) for s in SCHEMES for leg in s.legs}
    expected = {}
    events = group("events.csv", "boundary")
    marks = group("marks.csv")
    claims = group("claim_marks.csv")
    payouts = group("recipient_income.csv")
    rates = supplementary_income(terms) if claims else {}
    markets = portfolio_events.market_rows() if claims else {}
    gaps = {}
    for gap in read(folder / "gap_marks.csv"):
        key = gap["date"], gap["ticker"]
        require(key not in gaps, f"Duplicate gap {key}")
        gaps[key] = gap
    other = bse.prices() if any(s == "SPICEJET" for _, s in gaps) else {}
    last_quotes = {}
    original_income = income = D(0)
    daily = list(read(folder / "modeled_equity.csv"))
    require([row["date"] for row in daily] == days, "Missing or duplicate overnight dates")
    for row, strict in zip(daily, read(folder / "equity.csv"), strict=True):
        day = row["date"]
        when = date.fromisoformat(day)
        # First-open buyers have no entitlement on the entry date.
        source = terms.get(when, ()) if day != days[0] else ()
        original_income += check_events(day, source, events.pop(day, []), units, expected)
        originals = stale = D(0)
        missing = 0
        seen = set()
        for mark in marks.pop(day, []):
            sym = mark["ticker"]
            require(sym not in seen and units.get(sym) == int(mark["units"]), f"Unit error {day} {sym}")
            seen.add(sym)
            if (day, sym) in prices:
                price = D(str(prices[day, sym]["close"]))
                require(mark["series"] == "EQ" and price == D(mark["close"]), "EQ price mismatch")
                last_quotes[sym] = when, price, "NSE EQ"
            else:
                missing += 1
                gap = gaps.pop((day, sym), None)
                require(gap is not None and int(gap["units"]) == units[sym], f"Invalid gap {day} {sym}")
                require(market is not None, f"Market required for gap on {day}")
                raw = market.history(sym, when, as_of=when)
                # Carry the last quote under the frozen portfolio key even
                # when the dated trading symbol changed (IBREALEST to EMBDL).
                bar = dict(raw[0], ticker=sym) if raw else dict(ticker=sym, series="", close="")
                price, label, quoted = mark_origin(bar, when, last_quotes, other)
                require(mark["series"] == bar["series"] and mark["close"] == str(bar["close"])
                        and gap["source"] == label and gap["price_date"] == str(quoted)
                        and price == D(gap["close"]) and price * units[sym] == D(gap["value"]),
                        f"Invalid gap valuation on {day} for {sym}")
                if gap["price_date"] < day:
                    stale += price * units[sym]
            originals += price * units[sym]
        require(seen == units.keys(), f"Incomplete marks {day}")
        require(strict["date"] == day and D(strict["cash"]) == cash
                and D(strict["accrued_dividends"]) == original_income
                and int(strict["claims"]) == len(expected) and int(strict["missing"]) == missing
                and (strict["equity"] == "" if missing or expected else
                     D(strict["equity"]) == cash + originals + original_income),
                f"Strict ledger mismatch on {day}")
        covered = set()
        due = []
        whole = fractions = pending = D(0)
        for item in claims.pop(day, []):
            key = item["event"], item["leg"]
            qty = int(item["whole"])
            value = D(item["whole_value"])
            require(key[0] in schemes and item["origin"] == schemes[key[0]].origin and
                    D(item["close"]) > 0 and value == qty * D(item["close"]), f"Claim price mismatch {key}")
            if item["leg"] == "bundle":
                scheme = schemes[key[0]]
                keys = {(key[0], leg.leg_id) for leg in scheme.legs}
                require(scheme.category == "demerger" and keys <= expected.keys() and
                        all(leg.listing > day and qty == expected[key[0], leg.leg_id]
                            for leg in scheme.legs), "Invalid prelisting bundle")
                parent = markets[scheme.isin]
                ex = date.fromisoformat(scheme.ex)
                prior = max(d for d in parent if d < ex)
                proxy = D(str(parent[prior]["close"])) - D(str(parent[ex]["open"]))
                require(D(item["close"]) == proxy and D(item["fraction_value"]) == 0,
                        f"Bundle price mismatch {day}")
                pending += value
            else:
                keys = {key}
                require(key in expected and qty == int(expected[key])
                        and qty + Fraction(item["fraction"]) == expected[key], f"Ratio mismatch {key}")
                scheme, leg = definitions[key]
                # A merger claim can reference an already quoted successor.
                # Only newly demerged securities need the prelisting bundle.
                require(item["isin"] == leg.isin and
                        (scheme.category != "demerger" or day >= leg.listing),
                        f"Invalid leg {key} on {day}")
                check_claim_price(item, scheme, leg, when, markets)
                rate = rates.get(when, {}).get(leg.ticker, D(0))
                if qty and rate and day > (scheme.ex or scheme.suspension):
                    due.append((scheme.origin, leg.isin, qty, rate, qty * rate))
                whole += value
                fractions += D(item["fraction_value"])
            require(not covered.intersection(keys), f"Repeated claim {day}")
            covered.update(keys)
        require(covered == expected.keys(), f"Missing claim on {day}")
        payments = [(p["origin"], p["isin"], int(p["units"]), D(p["dividend"]), D(p["amount"]))
                    for p in payouts.pop(day, [])]
        require(sorted(payments) == sorted(due), f"Incorrect recipient income on {day}")
        income += sum(p[-1] for p in due)
        totals = (cash, originals, original_income, whole, fractions, pending, income)
        fields = "cash originals dividends whole fractions prelisting income".split()
        equity = sum(totals)
        peak = max(peak, equity)
        fall = 1 - equity / peak
        worst = max(worst, fall)
        require(tuple(D(row[k]) for k in fields) == totals and D(row["equity"]) == equity
                and D(row["stale_in_originals"]) == stale
                and D(row["daily_return"]) == equity / previous - 1 and D(row["drawdown"]) == fall,
                f"Overnight ledger mismatch {day}")
        previous = equity
    check_metrics(stats, dict(total_return=equity/initial-1, max_drawdown=worst, sessions=len(days),
                              recipient_income=income, fractions=fractions, ending_whole_value=whole,
                              stale_at_end=stale, pending_group_value=pending,
                              ending_excluding_fractions_and_stale=equity-fractions-stale), "overnight_all")
    require(not any((marks, gaps, claims, payouts, events)) and len(expected) == stats["claims"]
            and D(daily[-1]["equity"]) == D(stats["final"]), "Incomplete overnight ledger")
    print(len(days), "overnight valuations and", len(expected), "claim legs reconciled")


def verify(folder):
    summary = json.loads((folder / "summary.json").read_text())
    market = load()
    prices = {(r["date"], r["ticker"]): r for r in read(dataset.OUTPUT)}
    dates = [str(day) for day in market.sessions(date.fromisoformat(min(d for d, _ in prices)), END)]
    study_days = market.sessions(EVALUATION, END)
    require((summary["first"], summary["last"], summary["sessions"], summary["cash"], summary["shares"])
            == (str(study_days[0]), str(study_days[-1]), len(study_days), 1000000, 5),
            "Incorrect study dates or opening parameters")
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
    check_overnight(folder / "hold_all", prices, summary, market=market)
    chart(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/study"))
    verify(parser.parse_args().output)
