"""Rebuild the fixed-cohort dataset from local sources only."""
from collections import Counter
from filelock import FileLock

from . import actions, adjustments, cleaning, compare, portfolio_events, tejhq, universe
from .bhavcopy.calendar import FIRST, LAST, calendar
from . import dataset, hybrid


def check_sessions(end=LAST):
    if actions.source.REVISION != tejhq.REVISION or actions.source.END != tejhq.COVERAGE_END:
        raise ValueError("Price and action pins disagree")
    plan = calendar(FIRST, end, tejhq.CALENDAR)
    dates = set()
    eq = Counter()
    for row in hybrid.read_observations(FIRST, end):
        dates.add(row.date)
        if row.series == "EQ":
            eq[row.date] += 1
    matched, missing, uncovered, unexpected = tejhq.reconcile(plan, dates, eq.keys(), end)
    if missing or unexpected or uncovered or max(dates, default=None) != end:
        raise ValueError(f"Check provider coverage: missing {missing}, unexpected {unexpected}")
    print("Verified sessions:", matched, "outside provider coverage:", len(uncovered))


def rebuild():
    root = actions.DATA / "processed"
    root.mkdir(exist_ok=True)
    # Keep accepted ZIP versions stable across all stages and publication.
    with (FileLock(root / "pipeline.lock", timeout=10),
          FileLock(compare.RAW / "writer.lock", timeout=10)):
        universe.freeze(actions.DATA / "raw/indices_dataNov2021.zip")
        check_sessions()
        if compare.main(["--date", "2021-11-04", "--date", "2021-11-30", "--date", "2024-07-08"]):
            raise ValueError("Original NSE comparison failed")
        actions.source.inventory(actions.NSE)
        actions.publish(actions.OUTPUT, *actions.build_reports())
        adjustments.publish(adjustments.END)
        portfolio_events.publish()
        folder = cleaning.publish()
        return dataset.export(folder)


if __name__ == "__main__":
    print(rebuild())
