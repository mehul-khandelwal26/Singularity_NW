"""Replay intraday orders and overnight entitlements from the source records."""
import argparse
import csv
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal as D, localcontext
from fractions import Fraction
from io import BytesIO, TextIOWrapper
from pathlib import Path
from statistics import mean, stdev

from data import actions, dataset, portfolio_events, security_history, snapshot
from data.bhavcopy.calendar import FIRST
from data.cleaning import END, EVALUATION
from data.market import load
from data.portfolio_terms import SCHEMES
from data.share_basis import AUTOMATIC
from . import bse, schema
from .hold import catalogue, validate_boundaries
from .overnight import supplementary_income, supporting_prices
from .portfolio import amount, precision
from .quotes import checked_sessions, permitted
from .report import chart_text


def read(path):
    with TextIOWrapper(BytesIO(snapshot.content(path)), encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, [])
        if not header or len(set(header)) != len(header):
            raise ValueError(f"Invalid header {path}")
        integers = {"signed_shares", "shares", "units", "sessions", "whole", "before",
                    "after", "missing", "claims"}
        numbers = set(("cash equity realized unrealized fees daily_return drawdown weight_turnover price fee "
                       "initial final return price_equity dividend accrued gross_equity close "
                       "gross_dividend accrued_dividends whole_value fraction_value amount value "
                       "originals dividends fractions prelisting income stale_in_originals").split())
        numeric = numbers.intersection(header)
        integral = integers.intersection(header)
        if path.name == "modeled_equity.csv":
            numeric.add("whole")
            integral.discard("whole")
        for values in reader:
            row = dict(zip(header, values, strict=True))
            for field in integral:
                if not re.fullmatch(r"-?(0|[1-9][0-9]*)", row[field]):
                    raise ValueError(f"Invalid integer {path}:{reader.line_num} {field}")
            for field in numeric:
                if row[field] == "" and field in ("close", "equity"):
                    continue
                if not schema.decimal_string(row[field]):
                    raise ValueError(f"Invalid number {path}:{reader.line_num} {field}")
            yield row


def require(valid, message):
    if not valid:
        raise ValueError(message)


def calendar(prices, summary, market):
    first, last = summary["first"], summary["last"]
    if market is not None:
        days = [str(d) for d in checked_sessions(market, date.fromisoformat(first), date.fromisoformat(last))]
    else:
        days = sorted({d for d, _ in prices if first <= d <= last})
    require(days and days[0] == first and days[-1] == last and len(days) == summary["sessions"],
            "Study dates do not match the trading calendar")
    return days


def check_metrics(info, expected, label):
    for field, value in expected.items():
        require(field in info, f"Missing {field} in {label}")
        actual = info[field]
        if value is None:
            valid = actual is None
        elif type(value) is int:
            valid = type(actual) is int and actual == value
        else:
            valid = (type(actual) in (int, D) or schema.decimal_string(actual)) and D(actual) == value
        require(valid, f"Incorrect {field} in {label}")


def ledger_metrics(info, expected, label, full):
    # Standalone ledger probes can supply a projection. A study always
    # requires the closed schema, even for null or zero metrics.
    if not full:
        expected = {k: v for k, v in expected.items() if k in info}
    check_metrics(info, expected, label)


def check_periods(folder, days, balances, initial):
    rows = []
    for label, lo, hi in (("build", 2021, 2023), ("validation", 2024, 2024), ("test", 2025, 2026)):
        indices = [i for i, d in enumerate(days) if lo <= int(d[:4]) <= hi]
        if indices:
            i, j = indices[0], indices[-1]
            opening = balances[i-1] if i else initial
            rows.append((label, days[i], days[j], str(j-i+1), opening, balances[j],
                         (balances[j] - opening) / opening))
    for row, expected in zip(read(folder / "periods.csv"), rows, strict=True):
        actual = tuple(row.values())
        require(actual[:4] + tuple(map(D, actual[4:])) == expected,
                f"Incorrect period {folder.name} {expected[0]}")


@precision()
def check_claim_price(item, scheme, leg, when, markets):
    """Check reported values against source quotes and the stated fraction policy."""
    bars = markets[leg.isin]
    bar = bars[when]
    symbol, isin, _ = security_history.expected(leg.ticker, leg.isin, when)
    require(bar["series"] in ("EQ", "BE") and bar["volume"] > 0
            and (bar["symbol"], bar["isin"]) == (symbol, isin), f"Invalid quote {leg.isin} {when}")
    price = D(str(bar["close"]))
    part = Fraction(item["fraction"])
    rate, method = price, "floating fraction" if part else "whole only"
    if part and scheme.origin == "MINDTREE" and when >= date(2022, 12, 31):
        quotes = [D(str(v["close"])) for d, v in bars.items() if date(2022, 12, 5) <= d < date(2023, 1, 1)]
        rate, method = sum(quotes)/len(quotes), "December close average estimate"
    elif part and scheme.origin == "TATACOFFEE" and when >= date(2024, 3, 13):
        rate = {"coffee_merger": D("20.812")*55, "plantation_transfer": D("52.395")*22}[leg.leg_id]
        method = "issuer unit rate"
    elif part and scheme.origin == "TV18BRDCST" and when >= date(2024, 12, 20):
        rate, method = D(18985671)/254110, "pooled distribution average"
    expected = rate * part.numerator / part.denominator
    require(price == D(item["close"]) and D(item["fraction_value"]) == expected
            and item["method"] == method, f"Invalid claim price for {leg.isin} on {when}")


def risk_metrics(balances, initial, elapsed):
    # Reconstruct from the money ledger, independently of rounded CSV returns.
    final = balances[-1]
    with localcontext() as ctx:
        ctx.prec = 272
        returns = [(v - prev) / prev for v, prev in zip(balances, [initial] + balances[:-1])]
    vol = stdev(returns) if len(returns) > 1 else None
    ratio = mean(returns) / vol if vol else None
    lower = upper = growth = None
    if ratio is not None:
        radius = ((1 + ratio * ratio / 2) / len(returns)).sqrt() * D("1.96")
        lower, upper = ratio - radius, ratio + radius
    if elapsed >= 730:
        with localcontext() as ctx:
            ctx.prec = 160
            rate = (final / initial) ** (D("365.25") / elapsed) - 1
        growth = +rate
    return dict(daily_volatility=vol, daily_sharpe=ratio, daily_sharpe_low95=lower,
                daily_sharpe_high95=upper, cagr=growth)


def check_scenario(folder, prices, expected, summary, fee_rate, slip, *, market=None, audit=None, series=None):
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
    last_day = ""
    for fill in read(folder / "trades.csv"):
        require(fill["date"] >= last_day, f"Unordered trade in {folder}")
        last_day = fill["date"]
        transactions[fill["date"]].append(fill)
    rejects = {}
    last_day = ""
    for row in read(folder / "rejected.csv"):
        require(row["date"] >= last_day, f"Unordered rejection in {folder}")
        last_day = row["date"]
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
            if market is not None and not permitted(market, ticker, date.fromisoformat(day)):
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
        returns.append((cash - previous) / previous)
        if "weight_turnover" in row or series is not None:
            require(D(row["weight_turnover"]) == 0, f"Non-flat closing weights on {day}")
        # Every position closes daily, so all net changes are realized.
        for field, value in (("realized", cash - initial), ("unrealized", 0),
                             ("daily_return", returns[-1]), ("drawdown", drawdown)):
            require(D(row[field]) == value, f"Incorrect {field} on {day}")
    info = summary[folder.name]
    require(not transactions and not requests and not rejects
            and info["final"] is not None and cash == D(info["final"]) and fees == D(info["fees"])
            and filled == info["closed_trades"] and rejection_count == info["rejected"],
            f"Order mismatch in {folder}")
    elapsed = (date.fromisoformat(days[-1]) - date.fromisoformat(days[0])).days
    if series is not None:
        check_periods(folder, days, balances, initial)
        series[folder.name] = [dict(date=d, equity=v) for d, v in zip(days, balances)]
    ledger_metrics(info, dict(total_return=(cash-initial)/initial, max_drawdown=max_drawdown,
                             mean_weight_turnover=D(0), turnover=turnover/mean(balances),
                             **risk_metrics(balances, initial, elapsed),
                             win_rate=D(wins)/filled if filled else None,
                             fills=2*filled, tickers_filled=len(traded)), folder.name, series is not None or "schema" in summary)
    return 2 * filled


def check_events(day, terms, reported, units, expected):
    """Derive each entitlement from the catalogue and the previous closing units."""
    boundary = date.fromisoformat(day)
    terms = validate_boundaries({boundary: terms}, symbols=units)[boundary]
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
            credit = qty * amount(value)
            dividend += credit
        else:
            require(sym not in changed, f"Ambiguous share basis on {day} for {sym}")
            changed.add(sym)
            if kind in AUTOMATIC:
                result = qty * Fraction(value)
                require(result > 0 and result.denominator == 1, f"Invalid share change on {day}")
                after = int(result)
            else:
                require(value.event_id == source and value.origin == sym and value.category == kind
                        and (value.ex or value.suspension or value.record) == day,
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


@precision(128)
def check_overnight(folder, prices, summary, *, market=None, symbols=None, terms=None):
    """Rebuild unit balances and valuation totals independently of hold()."""
    stats = summary["overnight_all"]
    days = calendar(prices, summary, market)
    initial = peak = previous = cash = D(summary["cash"])
    worst = D(0)
    full = symbols is not None
    modeled = not full or folder.name == "hold_all"
    terms = validate_boundaries(catalogue() if terms is None else terms,
                                list(map(date.fromisoformat, days)))
    units = {}
    fees = D(0)
    for row in read(folder / "entries.csv"):
        day, symbol = row["date"], row["ticker"]
        qty = int(row["shares"])
        require((day, symbol) in prices, f"Unknown holding {symbol} on {day}")
        opening = D(str(prices[day, symbol]["open"]))
        value = opening * qty
        require(day == days[0] and symbol not in units and qty == summary["shares"]
                and D(row["fee"]) == value / 1000 and D(row["price"]) == opening,
                f"Bad opening holding {symbol}")
        if full:
            require(symbol in symbols and int(prices[day, symbol]["volume"]) >= qty
                    and permitted(market, symbol, date.fromisoformat(day)),
                    f"Invalid basket entry {symbol}")
        fees += value/1000
        units[symbol] = qty
        cash -= value + value / 1000
    complete = units.keys() == symbols if full else len(units) == summary["symbols"]
    require(complete and cash >= 0, "Incomplete or unfunded basket")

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
    event_count = sum(map(len, events.values()))
    claims = group("claim_marks.csv") if modeled else {}
    payouts = group("recipient_income.csv") if modeled else {}
    if full and modeled:
        require(list(read(folder / "ending_claims.csv")) == claims.get(days[-1], []),
                "Ending claims differ from final daily marks")
    rates = supplementary_income(terms) if claims else {}
    markets = supporting_prices() if claims else {}
    gaps = {}
    sources = Counter()
    missing_rows = []
    blanks = 0
    for gap in read(folder / "gap_marks.csv") if modeled else ():
        key = gap["date"], gap["ticker"]
        require(key not in gaps, f"Duplicate gap {key}")
        gaps[key] = gap
    other = bse.prices() if any(s == "SPICEJET" for _, s in gaps) else {}
    last_quotes = {}
    original_income = income = D(0)
    daily = list(read(folder / "modeled_equity.csv")) if modeled else [dict(date=d) for d in days]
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
                require(modeled, f"Unexpected missing small basket quote {day} {sym}")
                missing += 1
                gap = gaps.pop((day, sym), None)
                require(gap is not None and int(gap["units"]) == units[sym], f"Invalid gap {day} {sym}")
                require(market is not None, f"Market required for gap on {day}")
                raw = market.history(sym, when, as_of=when)
                # Carry the last quote under the frozen portfolio key even
                # when the dated trading symbol changed (IBREALEST to EMBDL).
                bar = dict(raw[0], ticker=sym) if raw else dict(ticker=sym, series="", close="")
                missing_rows.append((day, sym, bar["series"] or "missing"))
                if raw or (sym == "SPICEJET" and when in other):
                    label = "NSE BE" if raw else "BSE"
                    price = D(str(bar["close"])) if raw else other[when]
                    quoted = when
                    last_quotes[sym] = when, price, label
                else:
                    allowed = ((sym == "IBREALEST" and "2026-04-10" <= day < "2026-05-06")
                               or (sym == "SPICEJET" and
                                   ("2023-05-02" <= day < "2024-07-08" or day >= "2026-12-10")))
                    require(allowed and sym in last_quotes, f"Unsupported carry {sym} {day}")
                    quoted, price, prior_source = last_quotes[sym]
                    label = "carried " + prior_source
                sources[label] += 1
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
        strict_value = None if missing or expected else cash + originals + original_income
        blanks += strict_value is None
        if not modeled:
            require(not expected, f"Unexpected claim in {folder.name}")
            continue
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
                require((item["isin"], item["fraction"], item["method"]) ==
                        ("", "", "prelisting group estimate"), f"Incorrect bundle metadata {day}")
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
                        and item["fraction"] == str(expected[key]-qty), f"Ratio mismatch {key}")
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
        fall = (peak - equity) / peak
        change = (equity - previous) / previous
        # Unversioned, standalone basket reports used 28-digit quotients.
        # Keep their ratio contract without rounding any money or unit price.
        if not full and "schema" not in summary:
            with localcontext(prec=28):
                change, fall = equity / previous - 1, 1 - equity / peak
        worst = max(worst, fall)
        require(tuple(D(row[k]) for k in fields) == totals and D(row["equity"]) == equity
                and D(row["stale_in_originals"]) == stale
                and D(row["daily_return"]) == change and D(row["drawdown"]) == fall,
                f"Overnight ledger mismatch {day}")
        previous = equity
    require(not any((marks, gaps, claims, payouts, events)), f"Unexpected rows in {folder}")
    if full:
        require(Counter(tuple(r.values()) for r in read(folder / "gaps.csv")) == Counter(missing_rows),
                f"Incorrect gap inventory in {folder}")
        inventory = []
        for key, units_due in expected.items():
            scheme, leg = definitions[key]
            inventory.append((scheme.ex or scheme.suspension, scheme.origin, *key, leg.isin,
                              str(int(units_due)), str(units_due-int(units_due)), leg.fraction_policy))
        require(Counter(tuple(r.values()) for r in read(folder / "claims.csv")) == Counter(inventory),
                f"Incorrect claim inventory in {folder}")
        check_metrics(summary[folder.name], dict(initial=initial, final=strict_value,
                      fees=fees, dividends=original_income, events=event_count, claims=len(expected),
                      missing_marks=len(missing_rows), unvalued_days=blanks), folder.name)
        if not modeled:
            return
        require(stats["basis"] == "modeled economic value, not confirmed settlement"
                and stats["gap_marks"] == dict(sources), "Incorrect valuation basis or source counts")
    ledger_metrics(stats, dict(total_return=(equity-initial)/initial, max_drawdown=worst, sessions=len(days),
                              recipient_income=income, fractions=fractions, ending_whole_value=whole,
                              stale_at_end=stale, pending_group_value=pending,
                              ending_excluding_fractions_and_stale=equity-fractions-stale), "overnight_all", full)
    require(len(expected) == stats["claims"]
            and stats["final"] is not None and D(daily[-1]["equity"]) == D(stats["final"]), "Incomplete overnight ledger")
    print(len(days), "overnight valuations and", len(expected), "claim legs reconciled")


def signal_inputs():
    """Read notice terms directly, independently of the adjusted bars and readiness grid."""
    _, _, summary, audit = dataset.sources()
    folder, _ = dataset.checked(portfolio_events.OUTPUT, summary["inputs"]["portfolio"],
                                ("portfolio_events.csv",))
    notices = defaultdict(list)
    for row in actions.read(audit / "corporate_actions_normalized.csv"):
        if row["category"] in AUTOMATIC and row["status"] != "duplicate":
            notices[row["frozen"]].append(row)
    for row in actions.read(folder / "portfolio_events.csv"):
        if row["category"] == "demerger" and row["frozen"] == "True":
            notices[row["ticker"]].append(row)
    return notices


def target(window, ticker, prices, notices, market):
    a, _, c = window
    bars = [prices.get((d, ticker)) for d in window]
    if (not all(bars) or int(bars[-1]["volume"]) <= 0
            or not permitted(market, ticker, date.fromisoformat(c))):
        return ""
    closes = [Fraction(str(r["close"])) for r in bars]
    for event in notices:
        ex = event["ex_date"]
        if not a < ex <= c:
            continue
        if event["category"] == "demerger":
            if event["information_from"] <= c:
                return ""
            continue
        if event.get("announcement", "") >= c:
            continue
        conflict = event.get("conflict_from")
        confirmation = event.get("confirmation_session")
        if (not confirmation or confirmation > c or (conflict and conflict <= c)
                or (not conflict and event["eligible"] != "True")):
            return ""
        ratio = Fraction(event["ratio"].replace(":", "/")) + (event["category"] == "bonus")
        require(ratio == Fraction(event["factor"]), f"Wrong factor {ticker} {ex}")
        for i, day in enumerate(window):
            if day < ex:
                closes[i] /= ratio
    # The data contract rounds each rebased observation to 18 decimal places.
    x, y, z = (round(v * 10**18) for v in closes)
    return "5" if 2*z > x+y else "0"


def check_signals(folder, prices, market, notices, dates, start):
    entries, eligible = set(), set()
    rows = read(folder / "signals.csv")
    require(start >= 3, "Missing warm-up history")
    for i in range(start, len(dates)):
        window = dates[i-3:i]
        for ticker in sorted(market.universe):
            key = dates[i], ticker
            expected = target(window, ticker, prices, notices[ticker], market)
            row = next(rows, None)
            require(row is not None and tuple(row.values()) == (window[-1], *key, expected),
                    f"Incorrect signal {key}, expected {expected!r} at {window[-1]}, got {row}")
            if expected:
                eligible.add(key)
            if expected == "5":
                entries.add(key)
    require(next(rows, None) is None, "Unexpected signal rows")
    return entries, eligible


def check_infy(folder, prices, market, days, entries, eligible, terms, info):
    terms = validate_boundaries(terms, list(map(date.fromisoformat, days)), symbols=("INFY",))
    initial = previous = cash = peak = D(1000000)
    cost = realized = fees = gross = income = worst = D(0)
    qty = wins = closed = fills = 0
    prior_weight = Fraction(0)
    weight_changes = []
    returns, balances = [], []
    trades = read(folder / "trades.csv")
    require(not list(read(folder / "rejected.csv")), "Unexpected INFY rejection")
    for day, row, accrual in zip(days, read(folder / "equity.csv"),
                                  read(folder / "income.csv"), strict=True):
        when = date.fromisoformat(day)
        key = day, "INFY"
        credit = D(0)
        for ticker, kind, rate, source in terms.get(when, ()):
            if ticker == "INFY" and qty:
                require(kind == "dividend", f"Unsupported INFY event {source}")
                credit += qty * amount(rate)
        income += credit
        delta = (5 * (key in entries) - qty) if key in eligible else 0
        bar = prices.get(key)
        if delta:
            require(bar and permitted(market, "INFY", when)
                    and int(bar["volume"]) >= abs(delta), f"Blocked INFY fill {day}")
            price = D(bar["open"])
            fee = abs(delta)*price/1000
            trade = next(trades, None)
            require(trade and (trade["date"], trade["ticker"], int(trade["signed_shares"]),
                               D(trade["price"]), D(trade["fee"]), trade["session"])
                    == (day, "INFY", delta, price, fee, "open"), f"Incorrect INFY trade {day}")
            cash -= delta*price + fee
            fees += fee
            gross += abs(delta)*price
            fills += 1
            if delta > 0:
                cost = price*delta + fee
            else:
                profit = -price*delta - fee - cost
                realized += profit
                closed += 1
                wins += profit > 0
                cost = D(0)
            qty += delta
        require(cash >= 0 and (not qty or bar), f"Unfunded or unpriced INFY {day}")
        mark = qty*D(bar["close"]) if qty else D(0)
        equity = cash + mark
        peak = max(peak, equity)
        drawdown = (peak-equity)/peak
        worst = max(worst, drawdown)
        balances.append(equity)
        returns.append((equity-previous)/previous)
        weight = Fraction(mark) / Fraction(equity)
        distance = abs(weight - prior_weight) / 2
        weight_changes.append(D(distance.numerator) / distance.denominator)
        prior_weight = weight
        previous = equity
        require(row["date"] == day and tuple(map(D, list(row.values())[1:])) ==
                (cash, equity, realized, mark-cost, fees, returns[-1], drawdown, weight_changes[-1]),
                f"Incorrect INFY ledger {day}")
        require(accrual["date"] == day and tuple(map(D, list(accrual.values())[1:])) ==
                (equity, credit, income, equity+income), f"Incorrect INFY income {day}")
    require(next(trades, None) is None, "Extra INFY trades")
    check_periods(folder, days, balances, initial)
    elapsed = (date.fromisoformat(days[-1])-date.fromisoformat(days[0])).days
    check_metrics(info, dict(final=equity, fees=fees, rejected=0, fills=fills, closed_trades=closed,
                             tickers_filled=int(bool(fills)), win_rate=D(wins)/closed if closed else None,
                             dividends=income, gross_final=equity+income, total_return=(equity-initial)/initial,
                             **risk_metrics(balances, initial, elapsed),
                             mean_weight_turnover=mean(weight_changes),
                             turnover=gross/mean(balances), max_drawdown=worst), "overnight_infy")


@precision()
@snapshot.publication()
def verify(folder):
    schema.inventory(folder)
    summary = schema.summary(folder / "summary.json")
    market = load()
    prices = {}
    for row in read(dataset.OUTPUT):
        key = row["date"], row["ticker"]
        require(key not in prices, f"Duplicate price {key}")
        prices[key] = row
    dates = list(map(str, checked_sessions(market, FIRST, END)))
    # The convenient CSV and the cleaned publication have different trust
    # paths. Neither can independently override the other.
    observed = 0
    for ticker in market.universe:
        for bar in market.history(ticker, FIRST, as_of=END):
            if bar["series"] != "EQ":
                continue
            key = str(bar["date"]), ticker
            require(key in prices and all(prices[key][k] == str(bar[k]) for k in dataset.FIELDS[2:]),
                    f"Export differs from raw market {key}")
            observed += 1
    require(observed == len(prices), "Unexpected raw price rows")
    days = list(map(str, checked_sessions(market, EVALUATION, END)))
    require((summary["first"], summary["last"], summary["sessions"], summary["cash"],
             summary["shares"], summary["symbols"])
            == (days[0], days[-1], len(days), 1000000, 5, len(market.universe)),
            "Incorrect study parameters")
    entries, eligible = check_signals(folder, prices, market, signal_inputs(), dates, dates.index(days[0]))
    require(len(days)*len(market.universe)-len(eligible) == summary["unavailable"],
            "Incorrect availability")
    terms = validate_boundaries(catalogue(), list(map(date.fromisoformat, days)))
    check_infy(folder / "overnight_infy", prices, market, days, entries, eligible, terms,
               summary["overnight_infy"])
    series = {}
    for name, (rate, slip) in schema.SCENARIOS.items():
        expected = eligible if name == "intraday_baseline" else entries
        audit = []
        count = check_scenario(folder / name, prices, expected, summary, D(rate), D(slip),
                               market=market, audit=audit, series=series)
        shortages = [cost - cash for _, _, reason, cash, cost in audit if reason == "insufficient cash"]
        print(name, count, "fills reconciled,", len(audit), "rejections verified,",
              len(shortages), "cash shortages, smallest INR", min(shortages, default=0))
    for name, symbols in (("hold_infy", {"INFY"}),
                          ("share_changes", set("JUBLFOOD BPCL MAZDOCK NAUKRI COFORGE METROPOLIS".split())),
                          ("hold_all", set(market.universe))):
        check_overnight(folder / name, prices, summary, market=market, symbols=symbols, terms=terms)
    require((folder / "equity.svg").read_text(encoding="utf8") == chart_text(series),
            "Chart does not match verified balances")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/study"))
    verify(parser.parse_args().output)
