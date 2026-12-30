"""Offline adversarial tests for the portfolio, feed and study contract."""
import hashlib
import random
from datetime import date
from decimal import Decimal as D, localcontext, ROUND_UP
from fractions import Fraction as F

import pytest

from backtester import lab, overnight, schema, verify
from backtester.engine import simulate
from backtester.hold import hold, write_table
from backtester.portfolio import Portfolio
from data import actions, dataset, snapshot
from data.market import Market
from data.share_basis import PendingAdjustment

DAYS = tuple(date(2024, 1, n) for n in (1, 2, 3, 4, 5, 8, 9))


def split(i=2, announce=2, confirm=4, **overrides):
    event = dict(category="split", security_id="A", eligible="True", status="ready",
                 ex_date=str(DAYS[i]), announcement=str(DAYS[announce]),
                 confirmation_session=str(DAYS[confirm]), series="EQ", identity="resolved",
                 review="", ratio="2:1", factor="2", old_face="10", new_face="5", source_id=str(i))
    return event | overrides


def bar(day, price=50):
    return dict(date=day, symbol="A", isin="A", security_id="A", volume=20, turnover=100,
                series="EQ", open=price, close=price, high=price, low=price)


def feed(events=(), days=DAYS, rows=None):
    grid = {("A", d): dict(schedule_permitted=True, restriction="", isin="A", symbol="A",
                           distribution_reset=False, pending_adjustment=False) for d in days}
    if rows is None:
        rows = [bar(d, 100 if i == 0 else 50) for i, d in enumerate(days)]
    return Market({"A": "A"}, days, rows, grid, events, [])


def play(events, orders):
    return simulate(feed(events), ["A"], DAYS[0], DAYS[-1],
                    lambda row: {"A": orders[row.day]} if row.day in orders else {},
                    initial_targets={"A": 5}, cash=1000, fee_rate=0)


@pytest.mark.parametrize("reenter", [False, True])
def test_dispute_after_exit(reenter):
    event = split(eligible="False", status="review", conflict_from=str(DAYS[5]))
    orders = {DAYS[0]: 0}
    if reenter:
        orders[DAYS[2]] = 3
    last = play([event], orders).days[-1]
    assert last.equity == 750 and last.cash == (600 if reenter else 750)
    assert (last.positions["A"].shares if last.positions else 0) == (3 if reenter else 0)
    with pytest.raises(PendingAdjustment):
        play([event], {DAYS[0]: 1})


def test_restored_residual_precedes_later_dispute():
    first = split(1, 4, 5)
    later = split(eligible="False", status="review", conflict_from=str(DAYS[5]))
    for events in ([later, first], [first, later]):
        with pytest.raises(PendingAdjustment, match="Disputed"):
            play(events, {DAYS[0]: 0})
    # Later event confirmed first. Once both are known the five remaining
    # original units are doubled on the second boundary.
    last = play([split(), first], {DAYS[0]: 0}).days[-1]
    assert last.positions["A"].shares == 10 and last.cash == 750


@pytest.mark.parametrize("n", [6, 7, 8])
def test_only_exchange_sessions_can_be_ex_dates(n, tmp_path):
    days = DAYS[:5] + DAYS[-1:]
    ex = date(2024, 1, n)
    with pytest.raises(ValueError, match="Non-session"):
        feed([split(ex_date=str(ex), confirm=6)], days)
    with pytest.raises(ValueError, match="Non-session"):
        hold(feed(days=days), ["A"], days[0], days[-1],
             {ex: [("A", "dividend", D(1), "d")]}, tmp_path)


def test_special_session_and_sunday_notice():
    sat = date(2024, 1, 6)
    m = feed([split(ex_date=str(sat), announcement="2024-01-07", confirm=6)],
             DAYS[:5] + (sat,) + DAYS[5:])
    assert m.share_changes("A", as_of=sat) == {}
    assert m.share_changes("A", as_of=DAYS[5]) == {sat: None}
    assert m.share_changes("A", as_of=DAYS[6]) == {sat: 2}


@pytest.mark.parametrize("prices", [(100, 100), (100, 1), (1, 100)])
def test_duplicate_before_indexing(prices):
    with pytest.raises(ValueError, match="Duplicate"):
        feed(rows=[bar(DAYS[0], p) for p in prices])


@pytest.mark.parametrize("bad", [dict(security_id="Z"), dict(isin="B"), dict(symbol="B"),
                                 dict(low=60), dict(volume=-1), dict(volume=True),
                                 dict(series="X"), dict(date=date(2024, 1, 7))])
def test_bad_market_row(bad):
    with pytest.raises(ValueError):
        feed(rows=[bar(DAYS[0]) | bad])


def test_bad_calendar_members_and_order():
    with pytest.raises(ValueError):
        feed(days=DAYS + DAYS[-1:])
    with pytest.raises(ValueError):
        feed(rows=[bar(DAYS[1]), bar(DAYS[0])])
    with pytest.raises(ValueError):
        Market({"A": "X", "B": "X"}, DAYS, [], {}, [], [])


@pytest.mark.parametrize("precision", [4, 28, 80])
def test_exact_cash_and_average_cost(precision):
    with localcontext() as context:
        context.prec, context.rounding = precision, ROUND_UP
        p = Portfolio("1e30", 0)
        p.trade("A", 1, 1)
        assert p.cash == 10**30 - 1
        p.trade("A", -1, 1)
        assert p.cash == 10**30
        rng = random.Random(92)
        p = Portfolio("1e30")
        cash, cost, qty = F(10**30), F(0), 0
        for _ in range(400):
            delta = rng.choice([n for n in range(-qty, 12) if n])
            price = rng.randrange(1, 500)
            cash -= price * delta + F(abs(delta)*price, 1000)
            if delta < 0:
                cost *= F(qty+delta, qty)
            else:
                cost += F(delta*price*1001, 1000)
            qty += delta
            p.trade("A", delta, price)
            assert F(p.cash) == cash and p.quantity("A") == qty
            assert abs(F(p.realized) - (cash+cost-10**30)) < F(1, 10**100)
        previous = p.cash, p.positions, p.fees
        with pytest.raises(ValueError):
            p.trade("A", 1, "1e-41")
        assert (p.cash, p.positions, p.fees) == previous


@pytest.mark.parametrize("bad", [dict(buy=1.5), dict(sell=4.5), dict(buy=True), dict(shares=True),
                                 dict(shares=-1), dict(shares=0), dict(shares="5"), dict(buy="2"),
                                 dict(buy=2, sell=2), dict(buy=3, sell=2), dict(sell=6),
                                 dict(buy=0), dict(cash=True), dict(fee_rate=False), dict(fee_rate=1)])
def test_invalid_lab_before_io(tmp_path, bad):
    with pytest.raises(ValueError):
        lab.exercise(tmp_path / "absent", **bad)


def test_first_and_last_day():
    rows = lab.exercise(lab.PRACTICE / "lab_prices.csv", buy=1, sell=5).splitlines()
    assert rows[0].split()[1:3] == ["5", "5"] and rows[-1].split()[1:3] == ["-5", "0"]


def test_verified_image_survives_replacement(tmp_path, monkeypatch):
    path = tmp_path / "nse.csv"
    original = b"SYMBOL,SERIES,PURPOSE,EX-DATE\nJIOFIN,EQ,Dividend - Rs 0.5 Per Share,11-Aug-2025\n"
    path.write_bytes(original.ljust(836111, b"\n"))
    monkeypatch.setattr(actions, "NSE", path)
    monkeypatch.setattr(actions, "NSE_SHA256", dataset.digest(path))
    real = snapshot.sha256

    def swap(data):
        result = real(data)
        path.write_bytes(original.replace(b"0.5", b"999"))
        return result

    monkeypatch.setattr(snapshot, "sha256", swap)
    assert overnight.supplementary_income({})[date(2025, 8, 11)]["JIOFIN"] * 5 == D("2.5")
    assert b"999" in path.read_bytes()
    with pytest.raises(ValueError):
        overnight.supplementary_income({})


def test_publication_images_are_per_load(tmp_path):
    path = tmp_path / "universe.csv"
    path.write_bytes(b"ticker\nA\n")
    with snapshot.publication():
        assert dataset.digest(path) == hashlib.sha256(path.read_bytes()).hexdigest()
        path.write_bytes(b"ticker\nB\n")
        assert actions.read(path) == [{"ticker": "A"}]
    assert actions.read(path) == [{"ticker": "B"}]


def test_notice_timing_and_exact_comparison():
    m = feed()
    window = list(map(str, DAYS[:3]))
    prices = {(d, "A"): dict(close=p, volume=2) for d, p in zip(window, (100, 50, 50))}

    def decide(*events):
        return verify.target(window, "A", prices, events, m)

    assert decide(split(1, 1, 2)) == "0"
    prices[window[-1], "A"]["close"] = "50.000000000000000001"
    assert decide(split(1, 1, 2)) == "5"
    assert decide(split(1, 2, 3)) == "0"
    assert decide(split(1, 1, 3)) == ""
    assert decide(split(1, 1, 2, conflict_from=window[-1])) == ""
    assert decide(dict(category="demerger", ex_date=window[1], information_from=window[2])) == ""
    prices[str(DAYS[3]), "A"] = dict(close=999, volume=10)
    assert decide(split(1, 1, 2)) == "5"
    prices[window[-1], "A"]["volume"] = 0
    assert decide() == ""
    del prices[window[1], "A"]
    assert decide() == ""


@pytest.mark.parametrize("correct,bad", [("0", "5"), ("5", "0"), ("", "0"), ("0", "")])
def test_false_signals_and_dates(tmp_path, correct, bad):
    days = list(map(str, DAYS[2:6]))
    prices = {(d, "A"): dict(close=100, volume=10) for d in days}
    if correct == "5":
        prices[days[2], "A"]["close"] = 101
    if not correct:
        del prices[days[1], "A"]

    def check(decision, execution, value):
        write_table(tmp_path / "signals.csv", schema.HEADERS["signals.csv"],
                    [(decision, execution, "A", value)])
        verify.check_signals(tmp_path, prices, feed(), {"A": []}, days, 3)

    check(days[2], days[3], correct)
    for row in [(days[2], days[3], bad), (days[3], days[3], correct), (days[2], days[2], correct)]:
        with pytest.raises(ValueError, match="Incorrect signal"):
            check(*row)


def test_every_required_path_and_header(tmp_path):
    for name, header in schema.HEADERS.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        write_table(path, header, [])
    for name in ("summary.json", "equity.svg"):
        (tmp_path / name).touch()
    schema.inventory(tmp_path)
    for path in list(tmp_path.rglob("*")):
        moved = path.rename(path.with_name("unexpected"))
        with pytest.raises(ValueError, match="Missing"):
            schema.inventory(tmp_path)
        moved.rename(path)
    for name, header in schema.HEADERS.items():
        path = tmp_path / name
        for malformed in (header.split()[1:], header.split()+[header.split()[0]], []):
            path.write_text(",".join(malformed))
            with pytest.raises(ValueError, match="columns"):
                schema.inventory(tmp_path)
        write_table(path, header, [])


@pytest.mark.parametrize("bad", [None, "", True, False, "NaN", "Infinity", "0", 1.0])
def test_required_metric(bad):
    with pytest.raises(ValueError):
        verify.check_metrics({"win_rate": bad}, {"win_rate": D(1)}, "test")
    with pytest.raises(ValueError, match="Missing"):
        verify.check_metrics({}, {"win_rate": None}, "test")
    verify.check_metrics({"win_rate": None}, {"win_rate": None}, "test")


@pytest.mark.parametrize("bad", ['{"a":1,"a":2}', '{"a":NaN}', '{"a":Infinity}', '{"a":1.0}'])
def test_malformed_json(tmp_path, bad):
    path = tmp_path / "summary.json"
    path.write_text(bad)
    with pytest.raises(ValueError, match="Duplicate|Unexpected"):
        schema.summary(path)


def test_period_continuity(tmp_path):
    days = ["2023-12-29", "2024-01-01", "2025-01-01"]
    balances = [D(110), D(121), D(121)]
    rows = [[label, day, day, 1, start, end, end/start-1]
            for label, day, start, end in zip(("build", "validation", "test"), days,
                                             [D(100), *balances[:-1]], balances)]
    path = tmp_path / "periods.csv"
    for i in range(7):
        write_table(path, schema.STRATEGY["periods"], rows)
        verify.check_periods(tmp_path, days, balances, D(100))
        changed = [row.copy() for row in rows]
        changed[1][i] = "0"
        write_table(path, schema.STRATEGY["periods"], changed)
        with pytest.raises(ValueError, match="Incorrect period"):
            verify.check_periods(tmp_path, days, balances, D(100))



def test_bundle_metadata_and_settlement(tmp_path, monkeypatch):
    """Tiny two-session market with a retained parent and an unlisted successor."""
    from data.portfolio_terms import SCHEMES

    scheme = next(s for s in SCHEMES if s.origin == "RELIANCE")
    sym = scheme.origin
    first, ex = date(2023, 7, 19), date.fromisoformat(scheme.ex)
    rows = [dict(bar(day, px), security_id=sym, symbol=sym, isin=scheme.isin)
            for day, px in [(first, 100), (ex, 90)]]
    grid = {(sym, day): dict(schedule_permitted=True, restriction="") for day in (first, ex)}
    market = Market({sym: sym}, [first, ex], rows, grid, [], [])
    prices = {(str(r["date"]), sym): r for r in rows}
    raw = {scheme.isin: {r["date"]: r for r in rows}, scheme.legs[0].isin: {}}
    monkeypatch.setattr(verify, "supporting_prices", lambda: raw)
    monkeypatch.setattr(verify, "supplementary_income", lambda events: {})
    folder = tmp_path / "hold_all"
    terms = {ex: [(sym, "demerger", scheme, scheme.event_id)]}
    strict = hold(market, [sym], first, ex, terms, folder, cash=1000)
    model = dict(basis="modeled economic value, not confirmed settlement", sessions=2,
                 final="999.5", total_return="-0.0005", max_drawdown="0.0005",
                 recipient_income="0", fractions="0", ending_whole_value="0",
                 ending_excluding_fractions_and_stale="999.5", stale_at_end="0",
                 pending_group_value="50", gap_marks={}, claims=1)
    summary = dict(first=str(first), last=str(ex), cash=1000, shares=5, sessions=2,
                   hold_all=strict, overnight_all=model)
    write_table(folder / "modeled_equity.csv", schema.MODEL["modeled_equity"], [
        [first, "499.5", 500, 0, 0, 0, 0, 0, 0, "999.5", "-0.0005", "0.0005"],
        [ex, "499.5", 450, 0, 0, 0, 50, 0, 0, "999.5", 0, "0.0005"]])
    for name in ("gap_marks", "recipient_income"):
        write_table(folder / (name + ".csv"), schema.MODEL[name], [])
    good = [ex, sym, scheme.event_id, "bundle", "", 5, "", 10, 50, 0, "prelisting group estimate"]

    def check(record):
        for name in ("claim_marks", "ending_claims"):
            write_table(folder / (name + ".csv"), schema.CLAIM, [record])
        verify.check_overnight(folder, prices, summary, market=market, symbols={sym}, terms=terms)

    check(good)
    for i, wrong in enumerate([first, "INFY", "fake", "primary", "fake", 6, "99/100", 11, 55, 1, "confirmed"]):
        changed = good.copy()
        changed[i] = wrong
        with pytest.raises(ValueError):
            check(changed)
    for field, wrong in [("basis", "confirmed cash"), ("gap_marks", {"BSE": 1})]:
        with pytest.raises(ValueError, match="valuation basis"):
            with monkeypatch.context() as mp:
                mp.setitem(model, field, wrong)
                check(good)


def test_bse_replacement(tmp_path, monkeypatch):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from backtester import bse

    folder = tmp_path / "revision"
    folder.mkdir()
    path = folder / "bse_2024.parquet"
    pq.write_table(pa.Table.from_pylist([dict(date=DAYS[0], isin="INE285B01017",
                                              symbol="SPICEJET", volume=3, close=20)]), path)
    tail = tmp_path / "500285.csv"
    tail.write_bytes(b"date,close\n2024-01-02,30\n")
    monkeypatch.setattr(bse, "FOLDER", folder)
    monkeypatch.setattr(bse, "FILES", {2024: (path.stat().st_size, dataset.digest(path))})
    original = bse.verified

    def swap(p, size, digest):
        if p == tail:
            size, digest = p.stat().st_size, dataset.digest(p)
        checked = original(p, size, digest)
        p.write_bytes(b"date,close\n2024-01-02,999\n")
        return checked

    monkeypatch.setattr(bse, "verified", swap)
    assert bse.prices() == {DAYS[0]: 20, DAYS[1]: 30}
    with pytest.raises(ValueError, match="Unverified"):
        bse.prices()
