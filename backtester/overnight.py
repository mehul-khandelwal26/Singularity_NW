"""Economic valuation of a fixed basket, separate from verified cash and trading."""
import csv
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Context, Decimal as D, localcontext
from fractions import Fraction
from io import StringIO
from statistics import mean

from data import actions, dataset, hybrid, portfolio_events, security_history
from data.portfolio_terms import SCHEMES
from data.snapshot import publication, verified
from . import bse
from .hold import write_table
from .portfolio import amount, precision

# See SETTLEMENTS.md. These are economic estimates, never broker confirmations.
with localcontext(Context(prec=28)):
    TATA = {"plantation_transfer": D("52.395") * 22, "coffee_merger": D("20.812") * 55}
    NETWORK = D("18985671") / 254110
ZERO = D(0)


@precision()
def fraction_rate(origin, leg, day, bars):
    """Freeze a fractional receivable only once the relevant period has passed."""
    if origin == "TATACOFFEE" and day >= date(2024, 3, 13):
        return TATA[leg], "issuer unit rate"
    if origin == "TV18BRDCST" and day >= date(2024, 12, 20):
        return NETWORK, "pooled distribution average"
    if origin == "MINDTREE" and day >= date(2022, 12, 31):
        closes = [amount(bar["close"]) for d, bar in bars.items()
                  if date(2022, 12, 5) <= d <= date(2022, 12, 31)]
        if not closes:
            raise ValueError("Missing LTIM sale-month quotes")
        return mean(closes), "December close average estimate"
    return None, "floating fraction"


@precision(128, exact=True)
def supplementary_income(events):
    """Use the checked NSE export for recipients outside the frozen universe."""
    payouts = defaultdict(dict)
    seen = set()
    for day, items in events.items():
        for ticker, kind, value, source in items:
            if ticker == "LTI" and kind == "dividend":
                if not isinstance(source, str) or not source.strip() or source in seen:
                    raise ValueError(f"Repeated event or missing dividend source {source}")
                seen.add(source)
                payouts[day]["LTI"] = payouts[day].get("LTI", ZERO) + amount(value)
    data = verified(actions.NSE, 836111, actions.NSE_SHA256)
    names = {leg.ticker for scheme in SCHEMES if scheme.origin in
             ("RELIANCE", "TATACOFFEE", "TV18BRDCST", "TATAMOTORS", "VEDL")
             for leg in scheme.legs}
    with StringIO(data.decode("utf-8-sig"), newline="") as stream:
        for row in csv.DictReader(stream):
            ticker = row["SYMBOL"]
            if ticker not in names:
                continue
            purpose = row["PURPOSE"].strip()
            if ticker == "TATACONSUM" and purpose.startswith("Rights 1:26 "):
                continue  # One resulting whole share gives zero basic whole rights.
            match = re.fullmatch(r"(?:Interim )?Dividend - (?:Rs|Re) ([0-9.]+) Per Share", purpose)
            day = datetime.strptime(row["EX-DATE"], "%d-%b-%Y").date()
            if not match or row["SERIES"] != "EQ" or ticker in payouts[day]:
                raise ValueError(f"Review recipient notice for {ticker} on {day}")
            payouts[day][ticker] = amount(match[1])
    return payouts


def supporting_prices():
    """Bind live supplier manifests to the versions recorded during cleaning."""
    _, _, _, audit = dataset.sources()
    pins = dataset.read_json(audit / "corporate_actions_summary.json")
    days = hybrid.extension_days(portfolio_events.END)
    archives = hybrid.extension_archives(actions.RAW, days)
    if {str(d): digest for d, (_, digest) in archives.items()} != pins["nse_archive_sha256"]:
        raise ValueError("Supporting NSE archives differ from the audited publication")
    return portfolio_events.market_rows(archives=archives, price_hashes=pins["price_sha256"])


def get_legs(claims):
    definitions = {(s.event_id, leg.leg_id): (s, leg) for s in SCHEMES for leg in s.legs}
    result = []
    seen = set()
    for claim in claims:
        key = claim["event"], claim["leg"]
        scheme, leg = definitions[key]
        if (key in seen or leg.isin != claim["isin"] or scheme.origin != claim["ticker"]
                or claim["boundary"] != (scheme.ex or scheme.suspension)
                or int(claim["whole"]) < 0 or not 0 <= Fraction(claim["fraction"]) < 1):
            raise ValueError(f"Duplicate or incorrect leg {key}")
        seen.add(key)
        result.append((date.fromisoformat(claim["boundary"]), scheme, leg,
                       int(claim["whole"]), Fraction(claim["fraction"])))
    for scheme in SCHEMES:
        if any(event == scheme.event_id for event, _ in seen):
            if any((scheme.event_id, leg.leg_id) not in seen for leg in scheme.legs):
                raise ValueError(f"Incomplete distribution for {scheme.origin}")
    return result


@precision()
def _fraction_value(rate, fraction):
    return rate * fraction.numerator / fraction.denominator


@precision(128)
def value_claims(days, legs, markets, payouts, folder):
    """Mark whole claims by ISIN. Treat an unlisted distribution as one bundle."""
    daily = defaultdict(lambda: [ZERO, ZERO, ZERO, ZERO])
    rows, final, income_rows = [], [], []
    income = ZERO
    for day in days:
        bundled = set()
        for start, scheme, leg, whole, fraction in legs:
            if day < start:
                continue
            origin, key = scheme.origin, scheme.event_id
            bars = markets[leg.isin]
            bar = bars.get(day)
            if scheme.category == "demerger" and day < date.fromisoformat(leg.listing):
                if key in bundled:
                    continue
                if any(x.listing != leg.listing or x.ratio != "1:1" for x in scheme.legs):
                    raise ValueError("Different listing dates or ratios require review")
                bundled.add(key)
                parent = markets[scheme.isin]
                previous = max(d for d in parent if d < start)
                gap = amount(parent[previous]["close"]) - amount(parent[start]["open"])
                if gap <= 0:
                    raise ValueError("No positive discovery proxy")
                daily[day][2] += whole * gap
                rows.append((day, origin, key, "bundle", "", whole, "", gap, whole*gap,
                             ZERO, "prelisting group estimate"))
                continue
            if not bar or bar["series"] not in ("EQ", "BE") or bar["volume"] <= 0:
                raise ValueError(f"No recipient quote for {leg.ticker} on {day}")
            expected, isin, _ = security_history.expected(leg.ticker, leg.isin, day)
            if (bar["symbol"], bar["isin"]) != (expected, isin):
                raise ValueError(f"Recipient identity mismatch for {leg.ticker} on {day}")
            price = amount(bar["close"])
            rate, method = (fraction_rate(origin, leg.leg_id, day, bars)
                            if fraction else (None, "whole only"))
            proceeds = _fraction_value(price if rate is None else rate, fraction)
            units_value = price * whole
            daily[day][0] += units_value
            daily[day][1] += proceeds
            payments = payouts.get(day, {})
            if leg.ticker in payments and whole and day > start:
                dividend = amount(payments[leg.ticker])
                income += whole * dividend
                income_rows.append((day, origin, leg.isin, whole, dividend, whole*dividend))
            rows.append((day, origin, key, leg.leg_id, leg.isin, whole, fraction, price,
                         units_value, proceeds, method))
            if day == days[-1]:
                final.append(rows[-1])
        daily[day][3] = income
    header = "date origin event leg isin whole fraction close whole_value fraction_value method"
    write_table(folder / "claim_marks.csv", header, rows)
    write_table(folder / "ending_claims.csv", header, final)
    write_table(folder / "recipient_income.csv", "date origin isin units dividend amount", income_rows)
    return daily


def mark_origin(row, day, previous, other):
    ticker = row["ticker"]
    if row["series"] in ("EQ", "BE"):
        price, source = amount(row["close"]), "NSE " + row["series"]
    elif row["series"]:
        raise ValueError(f"Unexpected series for {ticker}")
    elif ticker == "SPICEJET" and day in other:
        price, source = amount(other[day]), "BSE"
    elif (((ticker == "SPICEJET" and (date(2023, 5, 2) <= day < date(2024, 7, 8)
                                    or day >= date(2026, 12, 10)))
           or (ticker == "IBREALEST" and date(2026, 4, 10) <= day < date(2026, 5, 6)))
          and ticker in previous
          and previous[ticker][0] < day):
        when, price, source = previous[ticker]
        return price, "carried " + source, when
    else:
        raise ValueError(f"Unexplained missing mark for {ticker} on {day}")
    previous[ticker] = day, price, source
    return price, source, day


@precision(128)
@publication()
def resolve(folder, events, initial):
    """Overlay marks on the strict audit. Keep its blanks for reconciliation."""
    strict = actions.read(folder / "equity.csv")
    days = [date.fromisoformat(r["date"]) for r in strict]
    legs = get_legs(actions.read(folder / "claims.csv"))
    values = value_claims(days, legs, supporting_prices(),
                          supplementary_income(events), folder)
    other = bse.prices()
    previous, counts = {}, Counter()
    frozen, stale = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    gap_rows = []
    for row in actions.read(folder / "marks.csv"):
        day = date.fromisoformat(row["date"])
        price, source, when = mark_origin(row, day, previous, other)
        value = int(row["units"]) * price
        frozen[day] += value
        if source != "NSE EQ":
            counts[source] += 1
            gap_rows.append((day, row["ticker"], row["units"], source, when, price, value))
        if when != day:
            stale[day] += value
    write_table(folder / "gap_marks.csv", "date ticker units source price_date close value", gap_rows)
    peak = previous_equity = D(initial)
    drawdown = ZERO
    daily = []
    for day, row in zip(days, strict, strict=True):
        whole, fractions, pending, income = values[day]
        cash, dividends = D(row["cash"]), D(row["accrued_dividends"])
        equity = cash + frozen[day] + dividends + whole + fractions + pending + income
        if row["equity"] and equity != D(row["equity"]):
            raise ValueError(f"Strict valuation mismatch on {day}")
        peak = max(peak, equity)
        fall = (peak - equity) / peak
        drawdown = max(drawdown, fall)
        daily.append((day, cash, frozen[day], dividends, whole, fractions, pending, income,
                      stale[day], equity, (equity - previous_equity) / previous_equity, fall))
        previous_equity = equity
    write_table(folder / "modeled_equity.csv",
                "date cash originals dividends whole fractions prelisting income stale_in_originals "
                "equity daily_return drawdown", daily)
    return dict(basis="modeled economic value, not confirmed settlement",
                sessions=len(days), final=equity, total_return=(equity - D(initial)) / D(initial),
                max_drawdown=drawdown, recipient_income=income, fractions=fractions,
                ending_excluding_fractions_and_stale=equity-fractions-stale[day],
                ending_whole_value=whole, stale_at_end=stale[day], gap_marks=dict(counts),
                claims=len(legs), pending_group_value=pending)
