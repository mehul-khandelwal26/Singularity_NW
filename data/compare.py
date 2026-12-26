"""Compare local unadjusted NSE and TejHQ EQ observations on specified dates."""

import argparse
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date
from decimal import Decimal, localcontext
from pathlib import Path

from . import tejhq
from .bhavcopy.manifest import cache_root
from .bhavcopy.reader import read_observations
from .bhavcopy.sources import archive_url
from .observations import InvalidReport

RAW = Path(__file__).resolve().parent / "raw"
FIELDS = ("open", "high", "low", "close", "volume", "turnover")


def accepted_archive(root, day):
    """Inspect cache decisions without running reconciliation or writing events."""
    manifest = root / "manifest.sqlite3"
    if not manifest.exists():
        return None
    key = (day.isoformat(),)
    with closing(sqlite3.connect(manifest.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if db.execute("SELECT 1 FROM pending WHERE day=?", key).fetchone():
            raise ValueError("REVISION_PENDING: resolve the cache investigation first")
        # Planning and ordinary cache hits cannot settle a previous review.
        decision = db.execute("""
            SELECT status FROM events WHERE day=? AND status IN (
                'VERIFIED', 'REVISION_ACCEPTED', 'SCHEMA_REVIEW', 'IDENTITY_REVIEW',
                'SERIES_REVIEW', 'NOTICE_CONFLICT', 'CACHE_CORRUPT', 'PENDING_PUBLICATION',
                'REVISION_PENDING'
            ) ORDER BY id DESC LIMIT 1
        """, key).fetchone()
        if decision and decision[0] not in ("VERIFIED", "REVISION_ACCEPTED"):
            raise ValueError(f"{decision[0]}: unresolved cache investigation")
        accepted = db.execute("""
            SELECT accepted.checksum, versions.path FROM accepted
            LEFT JOIN versions USING(day, checksum) WHERE accepted.day=?
        """, key).fetchone()
    if accepted is None:
        if decision:
            raise ValueError("Missing accepted cache entry")
        return None
    checksum, relative = accepted
    if not relative or not checksum:
        raise ValueError("Incomplete accepted cache entry")
    return cache_root(root) / relative, checksum


def read_nse(root, day, archive=None):
    accepted = accepted_archive(root, day)
    if accepted:
        path, expected = accepted
        origin = "accepted cache"
        if archive is not None and cache_root(archive) != path.resolve():
            raise ValueError("Explicit archive conflicts with accepted cache path")
    else:
        expected = None
        if archive is None:
            path = root / "inbox" / archive_url(day).split("/")[-1]
            origin = "direct inbox"
        else:
            path = archive
            origin = "direct archive"

    report, rows = read_observations(path, day, eq_only=True)
    if expected and report.checksum != expected:
        raise ValueError(f"Accepted checksum mismatch for {path}")
    print(f"{day} NSE {origin}: {path.name} ({report.schema}), {report.rows} total rows")
    print("NSE SHA-256:", report.checksum)
    return rows


def index_eq(rows, day, source):
    """Reject duplicate identities before inserting a daily EQ key."""
    lookup = {}
    symbols = set()
    identifiers = set()
    for row in rows:
        if row.source != source or row.date != day or row.series != "EQ":
            raise ValueError(f"Expected {source} EQ on {day}, got {row.source} {row.series} on {row.date}")
        if row.ticker in symbols or row.isin in identifiers:
            raise ValueError(f"Duplicate {source} identity on {day}: {row.ticker} {row.isin}")
        symbols.add(row.ticker)
        identifiers.add(row.isin)
        lookup[(row.ticker, row.isin)] = row
    return lookup


def unmatched(left, right, counts, details):
    # A conflict is a pair sharing one identifier. Neither side of the
    # pair should also be reported as an ordinary missing security.
    by_symbol = {symbol: isin for symbol, isin in right}
    by_isin = {isin: symbol for symbol, isin in right}
    conflicts = set()
    for symbol, isin in sorted(left):
        partners = []
        if symbol in by_symbol:
            partners.append((symbol, by_symbol[symbol]))
        if isin in by_isin:
            partners.append((by_isin[isin], isin))
        if not partners:
            counts["NSE-only"] += 1
            details.append(f"NSE-only: {symbol} {isin}")
        for partner in partners:
            conflicts.add(partner)
            counts["identity conflicts"] += 1
            details.append(f"Identity conflict: NSE {symbol} {isin}, TejHQ {partner[0]} {partner[1]}")
    for symbol, isin in sorted(right - conflicts):
        counts["TejHQ-only"] += 1
        details.append(f"TejHQ-only: {symbol} {isin}")


def difference(left, right):
    if isinstance(left, int) and isinstance(right, int):
        return left - right
    # Align decimal places without rounding long turnover amounts on subtraction.
    with localcontext() as context:
        places = min(left.as_tuple().exponent, right.as_tuple().exponent)
        context.prec = max(left.adjusted(), right.adjusted()) - places + 2
        return left - right


def compare_day(day, nse_rows, tejhq_rows):
    """Compare already validated daily EQ rows. Conflicts are counted per pair."""
    nse = index_eq(nse_rows, day, "NSE")
    provider = index_eq(tejhq_rows, day, "TejHQ")
    matched = nse.keys() & provider.keys()
    counts = Counter({"NSE EQ": len(nse), "TejHQ EQ": len(provider), "matched": len(matched)})
    details = []
    unmatched(nse.keys() - matched, provider.keys() - matched, counts, details)
    for key in sorted(matched):
        original = nse[key]
        other = provider[key]
        for field in FIELDS:
            left = getattr(original, field)
            right = getattr(other, field)
            # Both readers return integer quantities. For INR use the shortest
            # round-trip decimal spelling of each Parquet double.
            if field != "volume":
                if not isinstance(left, Decimal):
                    left = Decimal(str(left))
                right = Decimal(str(right))
            counts["comparisons"] += 1
            if left != right:
                counts[field] += 1
                counts["numerical mismatches"] += 1
                delta = difference(left, right)
                details.append(f"{original.ticker} {original.isin} {field}: "
                               f"NSE {left}, TejHQ {right}, NSE minus TejHQ {delta}")
    return counts, details


def summary(counts):
    labels = ("NSE EQ", "TejHQ EQ", "matched", "NSE-only", "TejHQ-only", "identity conflicts")
    print(", ".join(f"{label}={counts[label]}" for label in labels))
    print("Field mismatches:", ", ".join(f"{field}={counts[field]}" for field in FIELDS))
    print("Numerical comparisons:", counts["comparisons"], "mismatches:", counts["numerical mismatches"])


def provider_days(root, requested):
    """Stream one day at a time, including dates with no EQ rows."""
    rows = tejhq.read_observations(min(requested), max(requested), root=root / "tejhq",
                                   days=requested, eq_only=True)
    row = next(rows, None)
    for day in sorted(requested):
        daily = []
        while row is not None and row.date == day:
            daily.append(row)
            row = next(rows, None)
        yield day, daily


def check_day(root, day, archive, provider, totals):
    try:
        rows = read_nse(root, day, archive)
        counts, details = compare_day(day, rows, provider)
    except InvalidReport as error:
        print(day, "NSE validation failed:", error.status, error)
        return 2
    except (OSError, ValueError, sqlite3.Error) as error:
        print(day, "Input failed:", error)
        return 2

    totals.update(counts)
    summary(counts)
    for detail in details:
        print(day, detail)
    if not provider:
        print(day, "No TejHQ EQ observations")
        return 2
    if details or not counts["matched"]:
        return 1
    return 0


def main(argv=None, *, root=RAW):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, action="append", required=True)
    parser.add_argument("--archive", type=Path, help="Direct ZIP for one date without an accepted version")
    args = parser.parse_args(argv)
    days = sorted(set(args.date))
    if args.archive and len(days) != 1:
        parser.error("--archive requires one date")
    print("Requested:", ", ".join(map(str, days)))
    print("TejHQ tejhq/indian-markets", tejhq.REVISION)
    totals = Counter()
    status = 0
    for year in sorted({day.year for day in days}):
        requested = {day for day in days if day.year == year}
        try:
            for day, provider in provider_days(root, requested):
                result = check_day(root, day, args.archive, provider, totals)
                status = max(status, result)
        except (OSError, ValueError) as error:
            print(year, "TejHQ input failed:", error)
            status = 2
    print("Combined comparison counts:")
    summary(totals)
    if not totals["matched"]:
        print("No observations compared")
        status = max(status, 1)
    if status:
        print("Comparison FAILED")
    else:
        print("Comparison PASSED")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
