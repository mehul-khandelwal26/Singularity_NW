"""Cash account with whole shares and average-cost accounting."""
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType


def amount(value):
    number = Decimal(str(value))
    if not number.is_finite() or number <= 0:
        raise ValueError("Expected a positive finite amount")
    return number


@dataclass(frozen=True)
class Position:
    shares: int
    cost: Decimal  # Remaining cost including buy fees


class Portfolio:
    def __init__(self, cash, fee_rate="0.001"):
        self.cash = amount(cash)
        self.fee_rate = Decimal(str(fee_rate))
        if not self.fee_rate.is_finite() or not 0 <= self.fee_rate < 1:
            raise ValueError("Fee rate must be in [0, 1)")
        self.fees = Decimal(0)
        self.realized = Decimal(0)
        self._positions = {}

    @property
    def positions(self):
        return MappingProxyType(self._positions.copy())

    def quantity(self, ticker):
        return self._positions[ticker].shares if ticker in self._positions else 0

    def change_units(self, ticker, factor):
        """Change share units without selling or changing aggregate cost."""
        old = self._positions[ticker]
        units = old.shares * factor
        if units <= 0 or int(units) != units:
            raise ValueError("Fractional or invalid share change requires review")
        self._positions[ticker] = Position(int(units), old.cost)

    def trade(self, ticker, shares, price):
        """Positive shares buy, negative shares sell. Reject before changing state."""
        if not isinstance(ticker, str) or not ticker.strip():
            raise ValueError("Missing ticker")
        if type(shares) is not int or shares == 0:
            raise ValueError("Trade requires a nonzero whole number of shares")
        previous = self._positions.get(ticker, Position(0, Decimal(0)))
        remaining = previous.shares + shares
        if remaining < 0:
            raise ValueError("Insufficient shares")
        value = amount(price) * shares
        fee = abs(value) * self.fee_rate
        cash = self.cash - value - fee
        if cash < 0:
            raise ValueError("Insufficient cash including fees")
        if shares > 0:
            cost = previous.cost + value + fee
        else:
            sold_cost = previous.cost * (-shares) / previous.shares
            cost = previous.cost - sold_cost
            self.realized += -value - fee - sold_cost
        if remaining:
            self._positions[ticker] = Position(remaining, cost)
        else:
            del self._positions[ticker]
        self.cash = cash
        self.fees += fee
        return fee

    def equity(self, closes):
        total = self.cash
        for ticker, position in self._positions.items():
            if ticker not in closes:
                raise ValueError(f"Missing close for {ticker}")
            total += position.shares * amount(closes[ticker])
        return total
