"""Daily close decisions, next-session open execution and close valuation."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from data.cleaning import EVALUATION
from .portfolio import Portfolio, Position, amount


@dataclass(frozen=True)
class Trade:
    day: date
    ticker: str
    shares: int
    price: Decimal
    fee: Decimal
    session: str = "open"


@dataclass(frozen=True)
class Rejection:
    day: date
    ticker: str
    shares: int
    reason: str


@dataclass(frozen=True)
class Snapshot:
    day: date
    closes: Mapping[str, Decimal]
    positions: Mapping[str, Position]
    cash: Decimal
    equity: Decimal
    realized: Decimal
    unrealized: Decimal
    fees: Decimal
    daily_return: Decimal
    drawdown: Decimal


@dataclass(frozen=True)
class Result:
    initial_cash: Decimal
    days: tuple[Snapshot, ...]
    trades: tuple[Trade, ...]
    rejected: tuple[Rejection, ...] = ()

    @property
    def total_return(self):
        return self.days[-1].equity / self.initial_cash - 1

    @property
    def max_drawdown(self):
        return max(row.drawdown for row in self.days)


def _snapshot(account, day, closes, previous, peak):
    positions = account.positions
    equity = account.equity(closes)
    peak = max(peak, equity)
    unrealized = sum((p.shares * closes[s] - p.cost for s, p in positions.items()), Decimal(0))
    return Snapshot(day, MappingProxyType(closes), positions, account.cash,
                    equity, account.realized, unrealized, account.fees,
                    equity / previous - 1, (peak - equity) / peak)


def _reconcile(market, days, trades, initial, fee_rate):
    """Restate economic positions only after all decisions and fills are frozen."""
    first_held = {}
    for row in days[:-1]:
        for ticker in row.positions:
            first_held.setdefault(ticker, row.day)
    changes = defaultdict(dict)
    for ticker, start in first_held.items():
        # A position may look flat by the time its split becomes public.
        # The cutoff is the final simulated close, never the dataset end.
        history = market.history(ticker, start, as_of=days[-1].day, adjusted=True)
        dates = [row.day for row in days if row.day >= start and ticker in row.closes]
        last = None
        for day, bar in zip(dates, history, strict=True):
            if bar.get("date", day) != day:
                raise ValueError(f"Misaligned adjustment for {ticker} on {day}")
            factor = Fraction(bar["factor"])
            if last is not None and last != factor:
                changes[day][ticker] = last / factor
            last = factor
    if not changes:
        return days

    fills = defaultdict(list)
    for trade in trades:
        fills[trade.day].append(trade)
    account = Portfolio(initial, fee_rate)
    peak = previous = initial
    restated = []
    for row in days:
        for ticker in account.positions:
            if market.status(ticker, row.day)["distribution_reset"]:
                raise ValueError(f"Unresolved distribution for {ticker} on {row.day}")
            if ticker in changes[row.day]:
                account.change_units(ticker, changes[row.day][ticker])
        for fill in fills[row.day]:
            account.trade(fill.ticker, fill.shares, fill.price)
        if account.cash != row.cash or account.fees != row.fees:
            raise ArithmeticError("Share reconciliation changed trading cash or fees")
        corrected = _snapshot(account, row.day, row.closes, previous, peak)
        restated.append(corrected)
        previous = corrected.equity
        peak = max(peak, previous)
    return restated


def simulate(market, tickers, start, end, decide, *, cash, fee_rate="0.001",
             slippage_bps=0, initial_targets=None, intraday=False):
    """decide(snapshot) returns next-open target quantities. Omitted names hold."""
    if start < EVALUATION:
        raise ValueError("Warm-up dates cannot be traded")
    symbols = tuple(tickers)
    if not symbols or len(set(symbols)) != len(symbols) or set(symbols) - set(market.universe):
        raise ValueError("Select distinct tickers from the market universe")
    slip = Decimal(str(slippage_bps)) / 10000
    if not slip.is_finite() or not 0 <= slip < 1:
        raise ValueError("Slippage must be in [0, 10000) basis points")

    def validated(targets):
        targets = dict(targets)
        for symbol, target in targets.items():
            if symbol not in symbols or type(target) is not int or target < 0:
                raise ValueError(f"Invalid target for {symbol}")
        return targets

    sessions = market.sessions(start, end)
    if not sessions:
        raise ValueError("No trading sessions")
    account = Portfolio(cash, fee_rate)
    initial = peak = previous = account.cash
    days, trades, rejected = [], [], []
    # Only precommitted orders can fill before the first close.
    targets = validated({} if initial_targets is None else initial_targets)
    for day in sessions:
        overnight = account.positions
        bars = {}
        for symbol in symbols:
            history = market.history(symbol, day, as_of=day)
            if history:
                bars[symbol] = history[0]
        # Signals are fixed before today's bars are read. Fund buys with sales first.
        orders = sorted((target - account.quantity(s), s) for s, target in targets.items())
        funded = []
        available = account.cash
        for delta, symbol in orders:
            if not delta:
                continue
            bar = bars.get(symbol)
            reason = None
            if not market.schedule(symbol, day)["schedule_permitted"]:
                reason = "restricted"
            elif not bar:
                reason = "missing"
            elif bar["series"] != "EQ":
                reason = "non-EQ"
            if reason:
                if not intraday:
                    raise ValueError(f"Cannot execute {symbol} on {day} ({reason})")
                rejected.append(Rejection(day, symbol, delta, reason))
                continue
            price = amount(bar["open"]) * (1 + slip if delta > 0 else 1 - slip)
            value = price * delta
            cost = value + abs(value) * account.fee_rate
            if intraday and cost > available:
                rejected.append(Rejection(day, symbol, delta, "insufficient cash"))
                continue
            available -= cost
            funded.append((delta, symbol, price))

        # Reconcile against full-day volume only after allocating opening cash.
        # A failed fill cannot release money for another order at that open.
        for delta, symbol, price in funded:
            volume = bars[symbol]["volume"]
            if volume < abs(delta) * (2 if intraday else 1):
                reason = "no volume" if volume == 0 else "insufficient volume"
                if not intraday:
                    raise ValueError(f"Cannot execute {symbol} on {day} ({reason})")
                rejected.append(Rejection(day, symbol, delta, reason))
                continue
            fee = account.trade(symbol, delta, price)
            trades.append(Trade(day, symbol, delta, price, fee))

        # The exit is fixed before the open, independent of the closing price.
        if intraday:
            for symbol, position in account.positions.items():
                price = amount(bars[symbol]["close"]) * (1 - slip)
                fee = account.trade(symbol, -position.shares, price)
                trades.append(Trade(day, symbol, -position.shares, price, fee, "close"))

        # Reject the entire simulation if the raw price crosses a share change.
        # Check overnight exposure even when the position was sold at the open.
        for symbol in overnight:
            status = market.status(symbol, day)
            if status["pending_adjustment"] or status["distribution_reset"]:
                raise ValueError(f"Corporate action requires review for {symbol} on {day}")
            window = market.history(symbol, days[-1].day, as_of=day, adjusted=True)
            if len(window) != 2 or window[0]["factor"] != 1:
                raise ValueError(f"Cannot carry {symbol} across a gap or share change on {day}")
        closes = {s: amount(b["close"]) for s, b in bars.items() if b["series"] == "EQ"}
        days.append(_snapshot(account, day, closes, previous, peak))
        previous = days[-1].equity
        peak = max(peak, previous)
        if day != sessions[-1]:
            targets = validated(decide(days[-1]))
    if not intraday:
        days = _reconcile(market, days, trades, initial, fee_rate)
    return Result(initial, tuple(days), tuple(trades), tuple(rejected))
