"""Read one fully validated original archive without publishing it to the cache."""

import re
from decimal import Decimal

from ..observations import Observation
from .validator import validate


def non_eq_numbers(fields):
    # Non-EQ fields can be blank or use conventions outside the EQ contract.
    # Keep representable values without making them archive acceptance rules.
    numbers = []
    for field in fields:
        if re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)", field):
            numbers.append(Decimal(field))
        else:
            numbers.append(None)
    return numbers


def read_observations(path, day, *, eq_only=False, minimum=1000):
    """Return (report, observations) only after the entire ZIP passes validation."""
    rows = []

    def collect(fields, numbers):
        symbol, series, isin = fields[1:4]
        if numbers is None:
            if eq_only:
                return
            numbers = non_eq_numbers(fields[4:])
        opening, high, low, close, volume, turnover = numbers
        if volume is not None:
            if volume == volume.to_integral_value():
                volume = int(volume)
            else:
                volume = None
        rows.append(Observation(day, symbol, series, isin, opening, high, low, close,
                                volume, turnover, "NSE"))

    report = validate(path, day, minimum, collect=collect)
    return report, rows
