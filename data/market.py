"""Session queries over one verified offline publication."""
from bisect import bisect_left, bisect_right
from datetime import date

from . import actions, adjustments, dataset, portfolio_events, snapshot, tejhq, universe
from .bhavcopy.calendar import FIRST
from .share_basis import ShareBasis


class Market:
    """Frozen tickers are lookup keys. Only dated bars identify the trading line."""

    def __init__(self, members, days, bars, grid, events, schemes):
        self._keys = {ticker: key for key, ticker in members.items()}
        self._days = tuple(days)
        if not members or len(self._keys) != len(members) or any(
                not isinstance(x, str) or not x.strip() for x in (*members, *self._keys)):
            raise ValueError("Expected distinct securities and frozen tickers")
        sessions = set(self._days)
        if (not sessions or any(type(d) is not date for d in sessions)
                or self._days != tuple(sorted(sessions))):
            raise ValueError("Expected distinct ordered sessions")
        events = tuple(dict(e) for e in events)
        self._grid = grid
        self._sessions = sessions
        self._raw = {}
        for bar in bars:
            # Whitelist original fields. Never expose final factors, aliases,
            # retrospective reviews or future action references in a signal.
            row = {name: bar[name] for name in tejhq.COLUMNS}
            row["security_id"] = bar["security_id"]
            key = row["security_id"], row["date"]
            if key in self._raw:
                raise ValueError(f"Duplicate observation {key}")
            if key[0] not in members or key[1] not in sessions or key not in grid:
                raise ValueError(f"Unexpected observation {key}")
            cell = grid[key]
            if (not cell.get("observed", True) or row["series"] not in ("EQ", "BE")
                    or any(not row[k] or row[k] != cell.get(k, row[k])
                           for k in ("symbol", "isin", "series"))):
                raise ValueError(f"Inconsistent observation {key}")
            self._raw[key] = row
        flags = adjustments.economic_flags(events, schemes, self._keys)
        self._book = ShareBasis(self._raw.values(), events, self._days[-1], flags, members, sessions=self._days)
        self._changes = [event for event in events
                         if event["eligible"] == "True" or event.get("conflict_from")]

    @property
    def universe(self):
        return tuple(self._keys)

    def sessions(self, start, end):
        if type(start) is not date or type(end) is not date or not FIRST <= start <= end <= self._days[-1]:
            raise ValueError(f"Expected dates within {FIRST} to {self._days[-1]}")
        return self._days[bisect_left(self._days, start):bisect_right(self._days, end)]

    def _session(self, ticker, day):
        if ticker not in self._keys:
            raise ValueError(f"Unknown frozen ticker {ticker}")
        if type(day) is not date or not FIRST <= day <= self._days[-1]:
            raise ValueError("Outside provider coverage")
        key = self._keys[ticker]
        if day not in self._sessions or (key, day) not in self._grid:
            raise ValueError(f"No exchange session on {day}")
        return key

    def _close(self, ticker, day, opening):
        key = self._session(ticker, day)
        if type(opening) is not bool:
            raise ValueError("Expected a boolean opening flag")
        if opening:
            index = bisect_left(self._days, day)
            if index == 0:
                raise ValueError("No preceding close in coverage")
            day = self._days[index - 1]
        return key, day

    def schedule(self, ticker, day):
        """Current session's schedule only. No same-day market information."""
        key = self._session(ticker, day)
        row = self._grid[key, day]
        return dict(schedule_permitted=row["schedule_permitted"], restriction=row["restriction"])

    def trading_symbol(self, ticker, day):
        """Resolve a frozen key to its dated exchange symbol."""
        key = self._session(ticker, day)
        return self._raw.get((key, day), {}).get("symbol")

    def status(self, ticker, day, *, opening=False):
        key, close = self._close(ticker, day, opening)
        row = self._grid[key, close]
        status = {name: value for name, value in row.items() if name != "security_id"}
        if "distribution_ex_dates" in status:
            dates = status["distribution_ex_dates"]
            if not isinstance(dates, (list, tuple)):
                raise ValueError(f"Invalid distribution dates for {ticker} on {close}")
            status["distribution_ex_dates"] = tuple(dates)
        return status

    def ready(self, ticker, day, lookback, *, opening=False):
        status = self.status(ticker, day, opening=opening)
        field = f"ready_{lookback}"
        if type(lookback) is not int or field not in status:
            raise ValueError("Lookback was not published")
        return status[field]

    def history(self, ticker, start, *, as_of, adjusted=False, opening=False):
        """Actual rows only. Raw includes BE, as-of adjusted history is EQ only."""
        key, close = self._close(ticker, as_of, opening)
        days = self.sessions(start, close)
        if type(adjusted) is not bool:
            raise ValueError("Expected a boolean adjusted flag")
        if adjusted:
            return self._book.history(key, start=start, as_of=close)
        result = []
        for day in days:
            row = self._raw.get((key, day))
            if row:
                original = row.copy()
                del original["security_id"]
                original["ticker"] = original.pop("symbol")
                result.append(original)
        return result

    def share_changes(self, ticker, *, as_of, opening=False):
        """Map disclosed ex-dates to confirmed factors, or None while pending."""
        key, close = self._close(ticker, as_of, opening)
        return self._book.changes_as_of(key, as_of=close)

    def events(self, ticker, *, as_of, opening=False):
        """Cumulative disclosed portfolio terms and confirmed share changes."""
        key, close = self._close(ticker, as_of, opening)
        result = []
        for item in portfolio_events.events_as_of(close):
            if item["origin"] == key:
                result.append(item)
        for event in self._changes:
            if event["security_id"] != key:
                continue
            ex = date.fromisoformat(event["ex_date"])
            notice = event["source_id"], event.get("component")
            if self._book.confirmed(key, ex, as_of=close, notice=notice):
                result.append(dict(event_id=event["source_id"], category=event["category"],
                                   ex_date=event["ex_date"], factor=event["factor"]))
        return result


@snapshot.publication()
def load():
    folder, pointer, summary, audit = dataset.sources()
    snapshot = dataset.EXPORTS / folder.name
    manifest = dataset.read_json(snapshot / "manifest.json")
    if (manifest["cleaning"] != pointer or manifest["universe_sha256"] != dataset.digest(universe.OUTPUT)
            or manifest["prices_sha256"] != dataset.digest(dataset.OUTPUT)
            or manifest["prices_sha256"] != dataset.digest(snapshot / "prices.csv")
            or manifest["rows"] != summary["series"]["EQ"] or manifest["basis"] != "raw EQ"):
        raise ValueError("Stale or corrupt final dataset")
    members, days, bars, grid = dataset.read_tables(folder, summary)
    # Older publications only stored the signal reset flag. Recover the
    # entitlement dates from the matching, pinned portfolio publication.
    if any(cell.get("distribution_reset") and "distribution_ex_dates" not in cell
           for cell in grid.values()):
        source, _ = dataset.checked(portfolio_events.OUTPUT, summary["inputs"]["portfolio"],
                                    ("portfolio_events.csv",))
        for item in actions.read(source / "portfolio_events.csv"):
            if item["category"] != "demerger" or item["isin"] not in members:
                continue
            ex = date.fromisoformat(item["ex_date"])
            i = bisect_left(days, max(ex, date.fromisoformat(item["information_from"])))
            if i < len(days):
                cell = grid[item["isin"], days[i]]
                if not cell["distribution_reset"]:
                    raise ValueError("Distribution disclosure disagrees with coverage")
                cell.setdefault("distribution_ex_dates", []).append(ex)
        if any(c.get("distribution_reset") and not c.get("distribution_ex_dates") for c in grid.values()):
            raise ValueError("Distribution reset without an entitlement date")
    events = actions.read(audit / "corporate_actions_normalized.csv")
    schemes = actions.read(audit / "scheme_relationships.csv")
    return Market(members, days, bars, grid, events, schemes)
