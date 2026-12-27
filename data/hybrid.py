"""Read unadjusted TejHQ history and accepted NSE sessions without publishing."""
import argparse
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

from . import compare, tejhq
from .bhavcopy import reader
from .bhavcopy.calendar import calendar


def extension_archives(root, days):
    """Check every cache decision before streaming any part of the requested range."""
    archives = {}
    missing = []
    for day in days:
        accepted = compare.accepted_archive(root, day)
        if accepted is None:
            missing.append(str(day))
        else:
            archives[day] = accepted
    if missing:
        raise FileNotFoundError("Missing accepted NSE sessions: " + ", ".join(missing))
    return archives


def nse_session(day, path, checksum):
    report, rows = reader.read_observations(path, day)
    if report.checksum != checksum:
        raise ValueError(f"Accepted NSE checksum mismatch for {day}")
    seen = set()
    for row in rows:
        key = row.ticker, row.series, row.isin
        if key in seen:
            raise ValueError(f"Duplicate NSE observation on {day}: {key}")
        seen.add(key)
    return rows


def read_observations(start, end, *, root=compare.RAW, eq_only=False):
    """Yield original Observation rows in session order. Consume fully to verify coverage."""
    plan = calendar(start, end, tejhq.CALENDAR)
    sessions = [day for day, (kind, _) in plan.items() if kind != "closed"]
    cutoff = tejhq.COVERAGE_END
    extension = [day for day in sessions if day > cutoff]
    archives = extension_archives(root, extension)
    expected = {day for day in sessions if day <= cutoff}
    if expected:
        observed = set()
        for row in tejhq.read_observations(start, min(end, cutoff), root=root / "tejhq"):
            if row.date not in expected:
                raise ValueError(f"Unexpected TejHQ session {row.date}")
            if row.series == "EQ":
                observed.add(row.date)
            if not eq_only or row.series == "EQ":
                yield row
        if expected != observed:
            raise ValueError(f"Missing TejHQ EQ sessions: {sorted(expected - observed)}")

    for row in archive_rows(archives):
        if not eq_only or row.series == "EQ":
            yield row


def archive_rows(archives):
    for day, (path, checksum) in archives.items():
        yield from nse_session(day, path, checksum)


def verified_hashes(root, archives):
    """Report the versions actually read, rejecting a concurrent cache revision."""
    if extension_archives(root, archives) != archives:
        raise ValueError("Accepted NSE archives changed during the audit")
    return {str(day): digest for day, (_, digest) in archives.items()}


def extension_days(end):
    start = tejhq.COVERAGE_END + timedelta(days=1)
    if end < start:
        return []
    plan = calendar(start, end, tejhq.CALENDAR)
    return [day for day, (kind, _) in plan.items() if kind != "closed"]


def extension_rows(symbols, isins, end, *, archives=None):
    """Project selected archive rows onto the existing research schema."""
    days = extension_days(end)
    if not days:
        return
    if archives is None:
        archives = extension_archives(compare.RAW, days)
    elif list(archives) != days:
        raise ValueError("Archive dates disagree with the extension calendar")
    for row in archive_rows(archives):
        if row.ticker not in symbols and row.isin not in isins:
            continue
        record = dict(zip(tejhq.COLUMNS, row[:-1], strict=True))
        # Parquet uses doubles. Reject loss of decimal precision on conversion.
        for field, value in record.items():
            if isinstance(value, Decimal):
                converted = float(value)
                if Decimal(str(converted)) != value:
                    raise ValueError(f"Lossy {field} for {row.ticker} on {row.date}")
                record[field] = converted
        yield record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    counts = Counter()
    sessions = set()
    for row in read_observations(args.start, args.end):
        counts[row.source, row.series] += 1
        sessions.add(row.date)
    print("Sessions:", len(sessions), "observations:", counts.total())
    for (source, series), count in sorted(counts.items()):
        print(source, series, count)


if __name__ == "__main__":
    main()
