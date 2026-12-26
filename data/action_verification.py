"""Assess ownership and terms without changing any trading observation."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from fractions import Fraction
import re

from .action_terms import parse
from .share_basis import visible_from
from .security_history import SPLITS

# Issuer documents linked in FINDINGS.md. No successor is spliced into prices.
SCHEMES = {
    ("RELIANCE", "2023-07-20"): ("2023-07-01", "JFSL 1:1"),
    ("TATAMOTORS", "2025-10-14"): ("2025-10-01", "TML Commercial Vehicles 1:1"),
    ("VEDL", "2026-04-30"): ("2026-05-01", "VAML, TSPL, MEL and VISL each 1:1"),
}


def phase(day):
    if day < date(2021, 9, 2):
        return "pre-selection warm-up"
    if day <= date(2021, 11, 30):
        return "selection warm-up"
    if day < date(2021, 12, 19):
        return "post-selection warm-up"
    return "evaluation"


def ownership(row, current, history, company):
    if not current or current["status"] != "confirmed":
        return "review", "missing or ambiguous trading identity"
    source = row["isin"]
    if not source or len(source) != 12 or source[:7] != current["isin"][:7]:
        return "review", "different or missing issuer"
    if row["symbol"] != current["ticker"]:
        if not any(h["symbol"] == row["symbol"] and h["isin"] == source for h in history):
            return "review", "unsubstantiated alias"
    prior = [item for item in history if item["isin"] == source]
    if any(item["symbol"] != row["symbol"] and
           item["valid_from"] <= row["ex_date"] <= item["valid_to"]
           for item in prior) and source != current["isin"]:
        return "review", "conflicting live identifier"
    if source == current["isin"]:
        if row["symbol"] != current["ticker"]:
            return "resolved", "same ISIN under dated alias"
        return "resolved", "exact trading identifier"
    if any(item["symbol"] == row["symbol"] and item["valid_to"] < row["ex_date"]
           for item in prior):
        return "resolved", "earlier identifier for same issuer and symbol"
    # Some obsolete identifiers predate the history file. Require the frozen
    # issuer, exact legal name and both dated trading and history evidence.
    def legal(name):
        return re.sub(r"\W", "", name.lower().replace("limited", "ltd").replace("company", "co"))
    if (not prior and company and legal(company) == legal(row["company"])
            and current["security_id"] == current["isin"] and current["ticker"] == row["symbol"]):
        return "resolved", "issuer prefix, legal name and frozen trading line agree"
    return "review", "no supported identifier path"


def structured(row, parts):
    errors = []
    dividends = [p for p in parts if p["category"] == "dividend"]
    if dividends and row.get("cash_amount") is not None and all(p["cash"] for p in dividends):
        if sum(p["cash"] for p in dividends) != Decimal(str(row["cash_amount"])):
            errors.append("cash total conflicts")
    for p in parts:
        for field, key in [("old_face", "face_value_from"), ("new_face", "face_value_to")]:
            if p[field] and row.get(key) is not None and p[field] != Decimal(str(row[key])):
                errors.append("face values conflict")
        if p["ratio"] and (row.get("ratio_num") or row.get("ratio_den")):
            if not row.get("ratio_den") or not row.get("ratio_num"):
                errors.append("partial structured ratio")
            elif Fraction(p["ratio"].replace(":", "/")) != Fraction(
                    str(row["ratio_num"])) / Fraction(str(row["ratio_den"])):
                errors.append("ratio conflict")
    return errors


def assess(row, ticker, company, history, days, daily):
    day = row["ex_date"]
    if not isinstance(day, date):
        day = None
    current = daily.get((ticker, day), {})
    owner, reason = ownership(row, current, history, company)
    issues = []
    if day not in days:
        issues.append("invalid or non-session ex-date")
    if owner == "review":
        issues.append(reason)
    record = row.get("record_date")
    if record and (not isinstance(record, date) or not day or record < day):
        issues.append("invalid record date")
    if row.get("nse_record_date") not in (None, "", "-"):
        if row["nse_record_date"] != str(record):
            issues.append("record date conflict")
    text = row["raw_subject"] or ""
    if re.search(r"cancel|withdraw|revis|corrigendum|supersed|rescind|postpon", text, re.I):
        issues.append("cancellation or revision")
    parts = parse(text)
    try:
        issues.extend(structured(row, parts))
    except (ArithmeticError, ValueError):
        issues.append("invalid structured terms")
    labels = {p["category"] for p in parts}
    if row["type"] not in labels and not (row["type"] == "agm" and "meeting" in labels):
        issues.append("provider type disagrees")
    if len(labels & {"bonus", "split", "reverse_split"}) > 1:
        issues.append("combined share actions need sequencing")
    if "unresolved" in labels:
        issues.append("unclassified terms")
    before, after = {}, {}
    if ticker and day in days:
        pos = days.index(day)
        if pos:
            before = daily[ticker, days[pos - 1]]
        if pos + 1 < len(days):
            after = daily[ticker, days[pos + 1]]
    for number, part in enumerate(parts, 1):
        problems = issues.copy()
        if part["issue"]:
            problems.append(part["issue"])
        event = dict(row, **part, component=number, frozen=ticker,
                     security_id=current.get("security_id", row["snapshot_isins"]),
                     trading_ticker=current.get("ticker"), trading_isin=current.get("isin"),
                     series=current.get("series"), identity=owner, identity_reason=reason,
                     phase=phase(day) if day else "unknown", announcement=row.get("announcement"),
                     effective=None, first_new_isin=None, ticker_transition=current.get("ticker_transition"),
                     previous_close=before.get("close"), ex_close=current.get("close"),
                     next_close=after.get("close"), confirmation_session=None,
                     entitlement="", application=None,
                     terms_source="", eligible=False, treatment="no price adjustment",
                     status="no adjustment", review="")
        if owner == "review":
            event["trading_ticker"] = event["trading_isin"] = None
        kind = part["category"]
        if (ticker == "VEDL" and str(day) == "2022-03-09" and text == "Interim Dividend"
                and str(row["record_date"]) == "2022-03-10" and not row.get("cash_amount")):
            problems.remove("cash amount unclear")
            event.update(cash=Decimal("13"), announcement="2022-03-02", issue="",
                         terms_source="VEDL/SE/21-22/159")
        if kind in ("split", "reverse_split", "bonus"):
            event.update(treatment="share factor", status="ready")
            # Every automatic decision below uses the following session's close.
            # Store the observation date separately from the economic ex-date.
            if after:
                event["confirmation_session"] = days[pos + 1]
            if kind != "bonus":
                split = SPLITS.get(ticker)
                if not split or split[0] != str(day):
                    problems.append("unverified split transition")
                else:
                    event.update(effective=day)
                    if current.get("isin") == split[3]:
                        event["first_new_isin"] = day
                    elif after.get("isin") == split[3]:
                        event["first_new_isin"] = days[days.index(day) + 1]
                    if before.get("isin") != split[2] or after.get("isin") != split[3]:
                        problems.append("unexpected split identifiers")
            if kind == "bonus" and before.get("isin") != after.get("isin"):
                problems.append("identifier changed around bonus")
            if any(r.get("status") != "confirmed" or r.get("series") != "EQ"
                   or not r.get("close") for r in (before, current, after)):
                problems.append("missing adjacent EQ evidence")
            elif part["factor"]:
                # Broad sanity band only. Raw terms supply the factor.
                movement = Fraction(str(current["close"])) * part["factor"] / Fraction(str(before["close"]))
                if not Fraction(3, 4) <= movement <= Fraction(5, 4):
                    problems.append("unusual ex-date move")
        elif kind in ("rights", "merger", "demerger", "capital_reduction"):
            event.update(status="portfolio", treatment="review entitlement and valuation")
            if kind == "demerger" and (ticker, str(day)) in SCHEMES:
                event["effective"], event["entitlement"] = SCHEMES[ticker, str(day)]
                event["terms_source"] = "FINDINGS.md#portfolio-events"
                problems.append("distribution valuation and credit pending")
            elif (kind == "rights" and ticker == "BHARTIARTL" and str(day) == "2021-09-27"
                  and part["ratio"] == "1:14" and part["premium"] == 530):
                event.update(subscription=Decimal("535"), application=Decimal("133.75"),
                             terms_source="FINDINGS.md#portfolio-events")
                problems.append("exercise and call cash flows pending")
            else:
                problems.append("portfolio terms need verification")
        elif kind in ("other", "name_change"):
            problems.append("inspect terms")
        if problems and (event["status"] != "portfolio" or issues or part["issue"]):
            event["status"] = "review"
        event["review"] = "; ".join(problems)
        event["eligible"] = event["status"] == "ready"
        yield event


SHARE_CHANGES = {"split", "reverse_split", "bonus", "rights", "buyback",
                 "merger", "demerger", "capital_reduction"}


def disclosure_order(event):
    # An undated copy cannot establish an earlier disclosure.
    announcement = event.get("announcement")
    if announcement:
        published = date.fromisoformat(str(announcement))
    else:
        published = date.max
    return published, str(event.get("source_id") or "")


def reconcile(events):
    groups = defaultdict(list)
    revisions = defaultdict(set)
    candidates = []
    unknown_revisions = defaultdict(list)
    for event in events:
        key = (event["security_id"], event["ex_date"], event["category"], event["subtype"])
        if key[2] in ("split", "reverse_split", "bonus") and event["status"] == "ready" and event["eligible"]:
            candidates.append(event)
        groups[key].append(event)
        if "cancellation or revision" in event["review"]:
            family = event["category"]
            if family in ("other", "unresolved") or "provider type disagrees" in event["review"]:
                family = "unknown"
                unknown_revisions[key[:2]].append(event)
            revisions[key[:2]].add(family)
    for key, group in groups.items():
        share_factor = key[2] in ("split", "reverse_split", "bonus")
        if share_factor:
            # Sort the local group only. Preserve the original audit row order.
            group.sort(key=disclosure_order)
        seen = set()
        for event in group:
            signature = (event["raw_subject"], event["record_date"], event["component"],
                         event["symbol"], event["isin"], event["review"])
            if share_factor:
                # Matching text alone does not establish matching share units.
                fields = ("ratio", "factor", "old_face", "new_face", "ratio_num",
                          "ratio_den", "face_value_from", "face_value_to",
                          "confirmation_session", "status", "eligible", "identity", "series")
                signature += tuple(event.get(name) for name in fields)
            if signature in seen:
                event.update(status="duplicate", eligible=False, review="duplicate source terms")
            seen.add(signature)
        affected = revisions[key[:2]]
        if len(seen) > 1 or key[2] in affected or "unknown" in affected:
            for event in group:
                if event["status"] != "duplicate":
                    event.update(status="review", eligible=False)
                    event["review"] = (event["review"] + "; competing or revised same-day terms").strip("; ")

    # Separate notices can describe different actions on the same share basis.
    # Exact duplicates above count once. Cash and meetings do not change units.
    changes = defaultdict(list)
    for event in events:
        if event["status"] != "duplicate" and event["category"] in SHARE_CHANGES:
            changes[event["security_id"], event["ex_date"]].append(event)
    for group in changes.values():
        if len(group) > 1:
            for event in group:
                event.update(status="review", eligible=False)
                reason = "simultaneous share changes need sequencing"
                event["review"] = (event["review"] + "; " + reason).strip("; ")

    # The final audit rejects competing terms. Preserve the interval when
    # only the original independently verified terms had been disclosed.
    for event in candidates:
        if event["status"] != "review":
            continue
        key = event["security_id"], event["ex_date"]
        others = changes[key] + unknown_revisions[key]
        day = date.fromisoformat(str(event["ex_date"]))
        conflicts = [visible_from(day, row.get("announcement"))
                     for row in others if row is not event]
        visible = visible_from(day, event.get("announcement"))
        if conflicts and visible < min(conflicts):
            event["conflict_from"] = str(min(conflicts))
    if any("conflict_from" in row for row in events):
        for row in events:
            row.setdefault("conflict_from", "")
