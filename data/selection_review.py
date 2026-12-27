"""Compare provisional selections without approving any historical identity."""

import argparse
from datetime import date
from itertools import combinations
from pathlib import Path
from statistics import median

from . import compare, identity, liquidity, selection, tejhq
from .bhavcopy.calendar import START, CUTOFF
from .constituents import read_snapshot, write_csv

OUTPUT = selection.OUTPUT.with_name("selection_review_20211130.csv")
# Old identifiers in the issuer reports cited in the README. The later
# identifiers must also appear in both original November NSE reports.
PAIRS = {
    "AFFLE": ("INE00WC01019", "INE00WC01027"),
    "IRCTC": ("INE335Y01012", "INE335Y01020"),
    "KPRMILL": ("INE930H01023", "INE930H01031"),
}


def check_originals(reports):
    for day in (date(2021, 11, 4), CUTOFF):
        for ticker, (_, new_id) in PAIRS.items():
            matches = [row for row in reports[day] if row.ticker == ticker]
            if len(matches) != 1:
                raise ValueError(f"Expected one NSE observation for {ticker} on {day}")
            row = matches[0]
            if row.date != day or row.isin != new_id or row.series != "EQ":
                raise ValueError(f"NSE identity mismatch for {ticker} on {day}")


def hypothetical_metrics(checks, observations, sessions):
    pending = {row["ticker"] for row in checks if row["status"] == "review"}
    if pending != PAIRS.keys():
        raise ValueError("Review scope changed. Recheck the evidence before rerunning.")
    metrics = {}
    for check in checks:
        ticker = check["ticker"]
        if ticker not in pending:
            continue
        change = identity.CHANGES[ticker]
        if (change.old_isin, change.new_isin) != PAIRS[ticker]:
            raise ValueError(f"Evidence does not match {ticker}")
        if check["cutoff_isin"] != change.new_isin or check["old_isin"] != change.old_isin:
            raise ValueError(f"Audit identifiers disagree for {ticker}")
        if check["audit_flags"] != "ISIN change" or change.kind != "split":
            raise ValueError(f"Unexplained identity issue for {ticker}")
        history = [row for row in observations if row.ticker == ticker]
        identity.check_change(ticker, change, history, sessions)
        values = liquidity.eq_turnovers(ticker, history, sessions)
        if len(values) != check["raw_eq"]:
            raise ValueError(f"Audit coverage disagrees for {ticker}")
        # A missing result is an error. None records a checked coverage shortfall.
        metrics[ticker] = None
        if len(values) == 60:
            metrics[ticker] = median(values)
    return metrics


def scenario(baseline, assumed, medians):
    picks = set()
    pending = {row["ticker"] for row in baseline if row["identity_status"] == "review"}
    if not assumed <= PAIRS.keys() or not assumed <= pending:
        raise ValueError("Unexpected assumed identity")
    if not assumed <= medians.keys():
        raise ValueError("Missing hypothetical measurement")
    selected_ids = set()
    for index in selection.SIZES:
        rows = []
        for entry in baseline:
            if entry["index"] != index:
                continue
            row = entry.copy()
            ticker = row["ticker"]
            if row["identity_status"] == "review":
                if row["liquidity_rank"] is not None:
                    raise ValueError(f"Unexpected baseline rank for {ticker}")
                if ticker not in assumed:
                    continue
                if row["cutoff_isin"] != PAIRS[ticker][1]:
                    raise ValueError(f"Unexpected cutoff ISIN for {ticker}")
                value = medians[ticker]
                if value is None:
                    continue
                if not value.is_finite() or value < 0:
                    raise ValueError(f"Invalid hypothetical median for {ticker}")
                row["mdtv_inr"] = value
            elif row["liquidity_rank"] is None:
                continue
            rows.append(row)
        for group in range(1, 6):
            eligible = [row for row in rows if row["group"] == group]
            if len(eligible) < 4:
                raise ValueError(f"{index} group {group}: fewer than four candidates")
            eligible.sort(key=lambda row: (-row["mdtv_inr"], selection.tie_key(row)))
            for rank, row in enumerate(eligible, start=1):
                row["liquidity_rank"] = rank
        chosen = selection.optimise(rows)
        for row in rows:
            if row["ticker"] in chosen:
                isin = row["cutoff_isin"]
                if not isin or isin in selected_ids:
                    raise ValueError("Missing or repeated scenario ISIN")
                selected_ids.add(isin)
        picks.update(chosen)
    if len(picks) != 60:
        raise ValueError("Scenario did not produce 60 distinct tickers")
    return picks


def compare_scenarios(baseline, medians):
    original = {row["ticker"] for row in baseline if row["selected"]}
    results = []
    for size in range(len(PAIRS) + 1):
        for subset in combinations(sorted(PAIRS), size):
            picks = scenario(baseline, set(subset), medians)
            if not subset and picks != original:
                raise ValueError("Baseline mismatch")
            results.append(dict(
                hypothetical=True, assumed_links=" ".join(subset) or "none",
                added=" ".join(sorted(picks - original)),
                removed=" ".join(sorted(original - picks)),
                common=len(original & picks),
            ))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    originals = {}
    for day in (date(2021, 11, 4), CUTOFF):
        originals[day] = compare.read_nse(compare.RAW, day)
    check_originals(originals)
    members = read_snapshot(args.archive)
    sessions = identity.selection_sessions()
    observations = list(tejhq.read_observations(START, CUTOFF))
    histories, checks = identity.resolve(members, observations, sessions, replay_original=True)
    metrics = liquidity.measure(histories, checks)
    baseline = selection.preview(members, metrics, checks)
    medians = hypothetical_metrics(checks, observations, sessions)
    results = compare_scenarios(baseline, medians)
    write_csv(OUTPUT, results)
    print("Hypothetical changes only. Publication date unverified.")
    print(OUTPUT)


if __name__ == "__main__":
    main()
