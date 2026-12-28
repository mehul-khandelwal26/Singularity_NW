"""Offline portfolio event catalogue and dated, limited simulation queries."""
import hashlib
import json
from io import BytesIO
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pyarrow.parquet as pq

from . import actions, adjustments, security_history, snapshot, tejhq
from .bhavcopy.calendar import FIRST, calendar
from .entitlements import applicable, ratio_of, validate
from .portfolio_terms import CALL, SCHEMES

OUTPUT = actions.DATA / "processed" / "portfolio"
EVIDENCE = actions.DATA / "portfolio_evidence.csv"
END = adjustments.END


def evidence_index(as_of=None):
    sources = {}
    for row in actions.read(EVIDENCE):
        if as_of is not None:
            published = row["document_date"]
            if len(published) != 10 or published >= as_of.isoformat():
                continue
        if row["key"] in sources or not row["url"].startswith("https://"):
            raise ValueError("Duplicate or invalid evidence")
        sources[row["key"]] = row
    return sources


def events_as_of(as_of):
    """Return cumulative claims for eligible record holders, keyed by event ID."""
    if not FIRST <= as_of <= END:
        raise ValueError("Outside supported history")
    evidence = evidence_index(as_of)
    result = applicable(SCHEMES, evidence, as_of=as_of)
    if ("air_call" in evidence and evidence["air_call"]["document_date"] == CALL["notice"]
            and as_of > date.fromisoformat(CALL["notice"])):
        result.append(dict(event_id=CALL["isin"] + "/call/" + CALL["record"],
                           category="call notice", origin=CALL["isin"], record=CALL["record"],
                           amount=CALL["amount"], opens=CALL["opens"], closes=CALL["closes"]))
    return result


def checked_adjustments(audit):
    root = adjustments.OUTPUT
    pointer = json.loads((root / "current.json").read_text())
    hashes = pointer["hashes"]
    required = {"adjusted_observations.parquet", "adjustment_summary.json",
                "adjustment_factors.csv", "missing_sessions.csv"}
    if not required <= hashes.keys():
        raise ValueError("Incomplete adjustment snapshot")
    version = hashlib.sha256(json.dumps(hashes, sort_keys=True, indent=2).encode()).hexdigest()[:16]
    if version != pointer["version"]:
        raise ValueError("Invalid adjustment version")
    folder = root / version
    for name, digest in hashes.items():
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest:
            raise ValueError("Damaged adjustment snapshot")
    summary = json.loads((folder / "adjustment_summary.json").read_text())
    if summary["stage6b"] != audit or summary["basis"] != str(END):
        raise ValueError("Rebuild full-cutoff adjustments")
    return pointer, actions.read(folder / "adjustment_factors.csv")


def check_call(event):
    if event.legs[0].isin != CALL["isin"] or event.allotment >= CALL["notice"]:
        raise ValueError("Wrong partly paid line or call notice")
    dates = [date.fromisoformat(CALL[name]) for name in
             ("notice", "record", "opens", "closes", "conversion_approval")]
    if dates != sorted(dates) or CALL["suspension"] != CALL["record"]:
        raise ValueError("Inconsistent call timeline")


def verify_links(events, schemes, factors):
    approved = set()
    matched = {}
    for row in events:
        if row["eligible"] == "True":
            if row["category"] not in ("bonus", "split", "reverse_split"):
                raise ValueError("Portfolio action in share factors")
            approved.add((row["source_id"], row["component"], row["factor"], row["category"],
                          row["security_id"], row["ex_date"]))
        if row["status"] != "portfolio":
            continue
        key = row["frozen"]
        if key in matched:
            raise ValueError("Duplicate portfolio component")
        matched[key] = row
    actual = [(r["source_id"], r["component"], r["factor"], r["category"],
               r["security_id"], r["ex_date"]) for r in factors]
    if len(actual) != len(approved) or set(actual) != approved:
        raise ValueError("Share factors disagree")
    relationships = {r["predecessor"]: r for r in schemes}
    if len(relationships) != len(schemes):
        raise ValueError("Duplicate relationship")
    links = {}
    for event in SCHEMES:
        if event.origin in matched:
            row = matched.pop(event.origin)
            if (row["security_id"] != event.isin or row["ex_date"] != event.ex
                    or row["record_date"] != event.record or row["category"] != event.category
                    or row["effective"] != event.effective or row["identity"] != "resolved"):
                raise ValueError("Conflicting portfolio evidence")
            if event.rights:
                offer = event.rights
                check_call(event)
                if (row["ratio"] != event.legs[0].ratio or Decimal(row["premium"]) != offer.premium
                        or Decimal(row["subscription"]) != offer.face + offer.premium
                        or Decimal(row["application"]) != offer.application
                        or CALL["amount"] != offer.face + offer.premium - offer.application):
                    raise ValueError("Conflicting rights evidence")
            else:
                # The current notices express one common ratio across named outputs.
                names, ratio = row["entitlement"].rsplit(" ", 1)
                outputs = names.count(",") + names.count(" and ") + 1
                if outputs != len(event.legs) or any(leg.ratio != ratio for leg in event.legs):
                    raise ValueError("Review the demerger terms against the source notice")
            links[event.origin] = row["source_id"] + "/" + row["component"]
        elif event.origin in relationships:
            row = relationships.pop(event.origin)
            ratios = " + ".join(leg.ratio for leg in event.legs)
            if (row["eligible"] != "False" or row["successor"] != event.legs[0].ticker
                    or row["record_date"] not in ("", event.record)
                    or row["effective"] not in ("", event.effective)
                    or row["entitlement"] not in ("", ratios)):
                raise ValueError("Conflicting predecessor evidence")
            links[event.origin] = "scheme_relationships/" + event.origin
        elif event.category == "rights":
            links[event.origin] = successor_rights(event)
        elif event.category == "conversion":
            links[event.origin] = "issuer/" + event.terms_document
        else:
            raise ValueError("Missing audited event")
    if matched or relationships:
        raise ValueError("Unmapped audited portfolio event")
    return links


def successor_rights(event):
    path = actions.source.ROOT / ("actions/nse_" + event.ex[:4] + ".parquet")
    matches = []
    data = snapshot.verified(path, *actions.source.FILES[f"actions/{path.name}"])
    for number, row in enumerate(pq.read_table(BytesIO(data)).to_pylist(), 1):
        if row["isin"] == event.isin and str(row["ex_date"]) == event.ex and row["type"] == "rights":
            if (str(row["record_date"]) != event.record
                    or Fraction(row["ratio_num"], row["ratio_den"]) != ratio_of(event.legs[0])):
                raise ValueError("Conflicting successor rights")
            matches.append(f"TejHQ/{path.name}#{number}")
    if len(matches) != 1:
        raise ValueError("Expected one successor rights issue")
    return matches[0]


def market_rows(*, archives=None, price_hashes=None):
    symbols = set()
    ids = set()
    for event in SCHEMES:
        symbols.add(event.origin)
        ids.add(event.isin)
        for leg in event.legs:
            symbols.add(leg.ticker)
            ids.add(leg.isin)
        if event.rights:
            symbols.add(event.rights.ticker)
            ids.add(event.rights.isin)
    markets = defaultdict(dict)
    for row in security_history.observations(symbols, ids, END, archives=archives, price_hashes=price_hashes):
        if row["symbol"] in symbols and row["isin"] not in ids:
            raise ValueError("Unexpected supporting identifier")
        if row["isin"] not in ids:
            continue
        series = markets[row["isin"]]
        if row["date"] in series:
            raise ValueError("Ambiguous supporting observation")
        series[row["date"]] = row
    return markets


def coverage(isin, ticker, role, start, stop, markets, sessions, frozen):
    expected = [d for d in sessions if start <= str(d) <= stop]
    rows = []
    missing = []
    for day in expected:
        if day in markets.get(isin, {}):
            row = markets[isin][day]
            symbol, identifier, _ = security_history.expected(ticker, isin, day)
            if (row["symbol"], row["isin"]) != (symbol, identifier):
                raise ValueError(f"Supporting identity mismatch for {ticker} on {day}")
            rows.append(row)
        else:
            missing.append(str(day))
    counts = Counter(row["series"] for row in rows)
    names = list(dict.fromkeys(row["symbol"] for row in rows))
    eq = [row for row in rows if row["series"] == "EQ"]
    return dict(isin=isin, ticker=ticker, role=role, frozen_member=isin in frozen,
                adds_strategy_member=False, start=start, stop=stop, expected=len(expected),
                symbols=" ".join(names), observed=len(rows), eq=len(eq), be=counts["BE"],
                first=rows[0]["date"] if rows else "", last=rows[-1]["date"] if rows else "",
                first_eq=eq[0]["date"] if eq else "", first_series=rows[0]["series"] if rows else "",
                first_open_inr=rows[0]["open"] if rows else None,
                first_close_inr=rows[0]["close"] if rows else None,
                missing=len(missing), missing_dates=" ".join(missing))


def price_discovery(event, origin, sessions):
    """Diagnostic parent gap only. Never allocate it across the resulting lines."""
    ex = date.fromisoformat(event.ex)
    previous = sessions[sessions.index(ex) - 1]
    close = Decimal(str(origin[previous]["close"]))
    opening = Decimal(str(origin[ex]["open"]))
    return dict(event_id=event.event_id, previous=previous, previous_close=close,
                ex_date=ex, ex_open=opening, difference_inr=close - opening,
                valuation=False)


def catalogue_tables(evidence, links, frozen, markets, sessions):
    catalogue = []
    rules = []
    relations = []
    registry = []
    offers = []
    discovery = []
    for event in SCHEMES:
        sources = event.evidence.split()
        if event.terms_document not in sources or not set(sources) <= evidence.keys():
            raise ValueError("Missing evidence")
        document = date.fromisoformat(evidence[event.terms_document]["document_date"])
        if str(document) < event.notice:
            raise ValueError("Terms predate notice")
        origin = markets[event.isin]
        prior = [day for day in origin if str(day) <= event.record]
        if not prior or origin[max(prior)]["symbol"] != event.origin:
            raise ValueError("Historical origin mismatch")
        continuing = event.category in ("rights", "demerger")
        if not continuing and str(max(origin)) > event.record:
            raise ValueError("Unexpected predecessor continuation")
        if event.suspension and str(max(origin)) >= event.suspension:
            raise ValueError("Observation after suspension")
        if event.category == "demerger":
            discovery.append(price_discovery(event, origin, sessions))
        catalogue.append(dict(event_id=event.event_id, category=event.category,
                              ticker=event.origin, isin=event.isin, frozen=event.isin in frozen,
                              continuing_isin=event.isin if continuing else "",
                              last_trade="" if continuing else max(origin),
                              announcement=event.notice, terms_after=document,
                              information_from=document + timedelta(days=1),
                              boundary=event.ex or event.suspension or event.record,
                              ex_date=event.ex, record=event.record, effective=event.effective,
                              eligibility=event.record, allotment=event.allotment,
                              suspension=event.suspension, settlement=None,
                              source=links[event.origin], evidence=event.evidence,
                              terms_document=event.terms_document,
                              eligible_for_adjustment=False, status="verified gross terms",
                              valuation="pending portfolio policy", review=event.review))
        if event.rights:
            offer = event.rights
            offers.append(dict(event_id=event.event_id, **asdict(offer),
                               subscription=offer.face + offer.premium))
            registry.append(coverage(offer.isin, offer.ticker, "transferable right", offer.opens,
                                     offer.last_sale, markets, sessions, frozen))
        for leg in event.legs:
            if leg.isin in frozen and frozen[leg.isin] != leg.ticker:
                raise ValueError("Conflicting frozen successor")
            if leg.isin not in frozen and leg.listing and markets[leg.isin]:
                if str(min(markets[leg.isin])) < leg.listing:
                    raise ValueError("Observation before new listing")
            rules.append(dict(event_id=event.event_id, **asdict(leg), exact=str(ratio_of(leg)),
                              cash_in_lieu_inr=None, automatic_delivery=False,
                              restriction="require lot credit, admission and current price"))
            relations.append(dict(event_id=event.event_id, origin=event.isin, leg=leg.label,
                                  leg_id=leg.leg_id,
                                  target=leg.isin, frozen_target=frozen.get(leg.isin, ""),
                                  retains_origin=continuing, splice_prices=False))
            role = "received line"
            start = leg.listing or event.allotment or event.record
            stop = str(END)
            if leg.isin == CALL["isin"]:
                role = "partly paid"
                stop = str(date.fromisoformat(CALL["suspension"]) - timedelta(days=1))
            registry.append(coverage(leg.isin, leg.ticker, role, start, stop, markets, sessions, frozen))
    # Both Coffee legs and later rights applications use one ordinary line.
    unique = {}
    for line in registry:
        existing = unique.get(line["isin"])
        if existing:
            for field in ("role", "ticker", "stop"):
                if existing[field] != line[field]:
                    raise ValueError("Conflicting supporting lines")
            if existing["start"] <= line["start"]:
                continue
        unique[line["isin"]] = line
    return dict(portfolio_events=catalogue, entitlement_rules=rules,
                security_relationships=relations, supporting_securities=list(unique.values()),
                rights_offers=offers, payment_calls=[CALL], evidence=list(evidence.values()),
                price_discovery=discovery)


def build():
    validate(SCHEMES)
    source, audit = adjustments.checked_snapshot(actions.OUTPUT)
    pointer, factors = checked_adjustments(audit)
    events = actions.read(source / "corporate_actions_normalized.csv")
    schemes = actions.read(source / "scheme_relationships.csv")
    links = verify_links(events, schemes, factors)
    frozen = {r["cutoff_isin"]: r["ticker"] for r in actions.read(actions.DATA / "universe.csv")}
    sessions = sorted(d for d, (kind, _) in calendar(FIRST, END, tejhq.CALENDAR).items()
                      if kind != "closed")
    tables = catalogue_tables(evidence_index(), links, frozen, market_rows(), sessions)
    retained = []
    for row in events:
        if row["category"] in ("dividend", "buyback") or row["status"] == "review":
            retained.append(dict(source=row["source_id"], component=row["component"],
                                 origin=row["security_id"], ticker=row["trading_ticker"] or row["frozen"],
                                 ex_date=row["ex_date"], category=row["category"], cash=row["cash"],
                                 status=row["status"], review=row["review"], automatic=False,
                                 voluntary=row["category"] == "buyback"))
    tables["retained_notices"] = retained
    catalogue = tables["portfolio_events"]
    tables["portfolio_event_review"] = [dict(event_id=r["event_id"], review=r["review"])
                                        for r in catalogue]
    summary = dict(stage6b=audit, adjustments=pointer, through=str(END), frozen=len(frozen),
                   events=len(catalogue), legs=len(tables["entitlement_rules"]),
                   supporting_lines=len(tables["supporting_securities"]),
                   retained=Counter(r["category"] for r in retained), share_factors=len(factors),
                   terms_sha256=hashlib.sha256(Path(__file__).with_name("portfolio_terms.py").read_bytes()).hexdigest(),
                   evidence_sha256=hashlib.sha256(EVIDENCE.read_bytes()).hexdigest())
    return tables, summary


def publish():
    return actions.publish(OUTPUT, *build(), summary_name="portfolio_event_summary.json")


if __name__ == "__main__":
    print(publish())
