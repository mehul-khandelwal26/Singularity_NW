"""Check the serialized research series directly against source rows and terms."""
import csv
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, localcontext, ROUND_HALF_EVEN
from fractions import Fraction

import pyarrow.parquet as pq

from . import actions, hybrid, tejhq
from .share_basis import PendingAdjustment

FIELDS = ("open", "high", "low", "close")
COMPARISON = ("company", "category", "ex_date", "factor", "previous_date", "raw_close",
              "adjusted_close", "ex_close", "raw_volume", "adjusted_volume",
              "movement_percent", "result")


def require(condition, context):
    if not condition:
        raise ValueError(f"Adjustment verification failed: {context}")


def reference_terms(source, cutoff):
    terms = defaultdict(list)
    for event in actions.read(source / "corporate_actions_normalized.csv"):
        day = date.fromisoformat(event["ex_date"])
        if day > cutoff or event["status"] != "ready":
            continue
        if event["category"] == "bonus":
            if event["ratio_num"] and event["ratio_den"]:
                extra = int(event["ratio_num"])
                held = int(event["ratio_den"])
            else:
                extra, held = map(int, event["ratio"].split(":"))
            factor = Fraction(held + extra, held)
        else:
            require(event["category"] in ("split", "reverse_split"), event)
            old = event["face_value_from"] or event["old_face"]
            new = event["face_value_to"] or event["new_face"]
            factor = Fraction(old) / Fraction(new)
        require(factor == Fraction(event["factor"]) and event["eligible"] == "True", event)
        terms[event["security_id"]].append((day, factor, event))
    for values in terms.values():
        values.sort(key=lambda item: item[0])
    return terms


def original_rows(intervals, days):
    symbols = sorted({r["expected_symbol"] for r in intervals})
    raw = {}
    for year in range(days[0].year, days[-1].year + 1):
        path = tejhq.ROOT / f"nse_{year}.parquet"
        table = pq.read_table(path, columns=list(tejhq.COLUMNS),
                              filters=[("symbol", "in", symbols), ("date", ">=", days[0]),
                                       ("date", "<=", min(days[-1], tejhq.COVERAGE_END))])
        for row in table.to_pylist():
            key = row["symbol"], row["date"]
            require(key not in raw, key)
            raw[key] = row
    for row in hybrid.extension_rows(set(symbols), set(), days[-1]):
        key = row["symbol"], row["date"]
        require(key not in raw, key)
        raw[key] = row
    return raw


def price(value, factor):
    exact = Fraction(str(value)) / factor
    with localcontext() as context:
        context.prec = 70
        result = Decimal(exact.numerator) / exact.denominator
        return result.quantize(Decimal("1e-18"), rounding=ROUND_HALF_EVEN)


def check_bar(row, raw, terms, book):
    day = raw["date"]
    key = row["security_id"]
    require(all(row[name] == value for name, value in raw.items()), (key, day, "raw"))
    require(row["basis"] == book.cutoff, "basis")
    require(book.factor(key, day, as_of=day) == 1, "future factor")
    if raw["series"] != "EQ":
        require(not row["eligible"] and row["factor"] is None and not row["references"],
                "non-EQ factor")
        for field in (*FIELDS, "volume"):
            require(row["adjusted_" + field] is None, "non-EQ adjustment")
        return "excluded"
    factor = Fraction(1)
    sources = []
    for ex, multiplier, event in terms:
        if ex > day:
            factor *= multiplier
            sources.append(event["source_id"])
    require(row["eligible"] and row["factor"] == str(factor), (key, day, "factor"))
    require(row["references"] == "|".join(sources), "event references")
    require(row["adjusted_volume"] == str(raw["volume"] * factor), (key, day, "volume"))
    for field in FIELDS:
        require(row["adjusted_" + field] == price(raw[field], factor), (key, day, field))
    return "adjusted" if factor != 1 else "unchanged_eq"


def check_pending(book, key, prior, ex, basis):
    try:
        book.factor(key, prior, as_of=basis)
    except PendingAdjustment:
        pass
    else:
        raise ValueError("Premature factor before confirmation")
    try:
        book.history(key, start=prior, as_of=basis)
    except PendingAdjustment:
        pass
    else:
        raise ValueError("Premature history before confirmation")
    bars = book.history(key, start=ex, as_of=basis)
    require((ex, "pending share change") in bars[0]["economic_boundaries"], "pending flag")


def compare_boundaries(folder, terms, rows, days, book):
    comparisons = []
    for key, events in terms.items():
        for ex, factor, event in events:
            index = days.index(ex)
            require(index > 0, "no prior session")
            prior = days[index - 1]
            previous = rows[key, prior]
            current = rows[key, ex]
            require(previous["eligible"] and current["eligible"], "missing EQ evidence")
            # Use ex-date units for both sides even if another action follows.
            adjusted = price(previous["close"], factor)
            movement = (Decimal(str(current["close"])) / adjusted - 1) * 100
            if index + 1 < len(days):
                require(str(days[index + 1]) == event["confirmation_session"], "confirmation session")
            for basis in days[index - 1:index + 2]:
                if basis == ex and (event.get("announcement") or "") < str(basis):
                    check_pending(book, key, prior, ex, basis)
                    continue
                history = book.history(key, as_of=basis)
                require(history[-1]["date"] == basis, "as-of session")
                for bar in history:
                    expected = Fraction(1)
                    for day, multiplier, change in events:
                        if (change.get("announcement") or "") >= str(basis):
                            continue
                        if bar["date"] < day <= basis:
                            expected *= multiplier
                    raw = rows[key, bar["date"]]
                    require(bar["date"] <= basis and bar["factor"] == expected, "as-of factor")
                    require(bar["volume"] == raw["volume"] * expected, "as-of volume")
                    for field in FIELDS:
                        require(bar[field] == price(raw[field], expected), "as-of " + field)
            comparisons.append((event["frozen"], event["category"], ex, str(factor), prior,
                                previous["close"], adjusted, current["close"], previous["volume"],
                                str(previous["volume"] * factor), round(movement, 6), "verified"))
    with (folder / "boundary_checks.csv").open("w", newline="", encoding="utf8") as stream:
        writer = csv.writer(stream)
        writer.writerow(COMPARISON)
        writer.writerows(sorted(comparisons, key=lambda r: (r[2], r[0])))


def verify(folder, source, days, book):
    terms = reference_terms(source, book.cutoff)
    intervals = actions.read(source / "historical_identity_map.csv")
    originals = original_rows(intervals, days)
    rows = {}
    for row in pq.read_table(folder / "adjusted_observations.parquet").to_pylist():
        key = row["security_id"], row["date"]
        require(key not in rows, key)
        rows[key] = row
    gaps = {}
    for gap in actions.read(folder / "missing_sessions.csv"):
        key = gap["security_id"], date.fromisoformat(gap["date"])
        require(key not in gaps and key not in rows, key)
        gaps[key] = gap
    counts = Counter(adjusted=0, unchanged_eq=0, excluded=0)
    for interval in intervals:
        first = date.fromisoformat(interval["first"])
        last = date.fromisoformat(interval["last"])
        security = interval["security_id"]
        for day in days:
            if not first <= day <= last:
                continue
            key = security, day
            raw = originals.get((interval["expected_symbol"], day))
            if interval["status"] != "confirmed":
                gap = gaps.pop(key)
                for field in ("frozen", "reason", "status"):
                    require(gap[field] == interval[field], (key, field))
                if gap["reason"] == "no trading observation":
                    require(raw is None, key)
                continue
            require(raw and raw["isin"] == interval["expected_isin"], key)
            require(rows[key]["frozen"] == interval["frozen"], key)
            outcome = check_bar(rows[key], raw, terms[security], book)
            counts[outcome] += 1
    require(not gaps and len(rows) == sum(counts.values()), "unexpected observations")
    compare_boundaries(folder, terms, rows, days, book)
    return counts
