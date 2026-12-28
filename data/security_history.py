"""Retrospective identity audit. Never use this table to choose constituents."""
from collections import defaultdict
from datetime import date

import pyarrow as pa
import pyarrow.compute as pc

from . import hybrid, identity, tejhq
from .bhavcopy.calendar import FIRST

# Restrict continuity to inspected paths. A successor is not a spelling.
RENAMES = {
    "TATAMOTORS": [("2025-10-24", "TMPV")],
    "LTI": [("2022-12-05", "LTIM"), ("2026-02-27", "LTM")],
    "MCDOWELL-N": [("2024-06-07", "UNITDSPR")],
    "PVR": [("2023-05-12", "PVRINOX")],
    "IBREALEST": [("2024-07-08", "EMBDL")],
}
# Ex-date, first expected trading observation, old and new identifiers.
SPLITS = {
    "JUBLFOOD": ("2022-04-19", "2022-04-20", "INE797F01012", "INE797F01020"),
    "COFORGE": ("2025-06-04", "2025-06-04", "INE591G01017", "INE591G01025"),
    "NAUKRI": ("2025-05-07", "2025-05-07", "INE663F01024", "INE663F01032"),
    "MAZDOCK": ("2024-12-27", "2024-12-27", "INE249Z01012", "INE249Z01020"),
}
change = identity.CHANGES["IRCTC"]
SPLITS["IRCTC"] = (str(change.effective), str(change.first_new_identity),
                   change.old_isin, change.new_isin)

CONTEXT = {
    "PVR": "INOX merger into PVR, continuing listed line",
    "LTI": "LTI surviving Mindtree merger, then renamed",
    "TATAMOTORS": "continuing passenger line after CV demerger",
    "MINDTREE": "absorbed by LTI, no successor splice",
    "TATACOFFEE": "Tata Consumer scheme, no successor splice",
    "TV18BRDCST": "Network18 merger, no successor splice",
}


def expected(ticker, anchor, day):
    symbol = ticker
    symbol_date = None
    for start, name in RENAMES.get(ticker, []):
        if str(day) >= start:
            symbol, symbol_date = name, start
    isin = anchor
    if ticker in SPLITS:
        _, transition, old, new = SPLITS[ticker]
        if anchor not in (old, new):
            raise ValueError(f"Unexpected frozen ISIN for {ticker}")
        isin = old if str(day) < transition else new
    return symbol, isin, symbol_date


def observations(symbols, isins, end, *, archives=None, price_hashes=None):
    entries = tejhq.load_manifest(tejhq.ROOT)
    for year in range(FIRST.year, end.year + 1):
        path = tejhq.ROOT / f"nse_{year}.parquet"
        if price_hashes is not None and entries[path.name]["sha256"] != price_hashes[path.name]:
            raise ValueError(f"Supporting price publication mismatch for {path.name}")
        table = tejhq.verified_table(path, entries[path.name], year, FIRST, min(end, tejhq.COVERAGE_END))
        # Keep both sides of possible ticker reuse and shared ISINs.
        mask = pc.or_(pc.is_in(table["symbol"], value_set=pa.array(sorted(symbols))),
                      pc.is_in(table["isin"], value_set=pa.array(sorted(isins))))
        yield from table.filter(mask).to_pylist()
    yield from hybrid.extension_rows(symbols, isins, end, archives=archives)


def build(universe, history, sessions, rows):
    by_name = defaultdict(list)
    by_id = defaultdict(list)
    for row in rows:
        by_name[row["symbol"], row["date"]].append(row)
        by_id[row["isin"], row["date"]].append(row)
    periods = defaultdict(list)
    for item in history:
        periods[item["isin"]].append(item)
    daily = {}
    intervals = []
    for ticker, anchor in sorted(universe.items()):
        last = None
        for day in sessions:
            symbol, isin, renamed = expected(ticker, anchor, day)
            records = by_name[symbol, day]
            valid = [p for p in periods[isin] if p["valid_from"] <= day <= p["valid_to"]]
            issue = ""
            if not records:
                issue = "no trading observation"
            elif len(records) != 1 or len(by_id[isin, day]) > 1:
                issue = "overlapping trading identities"
            elif records[0]["isin"] != isin:
                issue = "unexpected identifier or reused symbol"
            elif day > tejhq.COVERAGE_END:
                # The provider history ends in October. Require the dated
                # exchange row to match both parts of the reviewed identity.
                if valid and (len(valid) != 1 or valid[0]["symbol"] != symbol):
                    issue = "conflicting symbol history"
            elif len(valid) != 1 or valid[0]["symbol"] != symbol:
                issue = "ambiguous or absent symbol history"
            record = records[0] if len(records) == 1 else {}
            info = dict(frozen=ticker, security_id=anchor, expected_symbol=symbol, expected_isin=isin,
                        ticker=record.get("symbol"), isin=record.get("isin"),
                        series=record.get("series"), ticker_transition=renamed,
                        status="review" if issue else "confirmed",
                        reason=issue or "dated ISIN and symbol agree with trading row",
                        context=CONTEXT.get(ticker, ""), evidence="frozen universe + TejHQ prices/history")
            if day > tejhq.COVERAGE_END:
                info["evidence"] = "frozen universe + dated identity + NSE Bhavcopy"
            daily[ticker, day] = dict(info, close=record.get("close"))
            if info != last:
                intervals.append(dict(info, first=day, last=day, sessions=1))
                last = info
            else:
                intervals[-1]["last"] = day
                intervals[-1]["sessions"] += 1
    return daily, intervals
