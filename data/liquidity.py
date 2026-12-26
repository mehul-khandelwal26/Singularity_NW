"""Measure EQ turnover over the November 2021 selection window."""

import argparse
from decimal import Decimal
from pathlib import Path
from statistics import median

from .constituents import write_csv
from .identity import OUTPUT as IDENTITY_OUTPUT, selection_sessions, snapshot_histories

OUTPUT = IDENTITY_OUTPUT.with_name("liquidity_20211130.csv")


def eq_turnovers(ticker, history, sessions):
    """Require one observed row per session, but measure only EQ turnover."""
    seen = set()
    values = []
    for row in history:
        if row.date not in sessions or row.date in seen:
            raise ValueError(f"Unexpected or duplicate session: {ticker} {row.date}")
        seen.add(row.date)
        if row.series in {"BE", "BZ"}:
            continue
        if row.series != "EQ":
            raise ValueError(f"Unexpected series {row.series}: {ticker} {row.date}")
        if row.turnover is None:
            raise ValueError(f"Missing EQ turnover: {ticker} {row.date}")
        value = Decimal(str(row.turnover))
        if not value.is_finite() or value < 0:
            raise ValueError(f"Invalid EQ turnover: {ticker} {row.date}")
        values.append(value)
    if seen != sessions:
        raise ValueError(f"Incomplete session history: {ticker}")
    return values


def measure(histories, report):
    sessions = selection_sessions()
    results = []
    for entry in report:
        ticker = entry["ticker"]
        status = entry["status"]
        result = dict(ticker=ticker, identity_status=status, eq_sessions=None,
                      zero_turnover_sessions=None, mdtv_inr=None)
        if status in {"unchanged", "verified rename", "verified split"}:
            values = eq_turnovers(ticker, histories[ticker], sessions)
            result["eq_sessions"] = len(values)
            result["zero_turnover_sessions"] = values.count(0)
            if values:
                result["mdtv_inr"] = median(values)
        elif status != "review":
            raise ValueError(f"Unknown identity status for {ticker}: {status}")
        results.append(result)
    return results


def coverage_counts(results):
    """Compare minimum counts without assigning eligibility."""
    counts = {60: 0, 57: 0, 54: 0}
    for row in results:
        if row["mdtv_inr"] is None:
            continue
        for minimum in counts:
            if row["eq_sessions"] >= minimum:
                counts[minimum] += 1
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    histories, report = snapshot_histories(args.archive)
    results = measure(histories, report)
    write_csv(OUTPUT, results)
    measured = sum(row["mdtv_inr"] is not None for row in results)
    print("Measured:", measured, "of", len(results))
    for minimum, count in coverage_counts(results).items():
        print("At least", minimum, "EQ sessions:", count)
    print(OUTPUT)


if __name__ == "__main__":
    main()
