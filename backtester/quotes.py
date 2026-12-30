"""Checks shared by execution, basket accounting and strategy inputs."""
from datetime import date
from fractions import Fraction

from data.share_basis import PRICES, adjusted_price
from .portfolio import amount, check_share_factor


def session_dates(days):
    """Freeze one-shot calendars before validating and reusing them."""
    days = tuple(days)
    if (any(type(d) is not date for d in days)
            or any(a >= b for a, b in zip(days, days[1:]))):
        raise ValueError("Expected distinct, increasing session dates")
    return days


def checked_sessions(market, start, end):
    days = session_dates(market.sessions(start, end))
    if days and (days[0] < start or days[-1] > end):
        raise ValueError("Market returned a session outside the requested range")
    return days


def permitted(market, ticker, day):
    flag = market.schedule(ticker, day).get("schedule_permitted")
    if type(flag) is not bool:
        raise ValueError(f"Invalid schedule permission for {ticker} on {day}")
    return flag


def volume_of(value):
    if isinstance(value, Fraction) and value.denominator == 1:
        value = value.numerator
    if type(value) is not int or value < 0:
        raise ValueError("Expected nonnegative whole share volume")
    return value


def check_identity(market, ticker, day, row):
    # Older undated adapters key single-session rows by request only.
    resolve = getattr(market, "trading_symbol", None)
    if row.get("date", None if callable(resolve) else day) != day:
        raise ValueError(f"Misdated quote for {ticker} on {day}")
    symbol = resolve(ticker, day) if callable(resolve) else ticker
    if (not symbol or row.get("ticker", None if callable(resolve) else symbol) != symbol
            or row.get("symbol", symbol) != symbol or row.get("frozen", ticker) != ticker):
        raise ValueError(f"Wrong security for {ticker} on {day}")


def check_adjusted(market, ticker, day, row, as_of, *, raw=None):
    """Validate the dated EQ series and the adjustment cutoff when supplied."""
    check_identity(market, ticker, day, row)
    if row.get("series", "EQ") != "EQ" or row.get("basis", as_of) != as_of:
        raise ValueError(f"Invalid adjusted series or basis for {ticker} on {day}")
    factor = row.get("factor", 1)
    check_share_factor(factor)
    if day == as_of and factor != 1:
        raise ValueError(f"Unrebased adjustment for {ticker} on {day}")
    if "volume" in row:
        # Earlier sessions can have fractional volume on the new share basis.
        volume = row["volume"]
        if day == as_of or not isinstance(volume, Fraction) or volume < 0:
            volume_of(volume)
    close = checked_prices(row, f"for {ticker} on {day}", close_only=True)[1]
    if raw is not None:
        check_identity(market, ticker, day, raw)
        if (raw.get("series", "EQ") != "EQ"
                or ("isin" in raw and "isin" in row and raw["isin"] != row["isin"])):
            raise ValueError(f"Raw and adjusted security disagree for {ticker} on {day}")
        if "volume" in raw and "volume" in row:
            if volume_of(raw["volume"]) * Fraction(factor) != row["volume"]:
                raise ValueError(f"Raw and adjusted volume disagree for {ticker} on {day}")
        for field in PRICES:
            if field == "close" or (field in row and field in raw):
                check_adjusted_price(raw.get(field), row[field], factor, ticker, day, field)
    return close


def check_adjusted_price(raw, adjusted, factor, ticker, day, field):
    # Keep exact prices from unscaled adapters. Published prices can be
    # rounded to 18 places, including for a factor of one.
    if factor == 1 and raw == adjusted and not isinstance(raw, bool):
        return
    original, actual = amount(raw), amount(adjusted)
    if factor == 1 and original == actual:
        return
    if adjusted_price(original, Fraction(factor)) != actual:
        raise ValueError(f"Raw and adjusted {field} disagree for {ticker} on {day}")


def adjusted_closes(market, ticker, days, rows, *, prices=None, execution=None):
    """Reconcile a signal window using only information visible at its close."""
    as_of = days[-1]
    if prices is None:
        prices = tuple(market.history(ticker, days[0], as_of=as_of))
    changes = getattr(market, "share_changes", None)
    disclosed = changes(ticker, as_of=as_of) if callable(changes) else None
    closes = []
    for day, row, raw in zip(days, rows, prices, strict=True):
        close = check_adjusted(market, ticker, day, row, as_of, raw=raw)
        if disclosed is not None:
            factor = Fraction(1)
            for ex, ratio in disclosed.items():
                if day < ex <= as_of:
                    check_share_factor(ratio)
                    factor *= Fraction(ratio)
            if row.get("factor", 1) != factor:
                raise ValueError(f"Inconsistent adjustment factor for {ticker} on {day}")
        if execution is not None and ticker in execution[day]:
            op, last, volume = execution[day][ticker]
            if (op != amount(raw.get("open")) or last != amount(raw.get("close"))
                    or volume != volume_of(raw.get("volume"))):
                raise ValueError(f"Raw quote changed for {ticker} on {day}")
        closes.append(close)
    return closes


def check_bar(market, ticker, day, row):
    check_identity(market, ticker, day, row)
    volume_of(row.get("volume"))
    checked_prices(row, f"for {ticker} on {day}")


def checked_prices(row, location, *, close_only=False):
    """Check every supplied bound, including on close-only strategy feeds."""
    try:
        close = amount(row.get("close"))
        opening = close if close_only and "open" not in row else amount(row.get("open"))
        low = amount(row["low"]) if "low" in row else min(opening, close)
        high = amount(row["high"]) if "high" in row else max(opening, close)
    except ValueError as exc:
        raise ValueError(f"Bad price {location}: {exc}") from exc
    if not low <= min(opening, close) <= max(opening, close) <= high:
        raise ValueError(f"Impossible OHLC {location}")
    return opening, close


def daily_bar(market, ticker, day):
    rows = tuple(market.history(ticker, day, as_of=day))
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError(f"Multiple quotes for {ticker} on {day}")
    row = dict(rows[0])
    check_bar(market, ticker, day, row)
    return row
