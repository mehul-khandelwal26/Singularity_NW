"""Build a local, retrospective corporate action audit from pinned inputs."""
import csv
import hashlib
import io
import json
import tempfile
import time
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

import pyarrow.parquet as pq
from filelock import FileLock

from . import action_sources as source, security_history as history, tejhq
from .action_verification import assess, reconcile
from .action_terms import parse
from . import hybrid, snapshot
from .bhavcopy.calendar import FIRST, LAST, calendar
from .compare import read_nse, RAW

DATA = Path(__file__).parent
NSE = RAW / "CF-CA-equities-15-12-2023-to-19-12-2026.csv"
OUTPUT = DATA / "processed" / "actions"
NSE_SHA256 = "e0dfc7f9002beae7c93404db6baf357832ffae07d7d6e9a2b27a724e43c38c57"

# These schemes affect positions even when the action feed has no merger row.
# Evidence and record dates are separate from observed trading boundaries.
RELATIONS = [
    ("MINDTREE", "LTI", "2022-11-14", "", "73:100", "absorption"),
    ("INOXLEISUR", "PVR", "2023-02-06", "2023-02-17", "", "PVR survives"),
    ("TATACOFFEE", "TATACONSUM", "2024-01-01", "2024-01-15", "1:22 + 14:55", "two legs"),
    ("TV18BRDCST", "NETWORK18", "", "2024-10-16", "100:172", "amalgamation"),
]


def read(path):
    with snapshot.text(path) as stream:
        return list(csv.DictReader(stream))


def render(folder, tables, summary, *, summary_name="corporate_actions_summary.json",
           write_extra=None, headers=None):
    """Write one snapshot and fingerprint it without changing the current version."""
    for name, rows in tables.items():
        with (folder / (name + ".csv")).open("w", encoding="utf8", newline="") as stream:
            if not rows and headers and name in headers:
                fields = headers[name]
            elif not rows and name == "corporate_actions_review":
                fields = tables["corporate_actions_normalized"][0].keys()
            elif not rows:
                continue
            else:
                fields = rows[0].keys()
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
    if write_extra:
        write_extra(folder)
    (folder / summary_name).write_text(
        json.dumps(summary, sort_keys=True, indent=2), encoding="utf8")
    hashes = {}
    for path in sorted(folder.iterdir()):
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    payload = json.dumps(hashes, sort_keys=True, indent=2)
    version = hashlib.sha256(payload.encode()).hexdigest()[:16]
    return dict(version=version, hashes=hashes)


def publish_path(source, destination):
    """Windows readers can briefly hold a newly closed file or directory."""
    for delay in (0.05, 0.15, 0.4, None):
        try:
            source.rename(destination)
            return
        except PermissionError:
            if delay is None:
                raise
            time.sleep(delay)


def publish(root, tables, summary, *, summary_name="corporate_actions_summary.json",
            write_extra=None, headers=None):
    # Readers follow one pointer after all files are closed. Older snapshots
    # remain readable even if publication stops between the two renames.
    root.mkdir(parents=True, exist_ok=True)
    with FileLock(str(root / "writer.lock")), tempfile.TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp) / "reports"
        folder.mkdir()
        metadata = render(folder, tables, summary, summary_name=summary_name,
                          write_extra=write_extra, headers=headers)
        version = metadata["version"]
        hashes = metadata["hashes"]
        destination = root / version
        if not destination.exists():
            publish_path(folder, destination)
        for name, digest in hashes.items():
            if hashlib.sha256((destination / name).read_bytes()).hexdigest() != digest:
                raise ValueError("Damaged published snapshot")
        pointer = Path(tmp) / "current.json"
        pointer.write_text(json.dumps(metadata, indent=2), encoding="utf8")
        pointer.replace(root / "current.json")
        return destination


def inputs(members):
    manifest = json.loads((source.ROOT / "manifest.json").read_text())
    images = {}
    for name, (size, digest) in source.FILES.items():
        images[name] = snapshot.verified(source.ROOT / name, size, digest)
        if manifest[name]["revision"] != source.REVISION or manifest[name]["sha256"] != digest:
            raise ValueError("Unexpected source revision or digest")
    symbols = pq.read_table(io.BytesIO(images["symbol_history/nse.parquet"])).to_pylist()
    actions = []
    for year in range(2020, 2027):
        path = source.ROOT / f"actions/nse_{year}.parquet"
        for pos, item in enumerate(pq.read_table(io.BytesIO(images[f"actions/{path.name}"])).to_pylist(), 1):
            item["source_id"] = f"TejHQ/{path.name}#{pos}"
            actions.append(item)
    candidates, names = source.candidates(members, symbols, actions)
    inventory = read(DATA / "processed/action_candidates.csv")
    if not candidates or len(inventory) != len(candidates):
        raise ValueError("Rebuild the Stage 6A inventory")
    for row, saved in zip(candidates, inventory):
        for field, value in row.items():
            if field != "source_id" and saved[field] != ("" if value is None else str(value)):
                raise ValueError(f"Inventory mismatch: {field}")
    return candidates, names, symbols


def references(names):
    # Hash and parse one snapshot. Reopening the path can pick up a different export.
    content = NSE.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    if digest != NSE_SHA256:
        raise ValueError("Review the changed NSE action export before extending coverage")
    records = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""))
    matches = defaultdict(list)
    outside = []
    for number, r in enumerate(records, 2):
        if r["SYMBOL"] not in names:
            continue
        day = datetime.strptime(r["EX-DATE"], "%d-%b-%Y").date()
        if day > LAST:
            continue
        if day > source.END:
            outside.append(dict(r, source_id=f"NSE#{number}", status="outside coverage"))
        elif day >= source.CSV_START:
            if r["SERIES"] != "EQ":
                raise ValueError("Unsupported reference series")
            key = source.event_key(r["SYMBOL"], day, r["PURPOSE"])
            record = r["RECORD DATE"]
            if record not in ("", "-"):
                record = str(datetime.strptime(record, "%d-%b-%Y").date())
            matches[key].append((number, record))
    return matches, outside, digest


def extension_events(notices, days, daily):
    """Bind the NSE action export to verified exchange identities on each ex-date."""
    owners = {}
    for (ticker, day), row in daily.items():
        if day > source.END and row["status"] == "confirmed" and row["series"] == "EQ":
            owners[row["ticker"], day] = ticker
    for notice in notices:
        day = datetime.strptime(notice["EX-DATE"], "%d-%b-%Y").date()
        symbol = notice["SYMBOL"]
        ticker = owners.get((symbol, day))
        if not ticker or notice["SERIES"] != "EQ":
            raise ValueError(f"Unverified NSE event identity {symbol} {day}")
        parts = parse(notice["PURPOSE"])
        if len(parts) != 1 or parts[0]["category"] not in ("dividend", "buyback"):
            raise ValueError(f"Review NSE action before extending prices: {symbol} {day}")
        current = daily[ticker, day]
        record = datetime.strptime(notice["RECORD DATE"], "%d-%b-%Y").date()
        row = dict(exchange="NSE", symbol=symbol, company=notice["COMPANY NAME"],
                   isin=current["isin"], ex_date=day, record_date=record,
                   raw_subject=notice["PURPOSE"], type=parts[0]["category"],
                   source_id=notice["source_id"], nse_id=notice["source_id"],
                   nse_record_date=str(record), snapshot_isins=current["security_id"],
                   match="NSE ex-date symbol", isin_differs=current["isin"] != current["security_id"],
                   outside_alias_period=False)
        event, = assess(row, ticker, None, [], days, daily)
        if event["review"] or event["eligible"]:
            raise ValueError(f"Review NSE terms {symbol} {day}")
        event.update(isin="", identity_reason="ISIN from ex-date Bhavcopy, absent from action CSV",
                     terms_source="NSE corporate action CSV")
        yield event


def build_reports():
    members = read(DATA / "universe.csv")
    universe = {r["ticker"]: r["cutoff_isin"] for r in members}
    inverse = {v: k for k, v in universe.items()}
    if (len(universe) != 60 or len(members) != 60 or len(inverse) != 60
            or any(r["provisional"] != "False" for r in members)):
        raise ValueError("Expected frozen universe")
    companies = {r["ticker"]: r["name"] for r in members}
    candidates, names, symbols = inputs(members)
    matches, outside, nse_digest = references(names)
    days = sorted(d for d, (kind, _) in calendar(FIRST, LAST, tejhq.CALENDAR).items()
                  if kind != "closed")
    ids = set(inverse)
    for _, _, old, new in history.SPLITS.values():
        ids.update([old, new])
    archives = hybrid.extension_archives(RAW, hybrid.extension_days(LAST))
    rows = history.observations(names, ids, LAST, archives=archives)
    daily, intervals = history.build(universe, symbols, days, rows)
    for day in (date(2021, 11, 4), date(2021, 11, 30), date(2024, 7, 8)):
        original = {(x.ticker, x.isin) for x in read_nse(RAW, day)}
        for ticker in universe:
            trading = daily[ticker, day]
            if trading["series"] == "EQ" and (trading["ticker"], trading["isin"]) not in original:
                raise ValueError(f"Original archive disagreement {ticker} {day}")
    events = []
    ownership = Counter()
    for row in candidates:
        row["nse_id"] = ""
        row["nse_record_date"] = ""
        if row["ex_date"] >= source.CSV_START:
            key = source.event_key(row["symbol"], row["ex_date"], row["raw_subject"])
            if not matches[key]:
                raise ValueError(f"Unmatched candidate {key}")
            number, record = matches[key].pop(0)
            row.update(nse_id=f"NSE#{number}", nse_record_date=record)
        owners = row["snapshot_isins"].split()
        ticker = inverse[owners[0]] if len(owners) == 1 else ""
        parts = list(assess(row, ticker, companies.get(ticker), symbols, days, daily))
        ownership[parts[0]["identity_reason"]] += 1
        events.extend(parts)
    if any(matches.values()):
        raise ValueError("Unmatched NSE events in overlap")
    events.extend(extension_events(outside, days, daily))
    reconcile(events)
    review = [e for e in events if e["review"]]
    relationships = []
    for old, new, effective, record, terms, note in RELATIONS:
        relationships.append(dict(predecessor=old, successor=new, effective=effective,
                                  record_date=record, entitlement=terms, context=note,
                                  evidence="FINDINGS.md#portfolio-events", eligible=False,
                                  treatment="portfolio review only"))
    tables = dict(historical_identity_map=intervals, corporate_actions_normalized=events,
                  scheme_relationships=relationships,
                  corporate_actions_review=review, nse_extension=[dict(row, status="NSE only") for row in outside])
    summary = dict(revision=tejhq.REVISION, nse_sha256=nse_digest,
                   first=str(FIRST), last=str(LAST), tejhq_end=str(source.END), sessions=len(days),
                   universe_sha256=hashlib.sha256((DATA / "universe.csv").read_bytes()).hexdigest(),
                   provider_labels=Counter(row["type"] for row in candidates),
                   trading_status=Counter(row["status"] for row in daily.values()),
                   candidates=len(candidates), components=len(events), nse_extension=len(outside),
                   overlap=sum(bool(x["nse_id"]) for x in candidates),
                   categories=Counter(x["category"] for x in events),
                   statuses=Counter(x["status"] for x in events), ownership=ownership,
                   unmatched=sorted(set(universe) - {x["frozen"] for x in events}))
    summary["nse_archive_sha256"] = hybrid.verified_hashes(RAW, archives)
    entries = tejhq.load_manifest(tejhq.ROOT)
    summary["price_sha256"] = {name: entry["sha256"] for name, entry in entries.items()}
    summary["calendar_sha256"] = hashlib.sha256(tejhq.CALENDAR.read_bytes()).hexdigest()
    summary["action_sha256"] = {name: digest for name, (_, digest) in source.FILES.items()}
    return tables, summary


def main():
    # Share the importer's lock through publication, including the pointer swap.
    with FileLock(RAW / "writer.lock", timeout=10):
        tables, summary = build_reports()
        print(publish(OUTPUT, tables, summary))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
