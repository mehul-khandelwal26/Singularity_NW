"""Raw market observations and checks shared by the source readers."""

import math
import re
from collections.abc import Iterable, Iterator
from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Literal, NamedTuple

Amount = Decimal | float | int


class Observation(NamedTuple):
    """One unadjusted observation. Prices and turnover are in rupees."""

    date: date
    ticker: str
    series: str
    isin: str | None
    open: Amount | None
    high: Amount | None
    low: Amount | None
    close: Amount | None
    volume: int | None
    turnover: Amount | None
    source: Literal["NSE", "TejHQ"]


class InvalidReport(ValueError):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status


# The same securities recur across sessions. Bound the cache for long imports.
@lru_cache(maxsize=8192)
def valid_isin(isin):
    """Check ISO 6166 structure and check digit, without assuming an issuer country."""
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin):
        return False
    # Base 36 maps A to 10 through Z to 35 and leaves digits unchanged.
    parts = []
    for character in isin:
        parts.append(str(int(character, 36)))
    digits = "".join(parts)

    total = 0
    for index, digit in enumerate(reversed(digits)):
        value = int(digit)
        # Leave the check digit alone and double every second digit from the right.
        if index % 2 == 1:
            value *= 2
        total += value // 10 + value % 10
    return total % 10 == 0


class DailyEquities:
    """Track EQ identities for one trading date from one source."""

    def __init__(self):
        self.symbols = set()
        self.identifiers = {}

    def check_identity(self, symbol, series, isin, line_number):
        """Return whether this row needs EQ financial checks."""
        for field in (symbol, series):
            if not isinstance(field, str) or not field.strip():
                raise InvalidReport("ROW_ERROR", f"Missing identity at row {line_number}")
            if field != field.strip():
                raise InvalidReport("ROW_ERROR", f"Padded identity at row {line_number}")
        if series != "EQ" and series.upper() == "EQ":
            raise InvalidReport("SERIES_REVIEW", f"Unexpected series {series} at row {line_number}")
        if series != "EQ":
            return False
        if symbol in self.symbols:
            raise InvalidReport("ROW_ERROR", f"Repeated EQ symbol {symbol} at row {line_number}")
        if not isinstance(isin, str) or len(isin) != 12 or not valid_isin(isin):
            raise InvalidReport("IDENTITY_REVIEW", f"Missing or invalid EQ ISIN at row {line_number}")
        if isin in self.identifiers:
            raise InvalidReport("IDENTITY_REVIEW",
                                f"EQ ISIN {isin} shared by {self.identifiers[isin]} and {symbol} "
                                f"at row {line_number}")
        self.identifiers[isin] = symbol
        self.symbols.add(symbol)
        return True


def check_financial_values(opening, high, low, close, volume, turnover, line_number):
    for value in (opening, high, low, close, volume, turnover):
        if isinstance(value, Decimal):
            finite = value.is_finite()
        elif isinstance(value, float):
            finite = math.isfinite(value)
        else:
            finite = type(value) is int
        if not finite:
            raise InvalidReport("ROW_ERROR", f"Invalid numeric field at row {line_number}")

    prices_in_range = 0 < low <= opening <= high and low <= close <= high
    # Zero quantity is allowed. NSE can spell a whole quantity as "100.0".
    if isinstance(volume, Decimal):
        whole_quantity = volume == volume.to_integral_value()
    elif isinstance(volume, float):
        whole_quantity = volume.is_integer()
    else:
        whole_quantity = True
    if not prices_in_range or volume < 0 or not whole_quantity or turnover < 0:
        raise InvalidReport("ROW_ERROR", f"Invalid EQ values at row {line_number}")


def validated_observations(rows: Iterable[Observation]) -> Iterator[Observation]:
    """Yield each checked row in trading date order within each source."""
    latest_dates = {}
    daily = {}
    for number, row in enumerate(rows, 1):
        source = row.source
        if source not in ("NSE", "TejHQ") or type(row.date) is not date:
            raise InvalidReport("ROW_ERROR", f"Invalid source or date at row {number}")

        previous = latest_dates.get(source)
        if previous is not None and row.date < previous:
            raise InvalidReport("ROW_ERROR", f"Out-of-order date at row {number}")
        if row.date != previous:
            latest_dates[source] = row.date
            daily[source] = DailyEquities()

        try:
            if daily[source].check_identity(row.ticker, row.series, row.isin, number):
                check_financial_values(row.open, row.high, row.low, row.close,
                                       row.volume, row.turnover, number)
        except InvalidReport as error:
            detail = f"{row.date} {row.ticker} {row.series} {row.isin}: {error}"
            raise InvalidReport(error.status, detail) from error
        yield row


def validate_observations(rows: Iterable[Observation]) -> None:
    """Check the entire stream, stopping on error."""
    for _ in validated_observations(rows):
        pass
