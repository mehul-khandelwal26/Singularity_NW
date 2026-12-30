"""Verify the linked publications and export original EQ bars."""
import csv
import hashlib
import json
from io import BytesIO
import os
import tempfile
from datetime import date
from pathlib import Path

import pyarrow.parquet as pq
from filelock import FileLock

from . import actions, adjustments, cleaning, portfolio_events, snapshot, tejhq, universe
from .bhavcopy.calendar import FIRST, calendar
from .share_basis import PRICES, validate_bar

FIELDS = ("date", "ticker", *PRICES, "volume")
OUTPUT = actions.DATA / "prices.csv"
EXPORTS = actions.DATA / "exports"


def digest(path):
    return hashlib.sha256(snapshot.content(path)).hexdigest()


def read_json(path):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError(f"Duplicate key in {path}")
        return result

    return json.loads(snapshot.content(path), object_pairs_hook=unique)


def checked(root, expected=None, required=()):
    pointer = read_json(root / "current.json")
    if expected is not None and pointer != expected:
        raise ValueError(f"Stale dependency at {root}")
    hashes = pointer["hashes"]
    payload = json.dumps(hashes, sort_keys=True, indent=2).encode()
    version = hashlib.sha256(payload).hexdigest()[:16]
    if version != pointer["version"] or not hashes or not set(required) <= hashes.keys():
        raise ValueError(f"Invalid snapshot at {root}")
    folder = root / version
    for name, wanted in hashes.items():
        if Path(name).name != name or digest(folder / name) != wanted:
            raise ValueError(f"Damaged snapshot file: {name}")
    return folder, pointer


def sources():
    folder, pointer = checked(cleaning.OUTPUT, required=(
        "cleaning_summary.json", "cleaned_observations.parquet", "coverage.parquet",
        "missing_observations.csv", "restriction_review.csv"))
    summary = read_json(folder / "cleaning_summary.json")
    inputs = summary["inputs"]
    audit, _ = checked(actions.OUTPUT, inputs["actions"], (
        "corporate_actions_summary.json", "corporate_actions_normalized.csv", "scheme_relationships.csv"))
    adjusted, _ = checked(adjustments.OUTPUT, inputs["adjustments"], (
        "adjustment_summary.json", "adjusted_observations.parquet"))
    portfolio, _ = checked(portfolio_events.OUTPUT, inputs["portfolio"], ("portfolio_event_summary.json",))
    original = read_json(audit / "corporate_actions_summary.json")
    basis = read_json(adjusted / "adjustment_summary.json")
    terms = read_json(portfolio / "portfolio_event_summary.json")
    if (original["last"] != summary["last"] or actions.source.END != tejhq.COVERAGE_END
            or actions.source.REVISION != tejhq.REVISION
            or basis["stage6b"] != inputs["actions"] or terms["stage6b"] != inputs["actions"]
            or terms["adjustments"] != inputs["adjustments"]
            or basis["basis"] != summary["last"] or terms["through"] != summary["last"]
            or summary["last"] != str(adjustments.END) or original["revision"] != tejhq.REVISION
            or pointer["hashes"]["cleaned_observations.parquet"]
            != inputs["adjustments"]["hashes"]["adjusted_observations.parquet"]):
        raise ValueError("Incompatible published histories")
    files = {
        universe.OUTPUT: original["universe_sha256"],
        tejhq.CALENDAR: original["calendar_sha256"],
        actions.DATA / "trading_restrictions.csv": inputs["trading_restrictions_sha256"],
        portfolio_events.EVIDENCE: terms["evidence_sha256"],
        actions.DATA / "portfolio_terms.py": terms["terms_sha256"],
    }
    for path, expected in files.items():
        if digest(path) != expected:
            raise ValueError(f"Stale publication for {path}")
    return folder, pointer, summary, audit


def sessions(end):
    plan = calendar(FIRST, end, tejhq.CALENDAR)
    return [day for day, (kind, _) in plan.items() if kind != "closed"]


def reconcile(members, days, coverage, bars, gaps):
    """Account for each session exactly once before projecting to seven columns."""
    expected = {(key, day) for key in members for day in days}
    grid = {}
    for row in coverage:
        key = row["security_id"], row["date"]
        if key not in expected or key in grid:
            raise ValueError(f"Duplicate or unexpected coverage {key}")
        grid[key] = row
    if grid.keys() != expected:
        raise ValueError("Incomplete coverage")
    for bar in bars:
        key = bar["security_id"], bar["date"]
        if key not in expected or members[key[0]] != bar["frozen"]:
            raise ValueError(f"Duplicate or unknown observation {key}")
        cell = grid[key]
        if not cell["observed"] or any(cell[k] != bar[k] for k in ("symbol", "isin", "series")):
            raise ValueError(f"Inconsistent observation {key}")
        validate_bar({k: bar[k] for k in tejhq.COLUMNS})
        expected.remove(key)
    for gap in gaps:
        key = gap["security_id"], date.fromisoformat(gap["date"])
        if key not in expected or grid[key]["observed"] or members[key[0]] != gap["frozen"]:
            raise ValueError(f"Invalid gap {key}")
        expected.remove(key)
    if expected:
        raise ValueError("Unaccounted security sessions")
    return grid


def read_tables(folder, summary):
    cohort = actions.read(universe.OUTPUT)
    members = {r["cutoff_isin"]: r["ticker"] for r in cohort}
    if (len(members) != len(cohort) or len(set(members.values())) != len(cohort)
            or len(members) != summary["securities"]):
        raise ValueError("Invalid universe")
    days = sessions(date.fromisoformat(summary["last"]))
    bars = pq.read_table(BytesIO(snapshot.content(folder / "cleaned_observations.parquet"))).to_pylist()
    coverage = pq.read_table(BytesIO(snapshot.content(folder / "coverage.parquet"))).to_pylist()
    gaps = actions.read(folder / "missing_observations.csv")
    if (len(bars) != summary["observed"] or len(days) != summary["sessions"]
            or len(gaps) != summary["missing"] or len(coverage) != summary["expected"]):
        raise ValueError("Inconsistent coverage totals")
    grid = reconcile(members, days, coverage, bars, gaps)
    return members, days, bars, grid


def write_prices(path, bars, grid):
    rows = []
    for bar in bars:
        if bar["series"] != "EQ":
            continue
        cell = grid[bar["security_id"], bar["date"]]
        if not cell["indicator_input"] or not cell["schedule_permitted"] or not bar["eligible"]:
            raise ValueError("Conflicting EQ eligibility. Review before publication.")
        rows.append((bar["date"], bar["frozen"], *(bar[k] for k in FIELDS[2:])))
    rows.sort()
    if not rows:
        raise ValueError("No eligible EQ prices")
    with path.open("w", encoding="utf8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(rows)
    with path.open(encoding="utf8", newline="") as stream:
        reader = csv.reader(stream)
        if next(reader) != list(FIELDS):
            raise ValueError("Invalid price header")
        previous = None
        for expected, values in zip(rows, reader, strict=True):
            actual = (date.fromisoformat(values[0]), values[1], *map(float, values[2:6]), int(values[6]))
            if len(values) != len(FIELDS) or actual != expected or actual[:2] == previous:
                raise ValueError(f"Duplicate or changed price {expected[:2]}")
            previous = actual[:2]
    return len(rows)


def publish(output, exports, pointer, bars, grid, universe_hash):
    exports.mkdir(exist_ok=True)
    with FileLock(str(exports / "writer.lock"), timeout=10), tempfile.TemporaryDirectory(dir=exports) as tmp:
        folder = Path(tmp) / "snapshot"
        folder.mkdir()
        prices = folder / "prices.csv"
        count = write_prices(prices, bars, grid)
        checksum = digest(prices)
        metadata = dict(cleaning=pointer, universe_sha256=universe_hash,
                        prices_sha256=checksum, rows=count, basis="raw EQ")
        manifest = folder / "manifest.json"
        manifest.write_text(json.dumps(metadata, sort_keys=True, indent=2), encoding="utf8")
        destination = exports / pointer["version"]
        previous = output.read_bytes() if output.exists() else None
        extending = previous is not None and previous != prices.read_bytes()
        if extending:
            # Only extend a complete, archived raw export of the same cohort.
            archived = False
            for path in exports.glob("*/manifest.json"):
                prior = read_json(path)
                if (prior.get("universe_sha256") == universe_hash and prior.get("basis") == "raw EQ"
                        and prior.get("prices_sha256") == hashlib.sha256(previous).hexdigest()
                        and (path.parent / "prices.csv").read_bytes() == previous):
                    archived = True
                    break
            if not archived or not previous or not prices.read_bytes().startswith(previous):
                raise ValueError(f"Existing {output} differs. Archive it after review.")
        if destination.exists():
            if (read_json(destination / manifest.name) != metadata
                    or digest(destination / prices.name) != checksum):
                raise ValueError("Conflicting existing export snapshot")
        else:
            actions.publish_path(folder, destination)
        # Create the convenience copy only after the complete snapshot exists.
        # Windows rename already refuses to overwrite a racing writer.
        if extending or not output.exists():
            temporary = Path(tmp) / "prices.csv"
            temporary.write_bytes((destination / prices.name).read_bytes())
            if digest(temporary) != checksum:
                raise ValueError("Damaged price copy")
            if extending:
                if output.read_bytes() != previous:
                    raise ValueError("Price copy changed during publication")
                temporary.replace(output)
            elif os.name == "nt":
                actions.publish_path(temporary, output)
            else:
                output.hardlink_to(temporary)
        return destination


def export(expected):
    folder, pointer, summary, _ = sources()
    if folder != expected or summary["restriction_conflicts"]:
        raise ValueError("Stale cleaning publication or conflicting trades")
    _, _, bars, grid = read_tables(folder, summary)
    return publish(OUTPUT, EXPORTS, pointer, bars, grid, digest(universe.OUTPUT))
