"""Provisional selection for the 30 November 2021 snapshot."""

import argparse
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from . import identity, liquidity, tejhq
from .bhavcopy.calendar import START, CUTOFF
from .constituents import read_snapshot, write_csv

SIZES = {"NIFTY 100": 100, "NIFTY Midcap 150": 150, "NIFTY Smallcap 250": 250}
OUTPUT = liquidity.OUTPUT.with_name("selection_preview_20211130.csv")


def tie_key(row):
    return -row["index_cap_crore"], row["ticker"]


def rank_index(rows):
    ordered = sorted(rows, key=lambda row: (-row["weight_pct"], tie_key(row)))
    width = len(rows) // 5
    for position, row in enumerate(ordered):
        row.update(weight_rank=position + 1, group=position // width + 1,
                   liquidity_rank=None, selected=False, reason="")
        if row["identity_status"] == "review":
            row["reason"] = "identity review"
        elif row["identity_status"] not in {"unchanged", "verified split", "verified rename"}:
            raise ValueError(f"Unknown status for {row['ticker']}")
        elif row["eq_sessions"] != 60:
            row["reason"] = "fewer than 60 EQ sessions"
        else:
            value = row["mdtv_inr"]
            if value is None or not value.is_finite() or value < 0:
                raise ValueError(f"Invalid median for {row['ticker']}")

    for group in range(1, 6):
        eligible = [row for row in ordered if row["group"] == group and not row["reason"]]
        eligible.sort(key=lambda row: (-row["mdtv_inr"], tie_key(row)))
        if len(eligible) < 4:
            raise ValueError(f"{ordered[0]['index']} group {group}: fewer than four candidates")
        for rank, row in enumerate(eligible, start=1):
            row["liquidity_rank"] = rank
    return ordered


def industry_options(rows):
    # No solution can use a third candidate from the same industry and group.
    shortlist = []
    for group in range(1, 6):
        candidates = [row for row in rows if row["group"] == group]
        candidates.sort(key=lambda row: row["liquidity_rank"])
        shortlist.extend(candidates[:2])

    for size in (1, 2):
        for choice in combinations(shortlist, size):
            groups = [row["group"] - 1 for row in choice]
            cost = sum(row["liquidity_rank"] for row in choice)
            keys = tuple(tie_key(row) for row in choice)
            yield groups, cost, keys


def optimise(rows):
    industries = defaultdict(list)
    for row in rows:
        if row["liquidity_rank"] is not None:
            industries[row["industry"]].append(row)

    # A state records the seats filled in each group. After each industry,
    # later choices depend only on these five counts.
    best = {(0, 0, 0, 0, 0): (0, ())}
    for industry in sorted(industries):
        updated = best.copy()  # Taking nobody from this industry is allowed.
        for groups, cost, keys in industry_options(industries[industry]):
            for counts, (score, chosen) in best.items():
                seats = list(counts)
                for group in groups:
                    seats[group] += 1
                if max(seats) > 4:
                    continue
                state = tuple(seats)
                if state in updated and updated[state][0] < score + cost:
                    continue
                candidate = (score + cost, tuple(sorted(chosen + keys)))
                if state not in updated or candidate < updated[state]:
                    updated[state] = candidate
        best = updated

    target = (4, 4, 4, 4, 4)
    if target not in best:
        raise ValueError(f"{rows[0]['index']}: industry cap prevents filling all five groups")
    return {ticker for _, ticker in best[target][1]}


def preview(members, measurements, identities):
    metrics = {row["ticker"]: row for row in measurements}
    checks = {entry["ticker"]: entry for entry in identities}
    if (metrics.keys() != members.keys() or checks.keys() != members.keys()
            or len(metrics) != len(measurements) or len(checks) != len(identities)):
        raise ValueError("Snapshot and audit tickers disagree")
    if len(members) != sum(SIZES.values()):
        raise ValueError("Expected 500 snapshot tickers")

    # A stale liquidity result must never override the identity audit.
    for ticker, member in members.items():
        check = checks[ticker]
        metric = metrics[ticker]
        if member["ticker"] != ticker or member["snapshot"] != CUTOFF:
            raise ValueError(f"Unexpected snapshot for {ticker}")
        if metric["identity_status"] != check["status"] or metric["eq_sessions"] != check["linked_eq"]:
            raise ValueError(f"Liquidity and identity audits disagree for {ticker}")
        if check["status"] != "review" and not check["history_complete"]:
            raise ValueError(f"Incomplete resolved history for {ticker}")

    report = []
    selected_ids = set()
    for index, size in SIZES.items():
        rows = []
        for ticker, member in members.items():
            if member["index"] == index:
                rows.append(dict(member, **metrics[ticker], cutoff_isin=checks[ticker]["cutoff_isin"],
                                 window_start=START, provisional=True))
        if len(rows) != size:
            raise ValueError(f"Unexpected constituent count for {index}")
        ordered = rank_index(rows)
        chosen = optimise(ordered)
        counts = Counter(row["industry"] for row in ordered if row["ticker"] in chosen)
        for row in ordered:
            if row["reason"]:
                continue
            if row["ticker"] in chosen:
                if not row["cutoff_isin"] or row["cutoff_isin"] in selected_ids:
                    raise ValueError("Missing or repeated selected ISIN")
                selected_ids.add(row["cutoff_isin"])
                row.update(selected=True, reason="selected by joint ranking")
            elif counts[row["industry"]] == 2:
                row["reason"] = "industry cap reached"
            else:
                row["reason"] = "group filled"
        report.extend(ordered)
    if len(selected_ids) != 60:
        raise ValueError("Expected 60 distinct selected securities")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    members = read_snapshot(args.archive)
    if not identity.CHANGES.keys() <= members.keys():
        raise ValueError("Expected historical constituent missing")
    observations = tejhq.read_observations(START, CUTOFF)
    histories, checks = identity.resolve(members, observations, identity.selection_sessions())
    report = preview(members, liquidity.measure(histories, checks), checks)
    write_csv(OUTPUT, report)
    print("Provisional only. Verify publication and outstanding identities before freezing.")
    print(dict(Counter(row["reason"] for row in report)))
    print(OUTPUT)


if __name__ == "__main__":
    main()
