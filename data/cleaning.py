"""Audit frozen security coverage without synthesizing market bars."""
import argparse
import hashlib
import json
import shutil
import tempfile
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from . import actions, adjustments, portfolio_events, restrictions, security_history
from .share_basis import PendingAdjustment, validate_bar

OUTPUT = actions.DATA / "processed" / "cleaning"
WINDOWS = (20, 50, 100, 200, 252)
EVALUATION = date(2021, 12, 19)
END = adjustments.END
REVIEW_FIELDS = ("security_id", "date", "symbol", "isin", "series", "kind", "reference")


def inputs():
    # Check the whole portfolio publication, including its links to the
    # full-cutoff adjustments and refreshed Stage 6B evidence.
    tables, summary = portfolio_events.build()
    root = portfolio_events.OUTPUT
    pointer = json.loads((root / "current.json").read_text())
    with tempfile.TemporaryDirectory(dir=root) as temp:
        expected = actions.render(Path(temp), tables, summary,
                                  summary_name="portfolio_event_summary.json")
        if expected != pointer:
            raise ValueError("Stale portfolio snapshot")
        for name in pointer["hashes"]:
            if (root / pointer["version"] / name).read_bytes() != (Path(temp) / name).read_bytes():
                raise ValueError(f"Damaged portfolio input {name}")
    book, audit, current, _, days = adjustments.prepare(END)
    if current["stage6b"] != summary["stage6b"]:
        raise ValueError("Action audit changed during cleaning")
    folder = adjustments.OUTPUT / summary["adjustments"]["version"]
    market = pq.read_table(folder / "adjusted_observations.parquet")
    # Independent reconstruction starts from raw observations in prepare().
    # The output itself is an unchanged copy of the verified Stage 6D table.
    if not market.equals(adjustments.research_table(book)):
        raise ValueError("Published prices disagree with verified raw history")
    provenance = dict(portfolio=pointer, actions=current["stage6b"], adjustments=summary["adjustments"])
    return market, book, audit, tables["portfolio_events"], days, provenance


def check_source(rows, sessions, index):
    """Catch selected rows on closed dates or outside the confirmed identity map."""
    seen = set()
    for row in rows:
        day = row["date"]
        key = row["symbol"], row["isin"], day
        if day not in sessions or key not in index:
            raise ValueError(f"Off-calendar or unconfirmed identity {key}")
        if key in seen:
            raise ValueError(f"Duplicate or conflicting raw row {key}")
        seen.add(key)
        validate_bar(row)
        if row["series"] != index[key]:
            raise ValueError(f"Unexpected series {key}")
    if len(seen) != len(index):
        raise ValueError("Unmatched market observations")


def index_market(market, members, days):
    bars = defaultdict(dict)
    symbols = set(members.values())
    isins = set(members)
    index = {}
    for row in market.to_pylist():
        key = row["security_id"]
        day = row["date"]
        if members.get(key) != row["frozen"] or day in bars[key]:
            raise ValueError(f"Unknown or duplicate security-date {key} {day}")
        symbol, isin, _ = security_history.expected(row["frozen"], key, day)
        if (symbol, isin) != (row["symbol"], row["isin"]):
            raise ValueError("Unexpected trading identity")
        symbols.add(symbol)
        isins.add(isin)
        if (symbol, isin, day) in index:
            raise ValueError("Multiple frozen identities for one trading row")
        index[symbol, isin, day] = row["series"]
        bars[key][day] = row
    check_source(security_history.observations(symbols, isins, END), set(days), index)
    return bars


def classify(day, first, history_start, scheme, reason, rule=None):
    """Retrospective only. Neither endpoint of a price history is legal evidence."""
    if scheme and scheme["suspension"] and str(day) >= scheme["suspension"]:
        if rule:
            return "evidence overlap", "unresolved", scheme["event_id"] + " / " + rule.reference
        if (scheme["category"] in ("merger", "restructuring", "conversion")
                and scheme["effective"] and str(day) >= scheme["effective"]):
            return "discontinued", "confirmed", scheme["event_id"]
        return "suspended", "confirmed", scheme["event_id"]
    if reason != "no trading observation":
        return "identity review", "unresolved", reason
    if rule:
        if rule.kind == "listing":
            if first and first < rule.start:
                return "listing conflict", "unresolved", rule.reference
            return "pre-listing", "confirmed", rule.reference
        if rule.kind == "withdrawal":
            return "permission withdrawal", "confirmed", rule.reference
        return "restricted schedule", "supported", rule.reference
    if first and day < first and first == history_start:
        return "possible pre-listing", "inferred", f"symbol history and first row start {first}"
    return "unexplained", "unresolved", reason


def availability(row, day, run, windows, factor):
    """Only current observations and prior consecutive EQ sessions enter this decision."""
    eq = row is not None and row["series"] == "EQ"
    pending = False
    if eq and run:
        try:
            factor(run[0], as_of=day)
        except PendingAdjustment:
            pending = True
    result = dict(observed=row is not None, indicator_input=eq,
                  trading_candidate=eq and day >= EVALUATION and row["volume"] > 0,
                  consecutive_eq=len(run), pending_adjustment=pending)
    for window in windows:
        ready = eq and len(run) >= window
        if ready and pending:
            try:
                factor(run[-window], as_of=day)
            except PendingAdjustment:
                ready = False
        result[f"ready_{window}"] = ready
    return result


def anomaly(previous, row, skipped, events):
    reasons = []
    if row["volume"] == 0 or row["turnover"] == 0:
        reasons.append("zero volume or turnover")
    movement = None
    if previous:
        movement = 100 * (Decimal(str(row["close"])) / Decimal(str(previous["close"])) - 1)
        previous_price = Decimal(str(previous["close"]))
        if abs(Decimal(str(row["close"])) - previous_price) * 5 >= previous_price:
            reasons.append("absolute close move >= 20%")
    if reasons:
        return dict(frozen=row["frozen"], date=row["date"], series=row["series"],
                    previous=previous["date"] if previous else "", skipped=skipped,
                    move_percent=round(movement, 6) if movement is not None else "",
                    reason=" / ".join(reasons), events="|".join(events), retained=True)


def explain_gap(gap, ticker, key, day, first, history_start, schemes, rule):
    scheme = None
    for candidate in schemes:
        suspension = candidate.get("suspension")
        if suspension and suspension <= str(day):
            if scheme is None or suspension > scheme["suspension"]:
                scheme = candidate
    reason, confidence, evidence = classify(day, first, history_start, scheme, gap["reason"], rule)
    symbol, isin, _ = security_history.expected(ticker, key, day)
    return dict(gap, category=reason, confidence=confidence, expected_symbol=symbol,
                expected_isin=isin, evidence=evidence)


def security_report(key, ticker, bars, days, windows, book, schemes, gaps, starts, events, out,
                    rules=()):
    first = min(bars, default=None)
    last = max(bars, default=None)
    counts = Counter()
    run = []
    longest = 0
    prior = None
    skipped = 0
    since_prior = []
    initial = {}
    first_ready = {}
    first_evaluation = {}
    final = {}
    applied = set()
    week_starts = restrictions.first_sessions(days) if rules else set()
    history_start = starts.get(key)
    # Provider history cannot override a documented listing or explain a
    # missed permitted session after a restriction has begun.
    for rule in rules:
        if rule.kind == "listing" or (first and rule.start <= first):
            history_start = None

    def factor(day, *, as_of):
        return book.factor(key, day, as_of=as_of)

    for day in days:
        row = bars.get(day)
        series = row["series"] if row else ""
        references = events.get((key, day), [])
        since_prior.extend(references)
        # A known distribution changes economic exposure. Require a fresh
        # price window even though the ordinary ISIN continues.
        disclosed = []
        for scheme in schemes:
            if scheme["category"] != "demerger" or scheme["information_from"] > day:
                continue
            ex = date.fromisoformat(scheme["ex_date"])
            if ex <= day and ex not in applied:
                # Late disclosure changes today's lookback only. Keep valid
                # post-ex closes and never rewrite an earlier decision.
                run = [session for session in run if session >= ex]
                applied.add(ex)
                disclosed.append(ex)
        if series != "EQ":
            run.clear()
        if series == "EQ":
            run.append(day)
        flags = availability(row, day, run, windows, factor)
        known = ""
        explanation = None
        for rule in rules:
            if rule.blocks(day, week_starts):
                known = rule.kind
            if rule.blocks(day, week_starts, retrospective=True):
                explanation = rule
        flags["schedule_permitted"] = not known
        flags["restriction"] = known
        if known:
            flags["trading_candidate"] = False
        longest = max(longest, len(run))
        if day < EVALUATION:
            initial = flags
        for window in windows:
            if flags[f"ready_{window}"]:
                first_ready.setdefault(window, day)
                if flags["trading_candidate"]:
                    first_evaluation.setdefault(window, day)
        final = flags
        out["coverage"].append(dict(security_id=key, date=day, series=series,
                                    symbol=row["symbol"] if row else "",
                                    isin=row["isin"] if row else "",
                                    distribution_reset=bool(disclosed),
                                    distribution_ex_dates=sorted(disclosed), **flags))
        if not row:
            skipped += 1
            gap = gaps.pop((key, day))
            out["missing_observations"].append(
                explain_gap(gap, ticker, key, day, first, history_start, schemes, explanation))
            continue
        if explanation:
            out["restriction_review"].append(dict(
                security_id=key, date=day, symbol=row["symbol"], isin=row["isin"], series=series,
                kind=explanation.kind, reference=explanation.reference))
        counts[series] += 1
        if prior and prior["series"] != series:
            out["series_transitions"].append(dict(frozen=ticker, previous=prior["date"],
                                                   date=day, old=prior["series"], new=series,
                                                   skipped=skipped, symbol=row["symbol"]))
        finding = anomaly(prior, row, skipped, since_prior)
        if finding:
            out["financial_anomalies"].append(finding)
        prior = row
        skipped = 0
        since_prior = []
    out["security_coverage"].append(dict(frozen=ticker, security_id=key, first=first, last=last,
                                         observed=len(bars), missing=len(days) - len(bars),
                                         eq=counts["EQ"], be=counts["BE"], bz=counts["BZ"],
                                         other=len(bars) - counts["EQ"] - counts["BE"] - counts["BZ"],
                                         longest_eq_run=longest, ending_run=len(run)))
    for window in windows:
        field = f"ready_{window}"
        out["warmup"].append(dict(frozen=ticker, security_id=key, lookback=window,
                                  first_ready_close=first_ready.get(window),
                                  first_evaluation_close=first_evaluation.get(window),
                                  ready_before_evaluation=initial.get(field, False),
                                  ready_at_end=final[field]))


def build(windows=WINDOWS):
    if not windows or any(type(n) is not int or n <= 0 for n in windows):
        raise ValueError("Expected positive lookbacks")
    windows = sorted(set(windows))
    market, book, audit, portfolio, days, provenance = inputs()
    members = {r["cutoff_isin"]: r["ticker"] for r in actions.read(actions.DATA / "universe.csv")}
    bars = index_market(market, members, days)
    evidence = (actions.DATA / "trading_restrictions.csv").read_bytes()
    provenance["trading_restrictions_sha256"] = hashlib.sha256(evidence).hexdigest()
    rules = restrictions.load(evidence, members)
    starts = {}
    for record in pq.read_table(actions.source.ROOT / "symbol_history/nse.parquet").to_pylist():
        key = record["isin"]
        if members.get(key) == record["symbol"]:
            starts[key] = min(starts.get(key, date.max), record["valid_from"])
    schemes = defaultdict(list)
    for event in portfolio:
        schemes[event["isin"]].append(event)
    gaps = {(r["security_id"], r["date"]): r for r in audit["missing_sessions"]}
    events = defaultdict(list)
    for event in audit["adjustment_events"]:
        day = date.fromisoformat(event["ex_date"])
        events[event["security_id"], day].append(event["category"] + " " + event["source_id"])
    out = defaultdict(list)
    for key, ticker in sorted(members.items(), key=lambda pair: pair[1]):
        security_report(key, ticker, bars[key], days, windows, book, schemes[key],
                        gaps, starts, events, out, rules[key])
    coverage = out.pop("coverage")
    missing = out["missing_observations"]
    if gaps or len(missing) + len(market) != len(coverage) or len(coverage) != len(days) * len(members):
        raise ValueError("Unbalanced coverage")
    summary = dict(inputs=provenance, first=str(days[0]), last=str(days[-1]), windows=windows,
                   securities=len(members), sessions=len(days), expected=len(coverage),
                   observed=len(market), series=Counter(market["series"].to_pylist()),
                   missing=len(missing), reasons=Counter(r["category"] for r in missing),
                   restriction_conflicts=len(out["restriction_review"]),
                   transitions=len(out["series_transitions"]), anomalies=len(out["financial_anomalies"]))
    return out, summary, pa.Table.from_pylist(coverage)


def publish(windows=WINDOWS):
    tables, summary, coverage = build(windows)
    version = summary["inputs"]["adjustments"]["version"]
    source = adjustments.OUTPUT / version / "adjusted_observations.parquet"

    def write_tables(folder):
        target = folder / "cleaned_observations.parquet"
        shutil.copyfile(source, target)
        expected = summary["inputs"]["adjustments"]["hashes"][source.name]
        if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
            raise ValueError("Adjustment snapshot changed during publication")
        pq.write_table(coverage, folder / "coverage.parquet")

    return actions.publish(OUTPUT, tables, summary, summary_name="cleaning_summary.json",
                           write_extra=write_tables, headers={"restriction_review": REVIEW_FIELDS})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lookbacks", nargs="+", type=int, default=WINDOWS)
    print(publish(parser.parse_args().lookbacks))
