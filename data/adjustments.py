"""Publish a research snapshot, or load verified raw bars for as-of queries."""
import argparse
import hashlib
import json
import tempfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from . import actions, security_history, tejhq
from .action_verification import SHARE_CHANGES
from .adjustment_checks import verify
from .bhavcopy.calendar import FIRST, calendar
from .share_basis import ShareBasis, PRICES, visible_from

OUTPUT = actions.DATA / "processed" / "adjustments"
END = actions.source.END
EVENT_FIELDS = ("security_id", "frozen", "ex_date", "category", "ratio", "old_face",
                "new_face", "factor", "source_id", "component", "identity", "series",
                "eligible", "status", "review", "treatment", "cash", "entitlement",
                "confirmation_session")


def checked_snapshot(root):
    # Recompute the audit in isolation. A self-consistent old pointer alone
    # cannot prove compatibility with the current inputs and decision rules.
    pointer = json.loads((root / "current.json").read_text())
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        expected = actions.render(Path(tmp), *actions.build_reports())
        if pointer != expected:
            raise ValueError("Stale Stage 6B snapshot. Run python -m data.actions")
    folder = root / pointer["version"]
    for name, digest in pointer["hashes"].items():
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Damaged Stage 6B input {name}")
    return folder, pointer


def trading_rows(intervals, days):
    symbols = {r["expected_symbol"] for r in intervals}
    isins = {r["expected_isin"] for r in intervals}
    raw = {}
    for row in security_history.observations(symbols, isins, days[-1]):
        key = row["symbol"], row["isin"], row["date"], row["series"]
        if key in raw:
            raise ValueError(f"Duplicate trading row {key}")
        raw[key] = row
    bars = []
    gaps = []
    seen = set()
    for interval in intervals:
        start = date.fromisoformat(interval["first"])
        end = date.fromisoformat(interval["last"])
        for day in days:
            if not start <= day <= end:
                continue
            identity = dict(security_id=interval["security_id"], frozen=interval["frozen"])
            key = identity["security_id"], day
            if key in seen:
                raise ValueError(f"Overlapping identity intervals {key}")
            seen.add(key)
            if interval["status"] != "confirmed":
                gaps.append(dict(identity, date=day, status=interval["status"],
                                 reason=interval["reason"]))
                continue
            key = interval["ticker"], interval["isin"], day, interval["series"]
            bars.append(dict(raw.pop(key), **identity))
    if len(seen) != len(days) * 60:
        raise ValueError("Incomplete identity map")
    return bars, gaps


# Evidence for the boundary itself, separate from later allotment terms.
SCHEME_NOTICES = {
    ("MINDTREE", "LTI", "2022-11-14", "scheme effective"): "mind",
    ("INOXLEISUR", "PVR", "2023-02-06", "scheme effective"): "inox_effect",
    ("TATACOFFEE", "TATACONSUM", "2024-01-01", "scheme effective"): "coffee_effect",
    ("TV18BRDCST", "NETWORK18", "2024-10-16", "scheme record"): "tv",
}


def economic_flags(events, schemes, anchors):
    """Keep the economic date for research and gate simulation by availability."""
    publications = {}
    if schemes:
        for item in actions.read(actions.DATA / "portfolio_evidence.csv"):
            if item["key"] in publications:
                raise ValueError("Duplicate scheme evidence")
            publications[item["key"]] = item["document_date"]
    flags = defaultdict(list)
    for row in events:
        if (row["category"] in SHARE_CHANGES and row["eligible"] == "False"
                and row["status"] != "duplicate"):
            day = date.fromisoformat(row["ex_date"])
            available = visible_from(day, row.get("announcement"))
            flags[row["security_id"]].append((day, row["category"], available))
    for row in schemes:
        when = row["effective"] or row["record_date"]
        label = "scheme effective" if row["effective"] else "scheme record"
        key = row["predecessor"], row["successor"], when, label
        published = publications.get(SCHEME_NOTICES.get(key))
        if not published:
            raise ValueError(f"Missing scheme disclosure evidence for {key}")
        day = date.fromisoformat(when)
        available = visible_from(day, published)
        for side in ("predecessor", "successor"):
            ticker = row[side]
            if ticker in anchors:
                flags[anchors[ticker]].append((day, label, available))
    for values in flags.values():
        values.sort()
    return flags


def prepare(cutoff):
    if not FIRST <= cutoff <= END:
        raise ValueError(f"Cutoff outside {FIRST} to {END}")
    days = []
    for day, (kind, _) in calendar(FIRST, END, tejhq.CALENDAR).items():
        if day <= cutoff and kind != "closed":
            days.append(day)
    days.sort()
    if not days:
        raise ValueError("No available trading sessions")
    folder, pointer = checked_snapshot(actions.OUTPUT)
    intervals = actions.read(folder / "historical_identity_map.csv")
    anchors = {r["frozen"]: r["security_id"] for r in intervals}
    bars, gaps = trading_rows(intervals, days)
    covered = []
    for row in actions.read(folder / "corporate_actions_normalized.csv"):
        if date.fromisoformat(row["ex_date"]) <= cutoff:
            covered.append(row)
    events = [{name: row[name] for name in EVENT_FIELDS} for row in covered]
    relations = actions.read(folder / "scheme_relationships.csv")
    schemes = []
    for row in relations:
        if (row["effective"] or row["record_date"]) <= str(cutoff):
            schemes.append(row)
    flags = economic_flags(events, schemes, anchors)
    book = ShareBasis(bars, covered, cutoff, flags, anchors.values())
    tables = dict(adjustment_events=events, adjustment_review=[r for r in events if r["review"]],
                  adjustment_factors=[r for r in events if r["eligible"] == "True"],
                  scheme_relationships=schemes, missing_sessions=gaps)
    summary = dict(basis=str(cutoff), sessions=len(days), stage6b=pointer,
                   confirmed=len(bars), series=Counter(r["series"] for r in bars),
                   missing=len(gaps), events=len(events), share_events=len(tables["adjustment_factors"]),
                   economic_review_ids=sorted(flags), complete_economic_returns=False)
    headers = {name: EVENT_FIELDS for name in ("adjustment_events", "adjustment_review",
                                              "adjustment_factors")}
    headers["scheme_relationships"] = relations[0].keys()
    headers["missing_sessions"] = ("security_id", "frozen", "date", "status", "reason")
    return book, tables, summary, headers, days


def load_history(cutoff=END):
    return prepare(cutoff)[0]


def research_table(book):
    """Use the same complete market contract for publication and verification."""
    schema = dict(tejhq.COLUMNS, frozen=pa.string(), security_id=pa.string(),
                  eligible=pa.bool_(), basis=pa.date32(), factor=pa.string(),
                  references=pa.string(), adjusted_volume=pa.string(),
                  economic_boundaries=pa.string())
    for field in PRICES:
        schema["adjusted_" + field] = pa.decimal128(38, 18)
    return pa.Table.from_pylist(list(book.research_rows()), schema=pa.schema(schema))


def publish(cutoff):
    book, tables, summary, headers, days = prepare(cutoff)

    def write_checked(folder):
        path = folder / "adjusted_observations.parquet"
        pq.write_table(research_table(book), path)
        source = actions.OUTPUT / summary["stage6b"]["version"]
        counts = verify(folder, source, days, book)
        summary.update(counts)

    return actions.publish(OUTPUT, tables, summary, headers=headers,
                           summary_name="adjustment_summary.json", write_extra=write_checked)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cutoff", type=date.fromisoformat, default=END)
    args = parser.parse_args()
    print(publish(args.cutoff))


if __name__ == "__main__":
    main()
