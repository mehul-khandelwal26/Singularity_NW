"""Retrospective accounting for a fixed first-open basket. Never used for signals."""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from data import actions, dataset, portfolio_events, snapshot
from data.cleaning import EVALUATION
from data.entitlements import Scheme, entitlements, validate as validate_schemes
from data.portfolio_terms import SCHEMES
from data.share_basis import AUTOMATIC, verified_factor
from .portfolio import Portfolio, amount, check_share_factor, precision
from .quotes import checked_sessions, daily_bar, permitted
from .tables import write_table


_SCHEMES_BY_ID = {item.event_id: item for item in SCHEMES}


@snapshot.publication()
def catalogue():
    _, _, summary, audit = dataset.sources()
    folder, _ = dataset.checked(portfolio_events.OUTPUT, summary["inputs"]["portfolio"],
                                ("portfolio_events.csv",))
    events = defaultdict(list)
    seen = set()
    for row in actions.read(audit / "corporate_actions_normalized.csv"):
        kind = row["category"]
        if kind != "dividend" and kind not in AUTOMATIC:
            continue
        key = row["source_id"], row["component"]
        if key in seen or row["identity"] != "resolved":
            raise ValueError(f"Duplicate or unresolved component {key}")
        seen.add(key)
        value = amount(row["cash"]) if kind == "dividend" else verified_factor(row)
        events[date.fromisoformat(row["ex_date"])].append(
            (row["frozen"], kind, value, "/".join(key)))
    for row in actions.read(folder / "portfolio_events.csv"):
        if row["frozen"] == "True":
            scheme = _SCHEMES_BY_ID[row["event_id"]]
            events[date.fromisoformat(row["boundary"])].append(
                (row["ticker"], scheme.category, scheme, scheme.event_id))
    # The raw cash field alone cannot tell us whether it is quoted per
    # original or resulting unit. Require review before normalizing a collision.
    for day, items in events.items():
        dividends = {s for s, kind, _, _ in items if kind == "dividend"}
        changes = {s for s, kind, _, _ in items if kind != "dividend"}
        if dividends & changes:
            raise ValueError(f"Review dividend basis on {day} for {sorted(dividends & changes)}")
    return events


def validate_boundaries(events, days=None, *, symbols=()):
    """Freeze one-shot inputs once. All consumers must use the returned catalogue."""
    sessions = set(days) if days is not None else None
    known = set(symbols)
    folded = {s.casefold() for s in known}
    checked = {}
    seen = set()
    schemes = []
    for day, terms in events.items():
        if type(day) is not date:
            raise ValueError("Invalid event date")
        items = []
        for ticker, kind, value, source in terms:
            if (not isinstance(ticker, str) or not ticker or ticker != ticker.strip()
                    or (ticker not in known and ticker.casefold() in folded)):
                raise ValueError("Invalid event ticker")
            if (not isinstance(source, str) or not source or source != source.strip()
                    or source in seen):
                raise ValueError(f"Repeated event or invalid source {source}")
            seen.add(source)
            if kind == "dividend":
                value = amount(value)
            elif kind in AUTOMATIC:
                check_share_factor(value)
            else:
                if (not isinstance(value, Scheme) or ticker != value.origin
                        or kind != value.category or source != value.event_id
                        or day.isoformat() != (value.ex or value.suspension or value.record)):
                    raise ValueError(f"Wrong scheme on {day} for {ticker}")
                # An event ID omits the ratios, destinations and settlement terms.
                # Compare the complete frozen record, including each legal leg.
                if value != _SCHEMES_BY_ID.get(source):
                    raise ValueError(f"Unrecognized or altered scheme terms for {source}")
                schemes.append(value)
            if source in _SCHEMES_BY_ID and not isinstance(value, Scheme):
                raise ValueError(f"Wrong scheme on {day} for {ticker}")
            items.append((ticker, kind, value, source))
        if sessions is not None and days[0] <= day <= days[-1] and items and day not in sessions:
            raise ValueError(f"Non-session trading boundary {day}")
        checked[day] = tuple(items)
    validate_schemes(schemes)
    return checked


@precision(128, exact=True)
def hold(market, symbols, start, end, events, folder, *, cash=1000000, shares=5,
         fee_rate="0.001"):
    """Normalized cash terms are per pre-boundary share. Unpriced claims leave NAV blank."""
    symbols = tuple(symbols)
    if (start < EVALUATION or not symbols or len(symbols) != len(set(symbols))
            or type(shares) is not int or shares <= 0):
        raise ValueError("Invalid basket or evaluation period")
    days = checked_sessions(market, start, end)
    if not days:
        raise ValueError("No sessions")
    events = validate_boundaries(events, days, symbols=market.universe)
    account = Portfolio(cash, fee_rate)
    original = account.cash
    entries, journal, claims, daily, gaps = [], [], [], [], []
    marks = []
    dividends = Decimal(0)
    retired = set()
    boundaries = iter(sorted(d for d in events if days[0] < d <= days[-1]))
    boundary = next(boundaries, None)
    for day in days:
        while boundary is not None and boundary <= day:
            # Book every cash term on the same pre-action holding before
            # changing units or retiring a predecessor, regardless of file order.
            items = events[boundary]
            changed = set()
            for ticker, kind, _, _ in items:
                if kind != "dividend" and ticker in symbols and ticker not in retired:
                    if ticker in changed:
                        raise ValueError(f"Review same-day entitlement basis for {ticker} on {boundary}")
                    changed.add(ticker)
            for ticker, kind, terms, source in sorted(items, key=lambda item: item[1] != "dividend"):
                units = account.quantity(ticker)
                if not units or ticker in retired:
                    continue
                credit = Decimal(0)
                if kind == "dividend":
                    credit = units * amount(terms)
                    dividends += credit
                elif kind in AUTOMATIC:
                    account.change_units(ticker, terms)
                else:
                    for leg in entitlements(terms, units):
                        claims.append((boundary, ticker, source, leg["leg_id"], leg["target"],
                                       leg["whole"], leg["remainder"], leg["fraction_policy"]))
                    if kind in ("merger", "conversion", "restructuring"):
                        retired.add(ticker)
                journal.append((boundary, ticker, kind, source, units,
                                0 if ticker in retired else account.quantity(ticker), credit))
            boundary = next(boundaries, None)

        marked = account.cash + dividends
        missing = []
        for ticker in symbols:
            if ticker in retired:
                continue
            bar = daily_bar(market, ticker, day)
            marks.append((day, ticker, shares if day == days[0] else account.quantity(ticker),
                          bar["series"] if bar else "", bar["close"] if bar else ""))
            if not bar or bar["series"] != "EQ":
                if day == days[0]:
                    raise ValueError(f"No initial EQ price for {ticker}")
                missing.append(ticker)
                gaps.append((day, ticker, "missing" if not bar else bar["series"]))
                continue
            if day == days[0]:
                if not permitted(market, ticker, day) or bar["volume"] < shares:
                    raise ValueError(f"Blocked initial order for {ticker}")
                price = amount(bar["open"])
                fee = account.trade(ticker, shares, price)
                entries.append((day, ticker, shares, price, fee))
                marked -= shares * price + fee
            marked += account.quantity(ticker) * amount(bar["close"])
        equity = None if missing or claims else marked
        daily.append((day, account.cash, dividends, len(claims), len(missing), equity))
    folder.mkdir(parents=True, exist_ok=True)
    write_table(folder / "entries.csv", "date ticker shares price fee", entries)
    write_table(folder / "marks.csv", "date ticker units series close", marks)
    write_table(folder / "events.csv", "boundary ticker type source before after gross_dividend", journal)
    write_table(folder / "claims.csv", "boundary ticker event leg isin whole fraction policy", claims)
    write_table(folder / "gaps.csv", "date ticker reason", gaps)
    write_table(folder / "equity.csv", "date cash accrued_dividends claims missing equity", daily)
    return dict(initial=original, final=equity, dividends=dividends, fees=account.fees,
                events=len(journal), claims=len(claims), missing_marks=len(gaps),
                unvalued_days=sum(row[-1] is None for row in daily))
