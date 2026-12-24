"""Reconcile expected cash-market sessions with locally verified archives."""

import argparse
import sqlite3
from collections import Counter
from datetime import date
from pathlib import Path

import requests
from filelock import Timeout

from .bhavcopy.calendar import CUTOFF, FIRST, START, calendar, last_sessions
from .bhavcopy.downloader import Downloader
from .bhavcopy.manifest import open_cache

RAW = Path(__file__).resolve().parent / "raw"


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat)
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--sessions", type=int)
    parser.add_argument("--calendar", type=Path, help="Reviewed daily CSV")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true", help="List sessions without writing files")
    mode.add_argument("--verify-only", action="store_true", help="Check cache and record results")
    mode.add_argument("--import-dir", type=Path, help="Folder of original final ZIPs")
    mode.add_argument("--authorized-download", action="store_true",
                      help="Requires separate automated access rights from NSE")
    mode.add_argument("--pending-notice", help="Record an official publication delay for --date")
    mode.add_argument("--accept-revision", metavar="SHA256")
    parser.add_argument("--evidence", help="Supporting revision notice")
    parser.add_argument("--refresh", action="store_true", help="Recheck already cached reports")
    args = parser.parse_args(argv)
    check_arguments(parser, args)
    return args


def check_arguments(parser, args):
    if args.date and (args.start or args.end or args.sessions is not None):
        parser.error("Choose a single date or a range")
    if args.refresh and not (args.import_dir or args.authorized_download):
        parser.error("Refresh needs an import folder or authorized retrieval")
    if args.import_dir and not args.import_dir.is_dir():
        parser.error("Import folder does not exist")
    if args.pending_notice is not None and (not args.date or not args.pending_notice.strip()):
        parser.error("Give a single date and publication evidence")
    if args.evidence is not None and args.accept_revision is None:
        parser.error("--evidence requires --accept-revision")
    if args.accept_revision is not None:
        evidence = args.evidence or ""
        if not args.date or not args.accept_revision.strip() or not evidence.strip():
            parser.error("Give a single date and revision evidence")


def requested_range(args):
    if args.date:
        return args.date, args.date

    if args.start:
        start = args.start
    elif args.calendar and args.sessions:
        # A custom lookback can extend beyond the pilot period.
        start = FIRST
    else:
        start = START
    end = args.end or CUTOFF
    return start, end


def run(args, rows, root, session):
    client = Downloader(session, authorized=True) if args.authorized_download else None
    counts = Counter()
    expected_sessions = 0
    for kind, source in rows.values():
        if kind != "closed":
            expected_sessions += 1

    if args.plan:
        for day, (kind, _) in rows.items():
            print(day, kind)
        print(f"{expected_sessions} expected sessions")
        return 0
    if not expected_sessions:
        print(f"No trading sessions from {min(rows)} to {max(rows)}. "
              "Use --plan to inspect closed dates.")
        return 2

    with open_cache(root) as cache:
        for day, (kind, source) in rows.items():
            cache.log(day, source, kind.upper())
            if kind == "closed":
                continue
            if args.accept_revision:
                cache.accept_revision(day, args.accept_revision, args.evidence)
            status = cache.reconcile(day, folder=args.import_dir, client=client,
                                     refresh=args.refresh, pending_notice=args.pending_notice)
            counts[status] += 1
            print(day, status)
            if status == "NOTICE_CONFLICT":
                print("Notice recorded for review. An accepted report already exists "
                      "in the manifest. Check its integrity and publication evidence.")
                return 2
            if client and client.stopped:
                print("Retrieval suspended. Check access and retry instructions.")
                break

    verified = counts["VERIFIED"] + counts["CACHED"]
    unprocessed = expected_sessions - counts.total()
    print(f"{verified}/{expected_sessions} verified; {unprocessed} unprocessed")
    print(dict(counts))
    return 0 if verified == expected_sessions else 1


def main(argv=None, root=RAW):
    args = arguments(argv)
    start, end = requested_range(args)
    try:
        rows = calendar(start, end, args.calendar)
        if args.sessions is not None:
            rows = last_sessions(rows, args.sessions)
        with requests.Session() as session:
            return run(args, rows, root, session)
    except (OSError, ValueError, sqlite3.Error, Timeout) as exc:
        print(f"Cannot complete run: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
