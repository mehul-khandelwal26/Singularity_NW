"""Pure calculations on eligible holdings. No orders, account balances or prices."""
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from fractions import Fraction


@dataclass(frozen=True)
class Leg:
    label: str
    ticker: str
    isin: str
    ratio: str
    fraction_policy: str
    listing: str = ""
    credit: str = ""
    leg_id: str = "primary"


@dataclass(frozen=True)
class Rights:
    ticker: str
    isin: str
    opens: str
    last_sale: str
    closes: str
    face: Decimal
    premium: Decimal
    application: Decimal


@dataclass(frozen=True)
class Scheme:
    origin: str
    isin: str
    category: str
    record: str
    notice: str
    terms_document: str
    evidence: str
    legs: tuple[Leg, ...]
    review: str
    ex: str = ""
    effective: str = ""
    allotment: str = ""
    suspension: str = ""
    rights: Rights | None = None

    @property
    def event_id(self):
        return f"{self.isin}/{self.record}/{self.category}"


def ratio_of(leg):
    numerator, denominator = map(int, leg.ratio.split(":"))
    if numerator <= 0 or denominator <= 0:
        raise ValueError("Expected a positive entitlement ratio")
    return Fraction(numerator, denominator)


def validate(schemes):
    identities = set()
    for event in schemes:
        if event.category not in ("rights", "merger", "demerger", "conversion", "restructuring"):
            raise ValueError("Unsupported portfolio event")
        key = event.isin, event.record
        if key in identities or not event.legs:
            raise ValueError("Duplicate economic event or missing terms")
        identities.add(key)
        for value in (event.record, event.notice, event.ex, event.effective,
                      event.allotment, event.suspension):
            if value and date.fromisoformat(value).isoformat() != value:
                raise ValueError("Expected ISO calendar dates")
        if not event.record or not event.notice or event.ex > event.record:
            raise ValueError("Invalid record or ex-date")
        if event.allotment and event.allotment < event.record:
            raise ValueError("Allotment before record")
        if event.terms_document not in event.evidence.split():
            raise ValueError("Unlinked terms document")
        if (event.category == "rights") != bool(event.rights):
            raise ValueError("Inconsistent rights terms")
        if event.rights:
            offer = event.rights
            for day in (offer.opens, offer.last_sale, offer.closes):
                date.fromisoformat(day)
            if not event.record <= offer.opens <= offer.last_sale <= offer.closes:
                raise ValueError("Inconsistent subscription dates")
            if event.allotment and event.allotment < offer.closes:
                raise ValueError("Early rights allotment")
            if len(event.legs) != 1 or offer.isin == event.legs[0].isin:
                raise ValueError("Separate rights instrument required")
            if any(not isinstance(v, Decimal) or not v.is_finite()
                   for v in (offer.face, offer.premium, offer.application)):
                raise ValueError("Expected finite decimal offer amounts")
            if (offer.face <= 0 or offer.premium < 0
                    or not 0 < offer.application <= offer.face + offer.premium):
                raise ValueError("Invalid payment terms")
            if offer.application < offer.face + offer.premium and event.isin == event.legs[0].isin:
                raise ValueError("Partly paid security needs its own ISIN")
        identifiers = set()
        targets = set()
        for leg in event.legs:
            ratio_of(leg)
            if (not leg.leg_id.strip() or leg.leg_id in identifiers
                    or not leg.isin or not leg.fraction_policy):
                raise ValueError("Duplicate or incomplete leg")
            identifiers.add(leg.leg_id)
            if event.category != "restructuring" and leg.isin in targets:
                raise ValueError("Duplicate resulting security")
            targets.add(leg.isin)
            for value in (leg.credit, leg.listing):
                if value and date.fromisoformat(value) < date.fromisoformat(event.allotment or event.record):
                    raise ValueError("Credit or listing before issue")


def entitlements(event, holdings, *, choice=None):
    """Gross claims, one per legal leg. Holdings must already meet record eligibility."""
    validate([event])
    if type(holdings) is not int or holdings < 0:
        raise ValueError("Expected a nonnegative whole holding")
    if choice is not None and (not event.rights or choice not in ("subscribe", "decline", "sell")):
        raise ValueError("Invalid rights election")
    results = []
    for leg in event.legs:
        exact = holdings * ratio_of(leg)
        whole, remainder = divmod(exact, 1)
        claim = dict(event_id=event.event_id, origin=event.isin, leg=leg.label, leg_id=leg.leg_id,
                     target=leg.isin, exact=exact, whole=whole, remainder=remainder,
                     fraction_policy=leg.fraction_policy, cash_in_lieu=None)
        if event.rights:
            offer = event.rights
            # Whole rights are an option. Even a subscription is only an application.
            claim.update(target=offer.isin, election=choice, requested=0,
                         application=None, commitment=None, balance=None, proceeds=None)
            if choice == "subscribe":
                commitment = whole * (offer.face + offer.premium)
                payment = whole * offer.application
                claim.update(target=leg.isin, requested=whole, application=payment,
                             commitment=commitment, balance=commitment - payment)
            elif choice in ("decline", "sell"):
                claim.update(application=Decimal(0), commitment=Decimal(0), balance=Decimal(0))
        results.append(claim)
    return results


def combine_claims(claims):
    """Aggregate gross mandatory claims by ISIN, preserving their origins."""
    seen = set()
    totals = {}
    for claim in claims:
        # Each reviewed leg has exactly one destination. Changing its name or
        # routing it to another account must never create a second award.
        key = claim["event_id"], claim["leg_id"]
        if key in seen or "election" in claim:
            raise ValueError("Repeated claim or optional rights instruction")
        seen.add(key)
        total = totals.setdefault(claim["target"], dict(exact=Fraction(), origins=[]))
        total["exact"] += claim["exact"]
        total["origins"].append(key)
    return totals


def received_line_available(as_of, *, credited, listed, observation, suspension=None):
    """Minimum evidence for a delivered lot, never permission to execute."""
    if not credited or not listed or not observation or (suspension and as_of >= suspension):
        return False
    return credited <= as_of and listed <= as_of and observation == as_of


def applicable(schemes, evidence, *, as_of):
    """Record-date claims known by this close. Omit subsequent delivery metadata."""
    visible = []
    result = []
    for event in schemes:
        if event.record > as_of.isoformat() or event.notice >= as_of.isoformat():
            continue
        document = evidence.get(event.terms_document)
        if not document:
            continue
        published = document["document_date"]
        # With no intraday timestamp, wait until the following calendar date.
        if not published or len(published) != 10 or date.fromisoformat(published) >= as_of:
            continue
        if published < event.notice:
            raise ValueError("Terms predate notice")
        # Full scheme validation belongs to publication. Credit, admission
        # and settlement can still be unknown at the historical close.
        legs = tuple(replace(leg, credit="", listing="") for leg in event.legs)
        visible.append(replace(event, legs=legs, allotment="", suspension="", effective=""))
    validate(visible)
    for event in visible:
        terms = [(leg.leg_id, ratio_of(leg)) for leg in event.legs]
        item = dict(event_id=event.event_id, origin=event.isin, category=event.category,
                    record=event.record, terms=tuple(terms))
        if event.rights:
            item.update(application=event.rights.application,
                        price=event.rights.face + event.rights.premium,
                        opens=event.rights.opens, last_sale=event.rights.last_sale,
                        closes=event.rights.closes)
        result.append(item)
    return result
