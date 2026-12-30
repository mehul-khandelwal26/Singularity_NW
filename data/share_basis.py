"""Exact changes of share units. History always starts from raw daily bars."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, timedelta
from decimal import Context, Decimal, localcontext, ROUND_HALF_EVEN
from fractions import Fraction
from types import MappingProxyType

PRICES = ("open", "high", "low", "close")
UNIT = Decimal("1e-18")
AUTOMATIC = {"split", "reverse_split", "bonus"}


def visible_from(day, announcement):
    """Date-only notices cannot inform the close on their publication day."""
    if not announcement:
        return day
    published = date.fromisoformat(str(announcement))
    return max(day, published + timedelta(days=1))


class PendingAdjustment(ValueError):
    """A simulation lookback crosses a change without sufficient evidence."""

    def __init__(self, message, *, changes=None, complete=False):
        super().__init__(message)
        # A list of pending dates alone can hide another, confirmed action.
        self.changes = None if changes is None else MappingProxyType(dict(changes))
        self.complete = complete


def verified_factor(event):
    if (event["eligible"] != "True" or event["status"] != "ready"
            or event["identity"] != "resolved" or event["review"]
            or event["series"] != "EQ" or not event["security_id"]):
        raise ValueError("Unverified share event")
    kind = event["category"]
    left, right = event["ratio"].split(":")
    numerator = Fraction(left)
    denominator = Fraction(right)
    if numerator <= 0 or denominator <= 0:
        raise ValueError("Invalid share ratio")
    ratio = numerator / denominator
    if kind == "bonus":
        expected = 1 + ratio
    elif kind in ("split", "reverse_split"):
        old = Fraction(event["old_face"])
        new = Fraction(event["new_face"])
        if old <= 0 or new <= 0 or old / new != ratio:
            raise ValueError("Inconsistent face values")
        if ratio == 1 or (ratio > 1) != (kind == "split"):
            raise ValueError("Incorrect split direction")
        expected = ratio
    else:
        raise ValueError("Unsupported adjustment")
    if Fraction(event["factor"]) != expected:
        raise ValueError("Inconsistent share factor")
    return expected


def validate_bar(row):
    if "basis" in row or "factor" in row or any(k.startswith("adjusted_") for k in row):
        raise ValueError("Expected raw observations")
    for field in (*PRICES, "turnover"):
        if not isinstance(row[field], (int, float, Decimal)):
            raise ValueError(f"Invalid {field}")
        value = Decimal(str(row[field]))
        if not value.is_finite() or value < 0 or (field != "turnover" and not value):
            raise ValueError(f"Invalid {field}")
    if type(row["volume"]) is not int or row["volume"] < 0:
        raise ValueError("Invalid volume")
    for field in ("open", "close"):
        if not row["low"] <= row[field] <= row["high"]:
            raise ValueError("Inconsistent OHLC")


def adjusted_price(value, factor):
    # Publishing an 18-place price intentionally rounds. Never inherit
    # a caller's exact-cash traps or its rounding mode.
    with localcontext(Context(prec=96, rounding=ROUND_HALF_EVEN)):
        price = Decimal(str(value)) * factor.denominator / factor.numerator
        return price.quantize(UNIT, rounding=ROUND_HALF_EVEN)


class ShareBasis:
    """One schedule per stable ID. No implicit latest basis for simulations."""

    def __init__(self, rows, events, cutoff, boundaries, securities=(), *, sessions=None):
        self.cutoff = cutoff
        self._boundaries = boundaries
        self._rows = defaultdict(list)
        for key in securities:
            self._rows[key] = []
        self._dates = defaultdict(list)
        self._products = defaultdict(lambda: [Fraction(1)])
        self._references = defaultdict(list)
        self._decisions = defaultdict(dict)
        self._notices = defaultdict(dict)
        self._visible = defaultdict(dict)
        self._multipliers = defaultdict(dict)
        self._conflicts = defaultdict(dict)
        for row in rows:
            validate_bar(row)
            bars = self._rows[row["security_id"]]
            if row["date"] > cutoff or (bars and bars[-1]["date"] >= row["date"]):
                raise ValueError("Duplicate, unordered or out-of-range observation")
            bars.append(row.copy())
        calendar = set(sessions) if sessions else None
        for event in sorted(events, key=lambda e: e["ex_date"]):
            day = date.fromisoformat(event["ex_date"])
            if day > cutoff:
                continue
            if (calendar and day >= sessions[0] and day not in calendar
                    and event["category"] in AUTOMATIC | {"dividend", "demerger"}):
                raise ValueError(f"Non-session exchange ex-date {day}")
            key = event["security_id"]
            visible = visible_from(day, event.get("announcement"))
            conflict = event.get("conflict_from")
            if conflict:
                if event["status"] != "review" or event["eligible"] != "False":
                    raise ValueError("Unexpected conflict interval")
                self._conflicts[key][day] = date.fromisoformat(conflict)
                event = dict(event, eligible="True", status="ready", review="")
            elif event["eligible"] == "False" and event["status"] != "ready":
                if event["category"] in AUTOMATIC and event["status"] != "duplicate":
                    self._decisions[key].setdefault(day, None)
                    previous = self._visible[key].get(day, visible)
                    self._visible[key][day] = min(previous, visible)
                continue
            factor = verified_factor(event)
            days = self._dates[key]
            if key not in self._rows or day in self._multipliers[key] or (
                    day in self._decisions[key] and not conflict):
                raise ValueError("Unknown identity or duplicate share boundary")
            if not event.get("confirmation_session"):
                raise ValueError("Missing confirmation session")
            available = date.fromisoformat(event["confirmation_session"])
            if available <= day:
                raise ValueError("Expected confirmation after the ex-date")
            self._visible[key][day] = visible
            self._decisions[key][day] = max(available, visible)
            self._notices[key][day] = (event["source_id"], event.get("component"))
            self._multipliers[key][day] = factor
            if conflict:
                # Simulation only. Never add disputed terms to research products.
                continue
            days.append(day)
            products = self._products[key]
            products.append(products[-1] * factor)
            self._references[key].append(event["source_id"])

    def confirmed(self, security_id, ex_date, *, as_of, notice=None):
        """Use the same disclosure gate for event queries and price changes."""
        if security_id not in self._rows or as_of > self.cutoff:
            raise ValueError("Unknown security or unsupported adjustment basis")
        if notice is not None and self._notices[security_id].get(ex_date) != notice:
            return False
        available = self._decisions[security_id].get(ex_date)
        conflict = self._conflicts[security_id].get(ex_date)
        return available is not None and available <= as_of and (not conflict or as_of < conflict)

    def _known_changes(self, key, as_of):
        for ex, confirmed in self._decisions[key].items():
            if self._visible[key][ex] <= as_of:
                if ex in self._conflicts[key] and as_of >= self._conflicts[key][ex]:
                    confirmed = None
                yield ex, confirmed

    def changes_as_of(self, security_id, *, as_of):
        """Disclosed ex-dates only. Withhold the multiplier until confirmation."""
        if as_of > self.cutoff or security_id not in self._rows:
            raise ValueError("Unknown security or unsupported adjustment basis")
        return {ex: self._multipliers[security_id][ex]
                if known is not None and known <= as_of else None
                for ex, known in self._known_changes(security_id, as_of)}

    def factor(self, security_id, day, *, as_of):
        if not day <= as_of <= self.cutoff or security_id not in self._rows:
            raise ValueError("Unknown security or unsupported adjustment basis")
        # The research product includes late notices. Simulation can use
        # only the individual changes disclosed by this close.
        factor = Fraction(1)
        for ex, available in self._known_changes(security_id, as_of):
            if ex <= day:
                continue
            if available is None or available > as_of:
                raise PendingAdjustment(f"Unconfirmed share change for {security_id} on {ex}",
                                        changes=self.changes_as_of(security_id, as_of=as_of),
                                        complete=True)
            factor *= self._multipliers[security_id][ex]
        return factor

    def _product(self, security_id, day, as_of):
        dates = self._dates[security_id]
        products = self._products[security_id]
        # Cancel every event already effective on the observation date.
        return products[bisect_right(dates, as_of)] / products[bisect_right(dates, day)]

    def _adjust(self, row, as_of):
        key = row["security_id"]
        day = row["date"]
        factor = self.factor(key, day, as_of=as_of)
        result = dict(date=day, ticker=row["symbol"], isin=row["isin"], series="EQ",
                      basis=as_of, factor=factor, turnover=row["turnover"],
                      volume=row["volume"] * factor)
        for field in PRICES:
            result[field] = adjusted_price(row[field], factor)
        # A retrospective review label can itself disclose tomorrow's outcome.
        flags = []
        for when, label, available_from in self._boundaries.get(key, []):
            if available_from <= as_of and label not in AUTOMATIC:
                flags.append((when, label))
        for ex, available in self._known_changes(key, as_of):
            if available is None or available > as_of:
                flags.append((ex, "pending share change"))
        result["economic_boundaries"] = tuple(sorted(flags))
        return result

    def history(self, security_id, *, as_of, start=date.min):
        """EQ bars through the close of as_of. Rebase the lookback on every call."""
        if start > as_of or as_of > self.cutoff or security_id not in self._rows:
            raise ValueError("Unknown security or unsupported adjustment basis")
        result = []
        bars = self._rows[security_id]
        first = bisect_left(bars, start, key=lambda r: r["date"])
        end = bisect_right(bars, as_of, key=lambda r: r["date"])
        for row in bars[first:end]:
            if row["series"] == "EQ":
                result.append(self._adjust(row, as_of))
        return result

    def research_rows(self):
        for key in sorted(self._rows):
            for row in self._rows[key]:
                eligible = row["series"] == "EQ"
                result = dict(row, eligible=eligible, basis=self.cutoff, factor=None,
                              references="", adjusted_volume=None)
                for field in PRICES:
                    result["adjusted_" + field] = None
                flags = self._boundaries.get(key, [])
                result["economic_boundaries"] = "|".join(f"{d} {label}" for d, label, _ in flags)
                if eligible:
                    # Research uses final audited terms even for an earlier basis.
                    factor = self._product(key, row["date"], self.cutoff)
                    start = bisect_right(self._dates[key], row["date"])
                    result["references"] = "|".join(self._references[key][start:])
                    result["factor"] = str(factor)
                    result["adjusted_volume"] = str(row["volume"] * factor)
                    for field in PRICES:
                        result["adjusted_" + field] = adjusted_price(row[field], factor)
                yield result
