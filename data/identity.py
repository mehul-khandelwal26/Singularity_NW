"""Resolve historical tickers for the November 2021 snapshot only."""

import argparse
from collections import Counter
from datetime import date
from pathlib import Path
from typing import NamedTuple

from . import tejhq
from .bhavcopy.calendar import START, CUTOFF, calendar
from .constituents import audit, read_snapshot, write_csv

OUTPUT = Path(__file__).parent / "processed" / "identity_20211130.csv"


class Change(NamedTuple):
    old_ticker: str
    old_isin: str
    new_isin: str
    effective: date
    first_new_identity: date
    source: str
    kind: str
    approved: bool = False
    identity_source: str = ""


# MSE/LIST/10876/2021 explicitly pairs these identifiers.
CESC_EVIDENCE = "https://www.msei.in/SX-Content/Circulars/2021/September/Circular-10876.pdf"
CESC_SPLIT = Change("CESC", "INE486A01013", "INE486A01021",
                   date(2021, 9, 17), date(2021, 9, 20),
                   "https://www.nseindia.in/companies-listing/corporate-filings-actions?symbol=CESC&tabIndex=equity",
                   kind="split", approved=True, identity_source=CESC_EVIDENCE)

ORIGINAL_CHANGES = {
    "ANGELONE": Change("ANGELBRKG", "INE732I01013", "INE732I01013",
                       date(2021, 11, 11), date(2021, 11, 11),
                       "https://www.steelcitynettrade.com/Circulars/Change%20in%20name%20and%20symbol%20of%20Angel%20Broking%20Limited.pdf",
                       kind="rename", approved=True),
    "AFFLE": Change("AFFLE", "INE00WC01019", "INE00WC01027",
                    date(2021, 10, 7), date(2021, 10, 8),
                    "https://www.steelcitynettrade.com/Circulars/Face%20Value%20Split%20%E2%80%93%20Affle%20%28India%29%20Limited%20%28AFFLE%29.pdf",
                    kind="split"),
    "CESC": CESC_SPLIT,
    "IRCTC": Change("IRCTC", "INE335Y01012", "INE335Y01020",
                    date(2021, 10, 28), date(2021, 10, 29),
                    "https://archives.nseindia.com/content/circulars/FAOP49906.pdf",
                    kind="split"),
    "KPRMILL": Change("KPRMILL", "INE930H01023", "INE930H01031",
                      date(2021, 9, 24), date(2021, 9, 27),
                      "https://www.moneycontrol.com/company-facts/kprmill/splits/M15/",
                      kind="split"),
}


# Team decision for these exact transitions only. Keep the earlier
# configuration so the sensitivity report can replay the original review.
COMBINED = {}
for symbol in ("AFFLE", "IRCTC", "KPRMILL"):
    COMBINED[symbol] = ORIGINAL_CHANGES[symbol]._replace(
        approved=True, identity_source="data/README.md#split-evidence"
    )
CHANGES = {**ORIGINAL_CHANGES, **COMBINED}


def check_event(ticker, change, sessions):
    """Validate the configured event separately from the observed rows."""
    if change.first_new_identity not in sessions or change.effective not in sessions:
        raise ValueError(f"Missing event session: {ticker}")
    if not change.source.strip():
        raise ValueError(f"Missing event evidence: {ticker}")
    if change.kind == "rename":
        if change.old_ticker == ticker or change.old_isin != change.new_isin:
            raise ValueError(f"Invalid rename identity: {ticker}")
        if change.effective != change.first_new_identity:
            raise ValueError(f"Rename effective date disagrees with identity date: {ticker}")
    elif change.kind == "split":
        if change.old_ticker != ticker or change.old_isin == change.new_isin:
            raise ValueError(f"Invalid split configuration: {ticker}")
        # These four pinned reports show the new ISIN one session later.
        # This is a check on this snapshot, not a general rule for splits.
        ordered = sorted(sessions)
        effective_position = ordered.index(change.effective)
        observed_position = ordered.index(change.first_new_identity)
        if observed_position != effective_position + 1:
            raise ValueError(f"Unexpected split date relationship: {ticker}")
        if change.approved and ticker in COMBINED:
            if change.approved is not True or change != COMBINED[ticker]:
                raise ValueError(f"Invalid split configuration: {ticker}")
            return
        if change.approved and (change.approved is not True or change != CESC_SPLIT):
            raise ValueError(f"Invalid split configuration: {ticker}")
        if change.approved and (not change.identity_source or change.identity_source != CESC_EVIDENCE):
            raise ValueError(f"Missing or inconsistent ISIN evidence: {ticker}")
    else:
        raise ValueError(f"Unknown event type: {ticker}")

    if change.first_new_identity == min(sessions):
        raise ValueError(f"Missing pre-change history: {ticker}")


def check_change(ticker, change, rows, sessions):
    """Check both sides of a transition without changing any observation."""
    check_event(ticker, change, sessions)
    seen = set()
    for row in rows:
        if row.date in seen:
            raise ValueError(f"Overlapping identities: {ticker} {row.date}")
        seen.add(row.date)
        if row.date < change.first_new_identity:
            expected = change.old_ticker, change.old_isin
        else:
            expected = ticker, change.new_isin
        if (row.ticker, row.isin) != expected or row.series not in {"EQ", "BE", "BZ"}:
            raise ValueError(f"Unexpected identity or series: {ticker} {row.date}")
    if seen != sessions:
        raise ValueError(f"Incomplete transition history: {ticker}")


def group_candidates(members, observations, groups):
    """Pass every row to the audit but retain only possible member histories."""
    predecessors = {}
    for ticker, change in CHANGES.items():
        if ticker not in members or change.kind != "rename":
            continue
        if change.old_ticker in members or change.old_ticker in predecessors:
            raise ValueError(f"Ambiguous predecessor: {change.old_ticker}")
        predecessors[change.old_ticker] = ticker

    for row in observations:
        candidate = predecessors.get(row.ticker, row.ticker)
        if candidate in groups:
            groups[candidate].append(row)
        yield row


def history_status(check, change, missing):
    if missing:
        return "review"
    if change:
        approved_split = change == CESC_SPLIT or change == COMBINED.get(check["ticker"])
        if change.approved is True and approved_split and check["review"] == "ISIN change":
            return "verified split"
        if (change.kind == "rename" and change.approved is True
                and check["review"] == "shared ISIN"
                and check["other_tickers"] == change.old_ticker):
            return "verified rename"
        return "review"
    if check["review"]:
        return "review"
    return "unchanged"


def resolve(members, observations, sessions, *, replay_original=False):
    """Return original rows keyed by snapshot ticker, excluding unresolved histories."""
    groups = {ticker: [] for ticker in members}
    checks = audit(members, group_candidates(members, observations, groups), sessions)
    histories = {}
    report = []
    for check in checks:
        ticker = check["ticker"]
        history = groups[ticker]
        change = CHANGES.get(ticker)
        if replay_original and ticker in COMBINED:
            change = ORIGINAL_CHANGES[ticker]
        if change:
            check_change(ticker, change, history, sessions)

        # Coverage is independent of whether the identifiers can be linked.
        missing = sorted(sessions.difference(row.date for row in history))
        status = history_status(check, change, missing)
        entry = dict(
            ticker=ticker, status=status, audit_flags=check["review"],
            raw_eq=check["eq"], linked_eq=None, linked_be=None, linked_bz=None,
            cutoff_isin=check["cutoff_isin"], old_ticker="", old_isin="",
            effective="", first_new_identity="", source="", event_type="",
            identity_source="", raw_absent=check["absent"], linked_absent=len(missing),
            history_complete=not missing,
            missing_sessions=" ".join(day.isoformat() for day in missing),
        )
        if change:
            entry.update(old_ticker=change.old_ticker, old_isin=change.old_isin,
                         effective=change.effective, first_new_identity=change.first_new_identity,
                         source=change.source, event_type=change.kind,
                         identity_source=change.identity_source)
        if status != "review":
            histories[ticker] = sorted(history, key=lambda row: row.date)
            counts = Counter(row.series for row in history)
            entry.update(linked_eq=counts["EQ"], linked_be=counts["BE"], linked_bz=counts["BZ"])
        report.append(entry)
    return histories, report


def selection_sessions():
    plan = calendar(START, CUTOFF, tejhq.CALENDAR)
    sessions = {day for day, (kind, _) in plan.items() if kind != "closed"}
    if len(sessions) != 60 or CUTOFF not in sessions:
        raise ValueError("Invalid selection window")
    return sessions


def snapshot_histories(archive):
    sessions = selection_sessions()
    members = read_snapshot(archive)
    if not CHANGES.keys() <= members.keys():
        raise ValueError("Expected historical constituent missing")
    return resolve(members, tejhq.read_observations(START, CUTOFF), sessions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    histories, report = snapshot_histories(args.archive)
    write_csv(OUTPUT, report)
    print("Identity status:", dict(Counter(row["status"] for row in report)))
    print("Resolved histories:", len(histories))
    for row in report:
        if row["status"] == "review":
            print(row["ticker"], "review", row["audit_flags"])
            if row["missing_sessions"]:
                print("Missing sessions:", row["missing_sessions"])
        elif row["status"] != "unchanged":
            print(row["ticker"], row["status"], "linked EQ:", row["linked_eq"])
    print(OUTPUT)


if __name__ == "__main__":
    main()
