"""Pinned BSE closes for marking SpiceJet after NSE withdrawal."""
import csv
import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO, StringIO

import pyarrow.parquet as pq
import requests

from data.action_sources import verify
from data.snapshot import verified
from data.tejhq import ROOT

REVISION = "8fe79fc663f3a195573417f6c3cd66fe5e1795fb"
FOLDER = ROOT.parent / "overnight" / REVISION
FILES = {
    2024: (7214107, "249ab6d7c1d121b5c5266e7ca84692ef3c06a71437844bb36002913de6b0539a"),
    2025: (15014852, "a86430b202fcc07a25f69cbcddf405c068a3ad3948334e8568937efac4f2b222"),
    2026: (13542711, "e463a5619e8e6ea3400244d16dec6ef8f1d75f2c85ac455424e83606f50010db"),
}


def acquire():
    FOLDER.mkdir(parents=True, exist_ok=True)
    for year, (size, digest) in FILES.items():
        path = FOLDER / f"bse_{year}.parquet"
        url = (f"https://huggingface.co/datasets/tejhq/indian-markets/resolve/{REVISION}/"
               f"bse/year%3D{year}/{path.name}")
        if not path.exists():
            for suffix in ("?download=true", "", "?download=1"):
                response = requests.get(url + suffix, timeout=(15, 90))
                if response.status_code < 500:
                    break
            if not response.ok:
                raise ValueError(f"TejHQ returned {response.status_code} for {year}")
            content = response.content
            if len(content) != size or hashlib.sha256(content).hexdigest() != digest:
                raise ValueError(f"Invalid download for {year}")
            with path.open("xb") as stream:
                stream.write(content)
            info = dict(url=url, revision=REVISION, sha256=digest,
                        retrieved=datetime.now(timezone.utc).isoformat())
            path.with_suffix(".json").write_text(json.dumps(info, indent=2), encoding="utf8")
        verify(path, size, digest)
        print(year, "verified")


def prices():
    """Only same-ISIN, positive-volume BSE trades qualify as fresh marks."""
    result = {}
    for year, (size, digest) in FILES.items():
        path = FOLDER / f"bse_{year}.parquet"
        if not path.exists():
            raise FileNotFoundError("Run python -m backtester.bse before the study")
        data = verified(path, size, digest)
        rows = pq.read_table(BytesIO(data), filters=[("isin", "=", "INE285B01017")])
        for row in rows.to_pylist():
            day = row["date"]
            if day.year != year or row["symbol"] != "SPICEJET" or day in result:
                raise ValueError("Invalid SpiceJet history")
            if row["volume"] > 0:
                result[day] = Decimal(str(row["close"]))
    tail = FOLDER.parent / "500285.csv"
    if not tail.exists():
        raise FileNotFoundError("Missing local 500285.csv. See backtester/SETTLEMENTS.md")
    data = verified(tail, 540,
            "42f93833924d0a83736d2683a8d97ad35bbf9f3d4f9f2b76e416e6b8347f89e5")
    with StringIO(data.decode("utf8"), newline="") as stream:
        for row in csv.DictReader(stream):
            day = date.fromisoformat(row["date"])
            if day in result:
                raise ValueError("Overlapping BSE prices")
            result[day] = Decimal(row["close"])
    return result


if __name__ == "__main__":
    acquire()
