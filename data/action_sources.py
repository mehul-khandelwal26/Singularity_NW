"""Acquire pinned action inputs and inventory candidates without adjusting prices."""

import argparse
import csv
import hashlib
import io
import json
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq
import requests
from filelock import FileLock

from .bhavcopy.calendar import FIRST, LAST
from .constituents import write_csv

DATA = Path(__file__).parent
ROOT = DATA / "raw" / "corporate_actions"
END = date(2026, 10, 30)
CSV_START = date(2023, 12, 15)
REVISION = "376e581bdbc05aa7705e3724d6f83d112f3adce3"
BASE = f"https://huggingface.co/datasets/tejhq/indian-markets/resolve/{REVISION}/"
# Sizes and LFS SHA-256 values from the revision-specific repository tree.
FILES = {
    "actions/nse_2020.parquet": (53930, "ba54cd67422a4b3e1f25a2add83186bed4f4248fc12e72310395c96a43e713f0"),
    "actions/nse_2021.parquet": (59733, "dc6cb859958d2e0d6e510e4c5c6f01b2cc8de0039c7e2b264eea34c4ae19b7a3"),
    "actions/nse_2022.parquet": (63489, "1bb830b5f3712d0f84b1c2888bf648751b276109eee24a1896a4eb3effda2150"),
    "actions/nse_2023.parquet": (66128, "679ffc4a694da7d59c137e22e432817a9a2affdccb53888fb0a34dfa4faa6c20"),
    "actions/nse_2024.parquet": (69812, "4644423341cd0089b171eeec9962aeb61fa5899534bbe83f812683a6f5b1c24f"),
    "actions/nse_2025.parquet": (54302, "74c0291c1ce08c61fe385ea71d9b321d6deba0a75bf4c1824f6c88a8030ec922"),
    "actions/nse_2026.parquet": (52959, "31e19478e05bc24c430c820172654d82d202025af8cc45f92e8222f403615a7a"),
    "symbol_history/nse.parquet": (75161, "ad7747f354c9914729a857f5cbd1bd62ec58bf7b7c30394ebcc8f8a39d28ea81"),
}


def verify(path, size, digest):
    if path.stat().st_size != size or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Input differs from pinned revision: {path}")


def manifest_record(name, size, digest, records):
    expected = dict(url=BASE + name, sha256=digest, size=size, revision=REVISION)
    if name in records:
        entry = records[name]
        if not isinstance(entry, dict) or any(entry.get(k) != v for k, v in expected.items()):
            raise ValueError(f"Conflicting acquisition manifest: {name}")
    return expected


def verify_local(root):
    records = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(records, dict) or records.keys() != FILES.keys():
        raise ValueError("Incomplete or unexpected action manifest")
    for name, (size, digest) in FILES.items():
        manifest_record(name, size, digest, records)
        verify(root / name, size, digest)


def acquire(root, download=False):
    root.mkdir(parents=True, exist_ok=True)
    with FileLock(str(root / "sources.lock"), timeout=15):
        manifest = root / "manifest.json"
        records = {}
        if manifest.exists():
            records = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(records, dict) or records.keys() - FILES.keys():
            raise ValueError("Unexpected acquisition manifest entries")
        for name, (size, digest) in FILES.items():
            path = root / name
            expected = manifest_record(name, size, digest, records)
            url = expected["url"]
            if path.exists():
                verify(path, size, digest)
                if name in records:
                    continue
            elif download:
                path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=root) as folder:
                    incoming = Path(folder) / "incoming"
                    with requests.get(url, timeout=(15, 90), stream=True) as response:
                        response.raise_for_status()
                        with incoming.open("wb") as output:
                            for chunk in response.iter_content(65536):
                                output.write(chunk)
                                if output.tell() > size:
                                    raise ValueError(f"Oversized download: {name}")
                    verify(incoming, size, digest)
                    incoming.replace(path)
                records[name] = {"retrieved_utc": datetime.now(timezone.utc).isoformat()}
            else:
                raise FileNotFoundError(f"{path} missing. Run with --download.")
            entry = records.setdefault(name, {"retrieved_utc": None})
            entry.update(expected)
            temporary = root / "manifest.tmp"
            temporary.write_text(json.dumps(records, indent=2), encoding="utf-8")
            temporary.replace(manifest)


def candidates(universe, history, actions):
    # A shared identifier suggests another spelling. It does not prove that
    # all events under that spelling belong to this security.
    symbols = {row["ticker"]: row["cutoff_isin"] for row in universe}
    aliases = defaultdict(set)
    periods = defaultdict(list)
    for row in history:
        if row["valid_to"] >= FIRST and row["valid_from"] <= END:
            if row["isin"] in symbols.values() and row["symbol"] not in symbols:
                aliases[row["symbol"]].add(row["isin"])
                periods[row["symbol"]].append((row["valid_from"], row["valid_to"]))

    results = []
    for row in actions:
        symbol = row["symbol"]
        if not FIRST <= row["ex_date"] <= END:
            continue
        if symbol in symbols:
            match = "snapshot ticker"
            ids = {symbols[symbol]}
        elif symbol in aliases:
            match = "possible alias"
            ids = aliases[symbol]
        else:
            continue
        outside_alias_period = False
        if symbol in aliases:
            outside_alias_period = not any(
                start <= row["ex_date"] <= end for start, end in periods[symbol]
            )
        results.append(dict(row, match=match, snapshot_isins=" ".join(sorted(ids)),
                            isin_differs=row["isin"] not in ids,
                            outside_alias_period=outside_alias_period))
    return results, set(symbols) | set(aliases)


def event_key(symbol, day, purpose):
    return symbol, day, purpose.strip().casefold()


def compare_csv(path, rows, symbols):
    return compare_csv_bytes(path.read_bytes(), rows, symbols)


def compare_csv_bytes(content, rows, symbols):
    provider = Counter()
    for row in rows:
        if CSV_START <= row["ex_date"] <= END:
            provider[event_key(row["symbol"], row["ex_date"], row["raw_subject"])] += 1
    reference = Counter()
    with io.StringIO(content.decode("utf-8-sig"), newline="") as file:
        reader = csv.DictReader(file)
        required = {"SYMBOL", "SERIES", "EX-DATE", "PURPOSE"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("Missing NSE action columns")
        for row in reader:
            if any(not (row[key] or "").strip() for key in required):
                raise ValueError(f"Incomplete NSE action at line {reader.line_num}")
            day = datetime.strptime(row["EX-DATE"], "%d-%b-%Y").date()
            if row["SYMBOL"] in symbols and CSV_START <= day <= END:
                if row["SERIES"] != "EQ":
                    raise ValueError(f"Review NSE series for {row['SYMBOL']} on {day}")
                reference[event_key(row["SYMBOL"], day, row["PURPOSE"])] += 1
    return provider & reference, provider - reference, reference - provider


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--nse-csv", type=Path, help="NSE equity export from 15 Dec 2023")
    args = parser.parse_args()
    inventory(args.nse_csv, download=args.download)


def inventory(nse_csv, *, download=None):
    """With no acquisition option, require complete local inputs without writing raw files."""
    with (DATA / "universe.csv").open(encoding="utf-8-sig", newline="") as file:
        universe = list(csv.DictReader(file))
    for field in ("ticker", "cutoff_isin"):
        values = {row[field] for row in universe}
        if len(universe) != 60 or len(values) != 60 or not all(values):
            raise ValueError(f"Expected 60 distinct {field} values")
    if download is None:
        verify_local(ROOT)
    else:
        acquire(ROOT, download)
    history = pq.read_table(ROOT / "symbol_history/nse.parquet").to_pylist()
    actions = []
    for year in range(2020, 2027):
        actions.extend(pq.read_table(ROOT / f"actions/nse_{year}.parquet").to_pylist())
    rows, symbols = candidates(universe, history, actions)
    if not rows:
        raise ValueError("No action candidates found")
    print("Candidates:", len(rows), dict(Counter(row["match"] for row in rows)))
    print("ISIN differs from snapshot:", sum(row["isin_differs"] for row in rows))
    print("Outside alias period:", sum(row["outside_alias_period"] for row in rows))
    print("Provider labels:", dict(Counter(row["type"] for row in rows)))
    matched_ids = set()
    for row in rows:
        matched_ids.update(row["snapshot_isins"].split())
    missing = [row["ticker"] for row in universe if row["cutoff_isin"] not in matched_ids]
    print("No candidate found:", sorted(missing))
    if nse_csv:
        content = nse_csv.read_bytes()
        matched, only_provider, only_nse = compare_csv_bytes(content, rows, symbols)
        print("NSE CSV SHA-256:", hashlib.sha256(content).hexdigest())
        print("Matched:", matched.total(), "TejHQ only:", only_provider.total(),
              "NSE only:", only_nse.total())
        if not matched or only_provider or only_nse:
            raise ValueError("Review the overlapping action records before replacing the inventory")
    else:
        print("NSE CSV comparison skipped")
    write_csv(DATA / "processed" / "action_candidates.csv", rows)


if __name__ == "__main__":
    main()
