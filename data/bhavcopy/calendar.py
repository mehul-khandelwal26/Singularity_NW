"""Cash-market sessions, including dated exceptions to the weekday schedule."""

import csv
from datetime import date, timedelta
from pathlib import Path

from .. import snapshot

FIRST = date(2020, 12, 19)
LAST = date(2026, 12, 18)
START = date(2021, 9, 2)
CUTOFF = date(2021, 11, 30)
NOTICE = "https://nsearchives.nseindia.com/content/circulars/CMTR46623.pdf"


def calendar(start: date, end: date, path: Path | None = None):
    if not FIRST <= start <= end <= LAST:
        raise ValueError("Range outside project dates or reversed")
    if path is None:
        if start < START or end > CUTOFF:
            raise ValueError("Supply a reviewed daily calendar outside the pilot window")
        return pilot_calendar(start, end)

    return read_calendar(path, start, end)


def pilot_calendar(start, end):
    closed = {(9, 10), (10, 15), (11, 5), (11, 19)}
    rows = {}
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        kind = "regular"
        if day.weekday() >= 5 or (day.month, day.day) in closed:
            kind = "closed"
        # Muhurat trading took place on the Diwali holiday.
        if day == date(2021, 11, 4):
            kind = "special"
        rows[day] = (kind, NOTICE)
    return rows


def read_calendar(path, start, end):

    rows = {}
    with snapshot.text(path) as source:
        for row in csv.DictReader(source):
            day = date.fromisoformat(row.get("date") or "")
            kind = row.get("session")
            evidence = (row.get("source") or "").strip()
            if day in rows or not evidence or kind not in {"regular", "special", "closed"}:
                raise ValueError(f"Invalid or duplicate calendar entry for {day}")
            if day.weekday() >= 5 and kind == "regular":
                raise ValueError(f"Weekend trading needs a special session entry for {day}")
            rows[day] = kind, evidence

    selected = {}
    for day in sorted(rows):
        if start <= day <= end:
            selected[day] = rows[day]
    if len(selected) != (end - start).days + 1:
        raise ValueError("Calendar has gaps")
    return selected


def last_sessions(rows, count):
    trading_days = []
    for day, (kind, source) in rows.items():
        if kind != "closed":
            trading_days.append(day)

    if not 0 < count <= len(trading_days):
        raise ValueError("Insufficient calendar coverage or invalid session count")
    # Keep closed days in the selected range for the plan and audit log.
    first_session = trading_days[-count]
    return {day: info for day, info in rows.items() if day >= first_session}


def reconcile(plan, observed, eq_dates, coverage_end):
    """Compare dates in a requested window against a fixed provider cutoff."""
    expected = set()
    for day, (kind, _) in plan.items():
        if kind != "closed":
            expected.add(day)

    missing = []
    uncovered = []
    for day in sorted(expected.difference(eq_dates)):
        if day > coverage_end and day not in observed:
            uncovered.append(day)
        else:
            missing.append(day)

    unexpected = sorted(observed - expected)
    matched = len(expected.intersection(eq_dates))
    return matched, missing, uncovered, unexpected
