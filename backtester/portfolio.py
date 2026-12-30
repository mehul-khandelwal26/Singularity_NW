"""Cash account with whole shares and average-cost accounting."""
import re
from dataclasses import dataclass
from decimal import Context, Decimal, Inexact, InvalidOperation, localcontext
from fractions import Fraction
from functools import wraps
from types import MappingProxyType

MAX_SHARES = 10**18
DECIMAL_TEXT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def precision(digits=28, *, exact=False):
    """Isolate financial arithmetic from ambient precision, rounding and traps."""
    def decorate(fn):
        @wraps(fn)
        def call(*args, **kwargs):
            with localcontext(Context(prec=digits)) as ctx:
                ctx.traps[Inexact] = exact
                return fn(*args, **kwargs)
        return call
    return decorate


def number_of(value):
    text = str(value)
    # Decimal accepts misplaced underscores, surrounding space and Unicode digits.
    if not DECIMAL_TEXT.fullmatch(text):
        raise ValueError("Invalid decimal amount")
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("Invalid decimal") from exc
    if not number.is_finite() or number.as_tuple().exponent < -40 or number.adjusted() > 40:
        raise ValueError("Amount outside supported precision")
    return number


def amount(value):
    number = number_of(value)
    if number <= 0:
        raise ValueError("Expected a positive finite amount")
    return number


def check_share_factor(value):
    if (type(value) not in (int, Fraction, Decimal)
            or (isinstance(value, Decimal) and not value.is_finite()) or value <= 0):
        raise ValueError("Invalid share factor")


@dataclass(frozen=True, slots=True)
class Position:
    shares: int
    cost: Decimal  # Remaining cost including buy fees


class Portfolio:
    def __init__(self, cash, fee_rate="0.001"):
        self.cash = amount(cash)
        self.fee_rate = number_of(fee_rate)
        if not 0 <= self.fee_rate < 1:
            raise ValueError("Fee rate must be in [0, 1)")
        self.fees = Decimal(0)
        self.realized = Decimal(0)
        self._positions = {}

    @property
    def positions(self):
        return MappingProxyType({s: Position(p.shares, p.cost) for s, p in self._positions.items()})

    def quantity(self, ticker):
        return self._positions[ticker].shares if ticker in self._positions else 0

    @precision(128, exact=True)
    def change_units(self, ticker, factor):
        """Change share units without selling or changing aggregate cost."""
        old = self._positions[ticker]
        check_share_factor(factor)
        units = old.shares * factor
        if not 0 < units <= MAX_SHARES or int(units) != units:
            raise ValueError("Fractional or invalid share change requires review")
        self._positions[ticker] = Position(int(units), old.cost)

    @precision(128, exact=True)
    def trade(self, ticker, shares, price):
        """Positive shares buy, negative shares sell. Reject before changing state."""
        if not isinstance(ticker, str) or not ticker or ticker != ticker.strip():
            raise ValueError("Missing ticker or surrounding whitespace")
        if type(shares) is not int or shares == 0:
            raise ValueError("Trade requires a nonzero whole number of shares")
        previous = self._positions.get(ticker, Position(0, Decimal(0)))
        remaining = previous.shares + shares
        if remaining < 0:
            raise ValueError("Insufficient shares")
        if abs(shares) > MAX_SHARES or remaining > MAX_SHARES:
            raise ValueError("Unsupported share quantity")
        value = amount(price) * shares
        fee = abs(value) * self.fee_rate
        cash = self.cash - value - fee
        if cash < 0:
            raise ValueError("Insufficient cash including fees")
        fees = self.fees + fee
        # Only proportional basis allocation can be recurring. Release the
        # entire remaining cost on exit, including any allocation residual.
        with localcontext() as ctx:
            ctx.traps[Inexact] = False
            if shares > 0:
                cost = previous.cost + value + fee
            else:
                cost = previous.cost * remaining / previous.shares
                self.realized += -value - fee - (previous.cost - cost)
        if remaining:
            self._positions[ticker] = Position(remaining, cost)
        else:
            del self._positions[ticker]
        self.cash = cash
        self.fees = fees
        return fee

    @precision(128, exact=True)
    def equity(self, closes):
        total = self.cash
        for ticker, position in self._positions.items():
            if ticker not in closes:
                raise ValueError(f"Missing close for {ticker}")
            total += position.shares * amount(closes[ticker])
        return total
