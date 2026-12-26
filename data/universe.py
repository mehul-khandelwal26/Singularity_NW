"""Publish the fixed November 2021 universe locally, without replacing an existing cohort."""

import argparse
import csv
import io
from collections import Counter
from pathlib import Path

from filelock import FileLock

from . import identity, liquidity, selection, tejhq
from .bhavcopy.calendar import START, CUTOFF
from .constituents import read_snapshot, write_csv

OUTPUT = Path(__file__).with_name("universe.csv")


def freeze_rows(report):
    if len(report) != 500 or len({row["ticker"] for row in report}) != 500:
        raise ValueError("Incomplete candidate list")
    resolved = {"unchanged", "verified split", "verified rename"}
    if any(row["identity_status"] not in resolved for row in report):
        raise ValueError("Unresolved identity in candidate list")

    picks = []
    groups = Counter()
    industries = Counter()
    identifiers = set()
    for row in report:
        if not row["selected"]:
            continue
        if row["eq_sessions"] != 60 or row["snapshot"] != CUTOFF or row["window_start"] != START:
            raise ValueError("Invalid coverage or snapshot")
        isin = row["cutoff_isin"]
        if not isin or isin in identifiers:
            raise ValueError("Missing or duplicate ISIN")
        identifiers.add(isin)
        groups[row["index"], row["group"]] += 1
        industries[row["index"], row["industry"]] += 1
        picks.append(dict(row, provisional=False))
    expected = {(index, group): 4 for index in selection.SIZES for group in range(1, 6)}
    if groups != expected or max(industries.values()) > 2:
        raise ValueError("Selection constraints failed")
    return picks


def publish(output, picks):
    lock_dir = output.parent / "processed"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with FileLock(str(lock_dir / "universe.lock"), timeout=10):
        if output.exists():
            buffer = io.StringIO(newline="")
            writer = csv.DictWriter(buffer, fieldnames=picks[0].keys())
            writer.writeheader()
            writer.writerows(picks)
            if output.read_bytes() != buffer.getvalue().encode("utf-8"):
                raise ValueError("Existing universe differs. Review it before replacing the file.")
            return
        write_csv(output, picks)


def freeze(archive):
    members = read_snapshot(archive)
    if not identity.CHANGES.keys() <= members.keys():
        raise ValueError("Expected historical constituent missing")
    observations = tejhq.read_observations(START, CUTOFF)
    histories, checks = identity.resolve(members, observations, identity.selection_sessions())
    report = selection.preview(members, liquidity.measure(histories, checks), checks)
    picks = freeze_rows(report)
    publish(OUTPUT, picks)
    print("Fixed cohort:", len(picks), OUTPUT)
    print("Snapshot publication date remains unverified.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    freeze(parser.parse_args().archive)


if __name__ == "__main__":
    main()
