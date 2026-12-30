"""Closed study format v2. JSON counts are integers, money and ratios are strings."""
import csv
import json
import re
from decimal import Decimal
from io import BytesIO, TextIOWrapper

from data.snapshot import content

SCENARIOS = {
    "intraday": (".001", "0"), "intraday_baseline": (".001", "0"),
    "no_fee": ("0", "0"), "double_fee": (".002", "0"),
    "slippage_5bps": (".001", ".0005"),
}
BASKETS = ("hold_all", "hold_infy", "share_changes")
STRATEGY = {
    "trades": "date ticker signed_shares price fee session",
    "rejected": "date ticker signed_shares reason",
    "periods": "period first last sessions initial final return",
    "equity": "date cash equity realized unrealized fees daily_return drawdown weight_turnover",
}
BASKET = {
    "entries": "date ticker shares price fee",
    "marks": "date ticker units series close",
    "events": "boundary ticker type source before after gross_dividend",
    "claims": "boundary ticker event leg isin whole fraction policy",
    "gaps": "date ticker reason",
    "equity": "date cash accrued_dividends claims missing equity",
}
CLAIM = "date origin event leg isin whole fraction close whole_value fraction_value method"
MODEL = {
    "claim_marks": CLAIM, "ending_claims": CLAIM,
    "recipient_income": "date origin isin units dividend amount",
    "gap_marks": "date ticker units source price_date close value",
    "modeled_equity": ("date cash originals dividends whole fractions prelisting income "
                       "stale_in_originals equity daily_return drawdown"),
}
HEADERS = {"signals.csv": "decision_date execution_date ticker target",
           "overnight_infy/income.csv": "date price_equity dividend accrued gross_equity"}
for group in (*SCENARIOS, "overnight_infy", *BASKETS):
    tables = BASKET if group in BASKETS else STRATEGY
    if group == "hold_all":
        tables = tables | MODEL
    HEADERS.update({f"{group}/{name}.csv": fields for name, fields in tables.items()})


def inventory(folder):
    expected = (set(HEADERS) | {"summary.json", "equity.svg"}
                | set(SCENARIOS) | {"overnight_infy"} | set(BASKETS))
    found = {p.relative_to(folder).as_posix() for p in folder.rglob("*")}
    if found != expected:
        raise ValueError(f"Missing {sorted(expected-found)}, unexpected {sorted(found-expected)}")
    for name in expected:
        path = folder / name
        if path.is_symlink() or path.is_file() != ("." in name):
            raise ValueError(f"Invalid study path {name}")
    for name, fields in HEADERS.items():
        with TextIOWrapper(BytesIO(content(folder / name)), encoding="utf-8-sig", newline="") as stream:
            if next(csv.reader(stream, strict=True), None) != fields.split():
                raise ValueError(f"Incorrect columns in {name}")


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate summary key")
    return obj


def invalid(value):
    raise ValueError(f"Unexpected JSON number {value}")


def fields(obj, names, label):
    if type(obj) is not dict or obj.keys() != set(names):
        raise ValueError(f"Incorrect fields in {label}, expected {sorted(names)}")


def decimal_string(value):
    return (isinstance(value, str) and len(value) <= 160
            and re.fullmatch(r"-?(?:[0-9]+(?:[.][0-9]+)?|[.][0-9]+)(?:E[+-]?[0-9]+)?", value)
            and Decimal(value).is_finite())


def summary(path):
    data = json.loads(path.read_bytes(), object_pairs_hook=unique,
                      parse_constant=invalid, parse_float=invalid)
    counts = "schema sessions symbols cash shares unavailable".split()
    fields(data, [*counts, "first", "last", *SCENARIOS, "overnight_infy",
                  *BASKETS, "overnight_all"], "summary")
    if any(type(data[k]) is not int for k in counts) or data["schema"] != 2:
        raise ValueError("Invalid study parameters or schema version")
    for name in (*SCENARIOS, "overnight_infy", *BASKETS, "overnight_all"):
        obj = data[name]
        if name in BASKETS:
            counts = "events claims missing_marks unvalued_days"
            values = "initial final dividends fees"
        elif name == "overnight_all":
            counts = "sessions claims"
            values = ("final total_return max_drawdown recipient_income fractions "
                      "ending_excluding_fractions_and_stale ending_whole_value stale_at_end "
                      "pending_group_value basis gap_marks")
        else:
            counts = "closed_trades fills rejected tickers_filled"
            values = ("total_return max_drawdown fees daily_volatility daily_sharpe "
                      "daily_sharpe_low95 daily_sharpe_high95 mean_weight_turnover turnover win_rate cagr final")
            if name == "overnight_infy":
                values += " dividends gross_final"
        fields(obj, (counts + " " + values).split(), name)
        for k in counts.split():
            if type(obj[k]) is not int:
                raise ValueError(f"Invalid count {name}.{k}")
        for k in values.split():
            if k == "gap_marks":
                if type(obj[k]) is not dict or any(type(n) is not int for n in obj[k].values()):
                    raise ValueError("Invalid gap counts")
            elif obj[k] is None and k not in ("final", "win_rate", "daily_sharpe", "cagr", "daily_volatility",
                                             "daily_sharpe_low95", "daily_sharpe_high95"):
                raise ValueError(f"Unexpected null {name}.{k}")
            elif k != "basis" and obj[k] is not None and not decimal_string(obj[k]):
                raise ValueError(f"Invalid decimal {name}.{k}")
    return data
