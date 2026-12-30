"""Daily close decisions, next-session open execution and close valuation."""
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from data.share_basis import PendingAdjustment
from .portfolio import MAX_SHARES, Portfolio, Position, amount, number_of, precision
from .quotes import check_adjusted, check_adjusted_price, checked_sessions, daily_bar, permitted


def check_target(symbol, target):
    if type(target) is not int or not 0 <= target <= MAX_SHARES:
        raise ValueError(f"Invalid target for {symbol}")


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


@dataclass(frozen=True, slots=True)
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
    pending_adjustments: tuple[tuple[str, date], ...] = ()


@dataclass(frozen=True)
class Result:
    initial_cash: Decimal
    days: tuple[Snapshot, ...]
    trades: tuple[Trade, ...]
    rejected: tuple[Rejection, ...] = ()
    paused_closes: tuple[date, ...] = ()

    @property
    @precision()
    def total_return(self):
        return (self.days[-1].equity - self.initial_cash) / self.initial_cash

    @property
    def max_drawdown(self):
        return max(row.drawdown for row in self.days)


@precision(128)
def _snapshot(account, day, closes, previous, peak):
    positions = account.positions
    equity = account.equity(closes)
    peak = max(peak, equity)
    unrealized = sum((p.shares * closes[s] - p.cost for s, p in positions.items()), Decimal(0))
    daily_return, drawdown = _ratios(equity, previous, peak)
    return Snapshot(day, MappingProxyType(closes), positions, account.cash,
                    equity, account.realized, unrealized, account.fees,
                    daily_return, drawdown)


@precision(272)
def _ratios(equity, previous, peak):
    # Distinct ratios of 128-digit balances may agree to over 250 digits.
    return (equity - previous) / previous, _drawdown(equity, peak)


@precision()
def _drawdown(equity, peak):
    return (peak - equity) / peak


def _history_changes(market, ticker, start, days):
    """Read factor boundaries through this close, including the final pending check."""
    history = market.history(ticker, start, as_of=days[-1].day, adjusted=True)
    recorded = (row for row in days if row.day >= start and ticker in row.closes)
    last = None
    changes = {}
    for row, bar in zip(recorded, history, strict=True):
        day = row.day
        if bar.get("date", day) != day:
            raise ValueError(f"Misaligned adjustment for {ticker} on {day}")
        check_adjusted(market, ticker, day, bar, days[-1].day)
        factor = Fraction(bar["factor"])
        check_adjusted_price(row.closes[ticker], bar["close"], factor, ticker, day, "close")
        if last is not None and last != factor:
            changes[day] = last / factor
        last = factor
    return changes


def _check_carry(market, symbol, prior, day, before, current):
    """Check the two raw marks even if a disclosed action blocks rebasing."""
    if not before or not current or before["series"] != "EQ" or current["series"] != "EQ":
        raise ValueError(f"Cannot carry {symbol} across a gap on {day}")
    try:
        window = tuple(market.history(symbol, prior, as_of=day, adjusted=True))
    except PendingAdjustment as exc:
        if (exc.complete is not True or not exc.changes
                or day not in exc.changes or exc.changes[day] is not None):
            raise
        # Check each quote on its own basis. The ratio is still unknown.
        for session, raw in ((prior, before), (day, current)):
            rows = tuple(market.history(symbol, session, as_of=session, adjusted=True))
            if len(rows) != 1:
                raise ValueError(f"Cannot carry {symbol} across a gap on {session}")
            check_adjusted(market, symbol, session, rows[0], session, raw=raw)
        return True
    if len(window) != 2 or window[0]["factor"] != 1:
        raise ValueError(f"Cannot carry {symbol} across a gap or share change on {day}")
    check_adjusted(market, symbol, prior, window[0], day, raw=before)
    check_adjusted(market, symbol, day, window[1], day, raw=current)
    return False


def _confirmed_changes(market, first_held, days, applied):
    """Keep watching apparently closed positions without reading future notices."""
    from data.market import Market

    day = days[-1].day
    changes = {}
    pending = set()
    for ticker, start in first_held.items():
        provider = getattr(market, "share_changes", None)
        direct = callable(provider)
        boundaries = provider(ticker, as_of=day) if direct else None
        if direct and not isinstance(boundaries, Mapping):
            raise ValueError(f"Invalid share changes for {ticker}")
        # Only the native book query reads the complete dated source directly.
        # Check wrappers too, even if they return a cached native result.
        native = (isinstance(market, Market) and getattr(provider, "__self__", None) is market
                  and getattr(provider, "__func__", None) is Market.share_changes)
        if direct:
            boundaries = dict(boundaries)
            if any(type(ex) is not date or ex > day for ex in boundaries):
                raise ValueError(f"Invalid share boundary for {ticker} on {day}")
        if not native:
            # A blocked lookback can conceal a different confirmed change.
            # Only continue if the adapter supplies every disclosed boundary.
            try:
                inferred = _history_changes(market, ticker, start, days)
            except PendingAdjustment as exc:
                if (exc.complete is not True or not exc.changes
                        or None not in exc.changes.values()):
                    raise
                inferred = exc.changes
            if direct:
                def relevant(terms):
                    return {d: v for d, v in terms.items() if d > start}
                if relevant(boundaries) != relevant(inferred):
                    raise PendingAdjustment(f"Inconsistent share changes for {ticker} on {day}")
            else:
                boundaries = inferred
        if (market.status(ticker, day)["pending_adjustment"]
                and None not in boundaries.values()):
            raise PendingAdjustment(f"Corporate action lacks pending terms for {ticker} on {day}")
        factors = {}
        for ex, factor in boundaries.items():
            if type(ex) is not date or ex > day:
                raise ValueError(f"Invalid share boundary for {ticker} on {day}")
            if ex <= start:
                continue
            if factor is None:
                pending.add((ticker, ex))
            else:
                factors[ex] = factor
        # Withdrawn or revised terms need an exposure check after earlier
        # corrections have been replayed, even if the notice disappeared.
        for ex, old in applied.get(ticker, {}).items():
            if factors.get(ex) != old:
                pending.add((ticker, ex))
        if factors:
            changes[ticker] = factors
    return changes, pending


def _replay(days, trades, initial, fee_rate, changes, disputed):
    """Rebuild the live ledger and report from actual fills, never rerun a decision."""
    fills = defaultdict(list)
    for trade in trades:
        fills[trade.day].append(trade)
    account = Portfolio(initial, fee_rate)
    peak = previous = initial
    restated = []
    for row in days:
        for ticker in account.positions:
            if (ticker, row.day) in disputed:
                raise PendingAdjustment(f"Disputed share change for {ticker} on {row.day}")
            factor = changes.get(ticker, {}).get(row.day)
            if factor is not None:
                account.change_units(ticker, factor)
        for fill in fills[row.day]:
            account.trade(fill.ticker, fill.shares, fill.price)
        if account.cash != row.cash or account.fees != row.fees:
            raise ArithmeticError("Share reconciliation changed trading cash or fees")
        corrected = _snapshot(account, row.day, row.closes, previous, peak)
        restated.append(corrected)
        previous = corrected.equity
        peak = max(peak, previous)
    return account, restated, peak


@precision(128, exact=True)
def simulate(market, tickers, start, end, decide, *, cash, fee_rate="0.001",
             slippage_bps=0, initial_targets=None, intraday=False, pause_on_pending=False):
    """Pause across disclosed unit changes. Also skip late provisional exits if requested."""
    # The scenario runner shares the ledger types without the NSE publication.
    from data.cleaning import EVALUATION

    if start < EVALUATION:
        raise ValueError("Warm-up dates cannot be traded")
    if type(intraday) is not bool:
        raise ValueError("intraday must be a boolean")
    if type(pause_on_pending) is not bool:
        raise ValueError("pause_on_pending must be a boolean")
    symbols = tuple(tickers)
    if (not symbols or any(not isinstance(s, str) or not s or s != s.strip() for s in symbols)
            or len(set(symbols)) != len(symbols) or set(symbols) - set(market.universe)):
        raise ValueError("Select distinct tickers from the market universe")
    slip = number_of(slippage_bps) / 10000
    if not slip.is_finite() or not 0 <= slip < 1:
        raise ValueError("Slippage must be in [0, 10000) basis points")

    @precision()
    def read_targets(view=None):
        # Iterating a generator or a custom mapping executes strategy code.
        # Finish that work before restoring the ledger's exact context.
        targets = initial_targets if view is None else decide(view)
        checked = {}
        for symbol, target in (targets.items() if isinstance(targets, Mapping) else targets):
            if symbol in checked:
                raise ValueError(f"Duplicate target for {symbol}")
            if symbol not in symbols:
                raise ValueError(f"Invalid target for {symbol}")
            check_target(symbol, target)
            checked[symbol] = target
        return checked

    sessions = checked_sessions(market, start, end)
    if not sessions:
        raise ValueError("No trading sessions")
    session_set = set(sessions)
    account = Portfolio(cash, fee_rate)
    initial = peak = previous = account.cash
    days, trades, rejected = [], [], []
    first_held, applied, withdrawn = {}, {}, set()
    distributions = set()
    unresolved = set()
    deferred = set()
    held_from = {}
    paused = []
    # Only precommitted orders can fill before the first close.
    targets = {} if initial_targets is None else read_targets()
    previous_bars = {}
    for day in sessions:
        overnight = account.positions
        bars = {}
        for symbol in symbols:
            bar = daily_bar(market, symbol, day)
            if bar is not None:
                bars[symbol] = bar
        # Signals are fixed before today's bars are read. Fund buys with sales first.
        orders = sorted((target - account.quantity(s), s) for s, target in targets.items())
        funded = []
        available = account.cash
        for delta, symbol in orders:
            if not delta:
                continue
            bar = bars.get(symbol)
            reason = None
            if not permitted(market, symbol, day):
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

        # Check overnight exposure even when the position was sold at the open.
        for symbol in overnight:
            first_held.setdefault(symbol, days[-1].day)
            # Record the live holding interval before any retrospective replay.
            # A reconstructed residual must not look like an uninterrupted hold.
            if account.quantity(symbol):
                held_from.setdefault(symbol, days[-1].day)
            else:
                held_from.pop(symbol, None)
            if _check_carry(market, symbol, days[-1].day, day,
                            previous_bars.get(symbol), bars.get(symbol)):
                deferred.add((symbol, day))
        previous_bars = bars
        closes = {s: amount(b["close"]) for s, b in bars.items() if b["series"] == "EQ"}
        days.append(_snapshot(account, day, closes, previous, peak))
        # Today's open is already fixed. A newly confirmed change can affect
        # this close's decision and subsequent orders, even after an apparent exit.
        provisional = []
        if first_held:
            final = day == sessions[-1]
            changes, pending = _confirmed_changes(market, first_held, days, applied)
            for symbol, ex in deferred.copy():
                if (symbol, ex) not in pending:
                    if ex == day or ex not in changes.get(symbol, {}):
                        raise PendingAdjustment(f"Inconsistent share change for {symbol} on {ex}")
                    deferred.remove((symbol, ex))
            # Dropping a previously disclosed pending boundary is not confirmation.
            for symbol, ex in unresolved:
                if ex not in changes.get(symbol, {}) and (symbol, ex) not in pending:
                    withdrawn.add((symbol, ex))
            unresolved = pending.copy()
            withdrawn.update((s, ex) for s, ex in pending if ex in applied.get(s, {}))
            # A vanished notice may become relevant on a later replay if an
            # earlier confirmation restores shares. Retain the dispute.
            pending.update(withdrawn)
            for symbol, factors in changes.items():
                if not factors.keys() <= session_set:
                    raise ValueError(f"Non-session share change for {symbol}")
            if changes != applied:
                account, days, peak = _replay(days, trades, initial, fee_rate, changes, withdrawn)
                applied = changes
            # A disclosure resets the signal window today, but the claim
            # belongs to holders immediately before the actual ex-date.
            for symbol in first_held:
                status = market.status(symbol, day)
                dates = status.get("distribution_ex_dates", ())
                if (not isinstance(dates, (tuple, list))
                        or bool(dates) != status["distribution_reset"]
                        or any(type(ex) is not date or ex > day or
                               (ex >= sessions[0] and ex not in session_set) for ex in dates)):
                    raise ValueError(f"Missing or invalid distribution dates for {symbol} on {day}")
                distributions.update((symbol, ex) for ex in dates if first_held[symbol] < ex)
            for symbol, ex in sorted(distributions):
                if symbol in days[bisect_left(sessions, ex) - 1].positions:
                    raise ValueError(f"Unresolved distribution for {symbol} on {ex}")
            # A sale at the ex-date open still leaves an entitlement. An exit
            # before that date does not. Test the replayed prior close because
            # an earlier confirmed split may have restored a hidden position.
            for ticker, ex in sorted(pending):
                if ex not in session_set:
                    raise ValueError(f"Non-session share change for {ticker} on {ex}")
                prior = days[bisect_left(sessions, ex) - 1]
                if ticker not in prior.positions:
                    continue
                if final or (ticker, ex) in withdrawn:
                    raise PendingAdjustment(f"Unconfirmed share change for {ticker} on {ex}")
                if (ticker, ex) in deferred:
                    continue
                if held_from.get(ticker, day) < ex:
                    # A late notice can also suspend a continuously held lot.
                    # Decisions before disclosure stay exactly as they were.
                    deferred.add((ticker, ex))
                    continue
                if ticker in overnight or account.quantity(ticker):
                    raise PendingAdjustment(f"Unconfirmed share change for {ticker} on {ex}")
                provisional.append((ticker, ex))
        previous = days[-1].equity
        peak = max(peak, previous)
        if day != sessions[-1]:
            if deferred or (provisional and pause_on_pending):
                paused.append(day)
                targets = {}
                continue
            # The private journal drives later entitlement checks. Never give
            # callbacks references to its records, even nested frozen ones.
            row = days[-1]
            view = replace(row, pending_adjustments=tuple(provisional),
                           closes=MappingProxyType(dict(row.closes)),
                           positions=MappingProxyType({s: replace(p) for s, p in row.positions.items()}))
            targets = read_targets(view)
    return Result(initial, tuple(days), tuple(trades), tuple(rejected), tuple(paused))
