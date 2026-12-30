"""Read verified, unadjusted yearly TejHQ NSE files from local storage."""

import argparse
import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterator
from datetime import date
from io import BytesIO
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .bhavcopy.calendar import CUTOFF, calendar, reconcile
from .observations import InvalidReport, Observation, validated_observations

ROOT = Path(__file__).resolve().parent / "raw" / "tejhq"
REVISION = "376e581bdbc05aa7705e3724d6f83d112f3adce3"
COVERAGE_END = date(2026, 10, 30)  # Last session in REVISION
CALENDAR = Path(__file__).with_name("nse_calendar.csv")
BATCH_SIZE = 8192
# Projection order matches Observation, with symbol in the ticker position.
COLUMNS = {
    "date": pa.date32(),
    "symbol": pa.large_string(),
    "series": pa.large_string(),
    "isin": pa.large_string(),
    "open": pa.float64(),
    "high": pa.float64(),
    "low": pa.float64(),
    "close": pa.float64(),
    "volume": pa.int64(),
    "turnover": pa.float64(),
}


def load_manifest(root):
    path = root / "source_manifest.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"{path}: {error}") from error
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        raise ValueError(f"{path}: expected a files list")

    entries = {}
    for entry in manifest["files"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("filename"), str):
            raise ValueError(f"{path}: missing or invalid filename")
        name = entry["filename"]
        if name in entries:
            raise ValueError(f"{path}: duplicate entry for {name}")
        entries[name] = entry
    return entries


def verify_file(source, entry):
    expected = {
        "provider": "TejHQ",
        "dataset_repository": "tejhq/indian-markets",
        "revision": REVISION,
    }
    for field, value in expected.items():
        if entry.get(field) != value:
            raise ValueError(f"Invalid manifest {field}")

    size = entry.get("size_bytes")
    if type(size) is not int or size <= 0 or source.seek(0, 2) != size:
        raise ValueError("Missing or mismatched file size")
    source.seek(0)
    digest = entry.get("sha256")
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Invalid manifest SHA-256")
    if hashlib.file_digest(source, "sha256").hexdigest() != digest:
        raise ValueError("SHA-256 mismatch")
    source.seek(0)


def selected_rows(source, year, start, end, days=None):
    parquet = pq.ParquetFile(source)
    schema = parquet.schema_arrow
    for name, expected in COLUMNS.items():
        if schema.names.count(name) != 1:
            raise ValueError(f"Missing or duplicate column {name}")
        actual = schema.field(name).type
        if expected == pa.large_string() and actual == pa.string():
            continue
        if actual != expected:
            raise ValueError(f"Unexpected type for {name}: {actual}")

    table = parquet.read(columns=list(COLUMNS))
    dates = table["date"]
    if dates.null_count or not len(dates):
        raise ValueError("Missing trading dates")
    bounds = pc.min_max(dates).as_py()
    if bounds["min"].year != year or bounds["max"].year != year:
        raise ValueError(f"Trading dates outside {year}: {bounds}")

    # Dates restart for different securities. Sort across all row groups
    # before splitting into batches, so a day's identities stay together.
    if days is not None:
        selected = pc.is_in(dates, value_set=pa.array(sorted(days), type=pa.date32()))
        table = table.filter(selected)
    elif start > bounds["min"] or end < bounds["max"]:
        selected = pc.and_(pc.greater_equal(dates, start), pc.less_equal(dates, end))
        table = table.filter(selected)
    return table.sort_by("date")


def verified_table(path, entry, year, start, end, days=None):
    """Keep the source name for audit instrumentation, parse the same image."""
    with BytesIO(path.read_bytes()) as source:
        source.name = str(path)
        verify_file(source, entry)
        return selected_rows(source, year, start, end, days)


def _year_rows(path, entry, year, start, end, days):
    table = verified_table(path, entry, year, start, end, days)

    for batch in table.to_batches(max_chunksize=BATCH_SIZE):
        columns = [column.to_pylist() for column in batch.columns]
        for values in zip(*columns):
            yield Observation(*values, "TejHQ")


def read_observations(start: date, end: date, *, root: Path = ROOT,
                      eq_only: bool = False, days: set[date] | None = None) -> Iterator[Observation]:
    """Check the inclusive range, optionally restricted to specific trading dates."""
    if end < start:
        raise ValueError("End date precedes start date")
    entries = load_manifest(root)
    years = range(start.year, end.year + 1)
    if days is not None:
        if any(day < start or day > end for day in days):
            raise ValueError("Selected date outside the requested range")
        years = sorted({day.year for day in days})
    for year in years:
        path = root / f"nse_{year}.parquet"
        if path.name not in entries:
            raise ValueError(f"{path.name}: missing entry in source_manifest.json")
        try:
            rows = _year_rows(path, entries[path.name], year, start, end, days)
            for row in validated_observations(rows):
                if not eq_only or row.series == "EQ":
                    yield row
        except InvalidReport as error:
            raise InvalidReport(error.status, f"{path.name}: {error}") from error
        except (OSError, ValueError, pa.ArrowException, OverflowError) as error:
            raise ValueError(f"{path.name}: {error}") from error


def report_sessions(plan, dates, eq_counts):
    matched, missing, uncovered, unexpected = reconcile(
        plan, dates, eq_counts.keys(), COVERAGE_END
    )
    print("Matched EQ sessions:", matched, "of", matched + len(missing) + len(uncovered))
    print("Missing EQ:", [day.isoformat() for day in missing])
    print("Unexpected:", [day.isoformat() for day in unexpected])
    print("Beyond provider coverage:", len(uncovered), [day.isoformat() for day in uncovered])
    for day, (kind, _) in plan.items():
        if kind == "special" or day == CUTOFF:
            print(day, "EQ:", eq_counts[day])


def main(argv=None, *, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--calendar", type=Path, default=CALENDAR)
    args = parser.parse_args(argv)
    start, end = args.start, args.end
    print("Requested:", start, "through", end)
    counts = Counter(EQ=0, BE=0, BZ=0)
    dates = set()
    eq_counts = Counter()
    try:
        plan = calendar(start, end, args.calendar)
    except (OSError, ValueError) as error:
        print("Calendar failed:", error)
        return 1

    try:
        for row in read_observations(start, end, root=root):
            counts[row.series] += 1
            dates.add(row.date)
            if row.series == "EQ":
                eq_counts[row.date] += 1
    except InvalidReport as error:
        print("Validation failed:", error.status, error)
        return 1
    except ValueError as error:
        print("Import failed:", error)
        return 1

    for year in range(start.year, end.year + 1):
        print(f"nse_{year}.parquet: manifest, size, SHA-256 and schema verified")
    print("Validation failures: 0")
    print("Records:", counts.total(), dict(counts))
    print("Distinct observed dates:", len(dates))
    if dates:
        print("Observed:", min(dates), "through", max(dates))
        if max(dates) < end:
            print("No observations after", max(dates), "through", end)
    else:
        print("No observations in requested range")
    report_sessions(plan, dates, eq_counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
