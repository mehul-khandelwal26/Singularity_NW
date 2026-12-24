"""Audit November 2021 index constituents against the 60-session window."""

import argparse
import csv
import hashlib
import io
import zipfile
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import pdfplumber

from . import tejhq
from .bhavcopy.calendar import START, CUTOFF, calendar
from .observations import valid_isin

OUTPUT = Path(__file__).parent / "processed" / "constituents_20211130.csv"
# Pin individual PDFs so repacking the same reports does not change the input.
REPORTS = {
    "NIFTY_100_Nov2021.pdf": "2ba8ebd02917b71358d504def2efc65ad879fe27e6c5dbeb77dc509d6c553a52",
    "NIFTY_Midcap_150_Nov2021.pdf": "e9a3297e387bf501549cad8c3ccb56ae054fb6295f277ece05bc6e9ccc828eaf",
    "NIFTY_Smallcap_250_Nov2021.pdf": "f183b26357ba159c4354a0cf3da59dc7e927bc6a52574014e7dbeb0baaf49504",
}


def page_rows(page, index):
    words = page.extract_words()
    title = " ".join(w["text"] for w in words if w["top"] < 100)
    if title != f"Constituents of {index} November 30, 2021":
        raise ValueError(f"Unexpected report header: {title}")

    # Each ticker starts a 23-point row. Wrapped names can start above it.
    for word in words:
        if abs(word["x0"] - 28) > 1 or not 140 <= word["top"] <= 745:
            continue
        cells = [[], [], [], [], [], []]
        for item in words:
            if abs(item["top"] - word["top"]) > 10:
                continue
            x = item["x0"]
            column = sum(x >= boundary for boundary in (100, 229, 390, 460, 530))
            cells[column].append(item["text"])
        ticker, name, industry, close, cap, weight = [" ".join(cell) for cell in cells]
        if not name or not industry or int(cap) <= 0 or Decimal(weight) <= 0:
            raise ValueError(f"Invalid constituent: {ticker}")
        yield dict(index=index, ticker=ticker, name=name, industry=industry,
                   close=Decimal(close), index_cap_crore=int(cap), weight_pct=Decimal(weight))


def read_snapshot(path):
    members = {}
    with zipfile.ZipFile(path) as archive:
        for filename, digest in REPORTS.items():
            if archive.namelist().count(filename) != 1:
                raise ValueError(f"Expected exactly one {filename}")
            raw = archive.read(filename)
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError(f"Report changed: {filename}")
            index = filename.removesuffix("_Nov2021.pdf").replace("_", " ")
            expected = int(index.split()[-1])
            count = 0
            with pdfplumber.open(io.BytesIO(raw)) as pdf:
                for page in pdf.pages:
                    for row in page_rows(page, index):
                        ticker = row["ticker"]
                        if ticker in members:
                            raise ValueError(f"Duplicate ticker: {ticker}")
                        row.update(snapshot=CUTOFF, report=filename, page=page.page_number,
                                   created=pdf.metadata["CreationDate"], publication="unverified")
                        members[ticker] = row
                        count += 1
            if count != expected:
                raise ValueError(f"{index}: expected {expected}, found {count}")
    return members


def audit(members, observations, sessions):
    history = defaultdict(dict)
    symbols = defaultdict(set)
    eq_days = set()
    for row in observations:
        if row.date not in sessions:
            raise ValueError(f"Unexpected observation on {row.date}")
        if row.series == "EQ":
            eq_days.add(row.date)
        if row.isin:
            symbols[row.isin].add(row.ticker)
        if row.ticker in members:
            days = history[row.ticker]
            if row.date in days:
                raise ValueError(f"Ambiguous session: {row.ticker} {row.date}")
            days[row.date] = row

    if eq_days != sessions:
        raise ValueError("Selection window has missing EQ sessions")

    results = []
    cutoff_ids = set()
    for ticker, member in members.items():
        days = history[ticker]
        counts = Counter(row.series for row in days.values())
        issues = []
        identifiers = set()
        aliases = set()
        for row in days.values():
            if not row.isin or not valid_isin(row.isin):
                raise ValueError(f"Invalid identity: {ticker} {row.date}")
            identifiers.add(row.isin)
            aliases.update(symbols[row.isin] - {ticker})
        if len(identifiers) > 1:
            issues.append("ISIN change")
        if aliases:
            issues.append("shared ISIN")
        cutoff_id = ""
        if CUTOFF not in days:
            issues.append("missing cutoff")
        else:
            last = days[CUTOFF]
            cutoff_id = last.isin
            if cutoff_id in cutoff_ids:
                raise ValueError(f"Duplicate cutoff ISIN: {cutoff_id}")
            cutoff_ids.add(cutoff_id)
            if last.close is None or Decimal(str(last.close)) != member["close"]:
                issues.append("close mismatch")
        results.append(dict(member, cutoff_isin=cutoff_id, isins=" ".join(sorted(identifiers)),
                            other_tickers=" ".join(sorted(aliases)), eq=counts["EQ"],
                            be=counts["BE"], bz=counts["BZ"], absent=len(sessions) - len(days),
                            review=", ".join(issues)))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    plan = calendar(START, CUTOFF, tejhq.CALENDAR)
    sessions = {day for day, (kind, _) in plan.items() if kind != "closed"}
    if len(sessions) != 60 or CUTOFF not in sessions:
        raise ValueError("Expected 60 sessions ending on 30 November 2021")
    members = read_snapshot(args.archive)
    results = audit(members, tejhq.read_observations(START, CUTOFF), sessions)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temporary = OUTPUT.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=results[0].keys())
        writer.writeheader()
        writer.writerows(results)
    temporary.replace(OUTPUT)
    print("Constituents:", len(results))
    print("Full EQ history:", sum(row["eq"] == 60 for row in results))
    print("Publication date unverified. Review these identities before selection.")
    for row in results:
        if row["review"]:
            print(row["ticker"], row["review"], row["other_tickers"])
    print(OUTPUT)


if __name__ == "__main__":
    main()
