from datetime import date
from decimal import Decimal as D
from fractions import Fraction

import pytest

from backtester.overnight import fraction_rate, get_legs, mark_origin, value_claims
from data.portfolio_terms import SCHEMES


def scheme(name):
    return next(s for s in SCHEMES if s.origin == name)


def bar(leg, price):
    return dict(close=price, volume=100, series="BE", symbol=leg.ticker, isin=leg.isin)


def test_vedanta_bundle_is_replaced_once(tmp_path):
    s = scheme("VEDL")
    before = date(2026, 4, 29)
    start, listing = date.fromisoformat(s.ex), date.fromisoformat(s.legs[0].listing)
    markets = {s.isin: {before: {"close": 140}, start: {"open": 100}}}
    items = []
    for leg in s.legs:
        markets[leg.isin] = {listing: bar(leg, 11)}
        items.append((start, s, leg, 5, Fraction(0)))
    marks = value_claims([start, listing], items, markets, {}, tmp_path)
    assert marks[start] == [0, 0, 200, 0]
    assert marks[listing] == [220, 0, 0, 0]


def test_coffee_legs_pay_different_rates_and_only_one_dividend(tmp_path):
    s = scheme("TATACOFFEE")
    start = date.fromisoformat(s.suspension)
    day = date(2024, 5, 24)
    a, b = s.legs
    data = {a.isin: {day: bar(a, 1000)}}
    items = [(start, s, a, 0, Fraction(5, 22)), (start, s, b, 1, Fraction(3, 11))]
    marks = value_claims([day], items, data, {day: {a.ticker: 8}}, tmp_path)
    assert marks[day] == [1000, D("574.155"), 0, 8]


def test_fraction_sale_month_never_uses_future_closes():
    data = {date(2022, 12, 5): {"close": 100}, date(2022, 12, 30): {"close": 200},
            date(2023, 1, 2): {"close": 5000}}
    assert fraction_rate("MINDTREE", "primary", date(2022, 12, 30), data)[0] is None
    assert fraction_rate("MINDTREE", "primary", date(2023, 1, 2), data)[0] == 150
    assert fraction_rate("TV18BRDCST", "primary", date(2024, 12, 19), {})[0] is None
    rate, _ = fraction_rate("TV18BRDCST", "primary", date(2024, 12, 20), {})
    assert rate == D(18985671) / 254110


def test_predecessor_conversion_is_separate_from_existing_lti(tmp_path):
    s = scheme("MINDTREE")
    start = date.fromisoformat(s.suspension)
    day = date(2023, 1, 31)
    leg, = s.legs
    price = dict(bar(leg, 80), symbol="LTIM")
    items = [(start, s, leg, 3, Fraction(13, 20))]
    data = {leg.isin: {day: price, date(2022, 12, 5): {"close": 100}}}
    assert value_claims([day], items, data, {day: {"LTI": 20}}, tmp_path)[day] == [240, 65, 0, 60]


@pytest.mark.parametrize("bad", [{"symbol": "OTHER"}, {"isin": "X"}, {"volume": 0}, {"series": "XX"}])
def test_bad_recipient_quotes_stop_valuation(tmp_path, bad):
    s = scheme("RELIANCE")
    leg, = s.legs
    day = date.fromisoformat(leg.listing)
    data = {leg.isin: {day: bar(leg, 200) | bad}}
    with pytest.raises(ValueError):
        value_claims([day], [(date.fromisoformat(s.ex), s, leg, 5, Fraction(0))], data, {}, tmp_path)


def test_marking_has_no_lookahead_or_unexplained_fallback():
    a, b, c = [date(2026, 12, i) for i in (8, 9, 10)]
    row = dict(ticker="SPICEJET", series="")
    previous = {}
    prices = {b: 80}
    assert mark_origin(dict(row, series="EQ", close=100), a, previous, prices) == (100, "NSE EQ", a)
    assert mark_origin(row, b, previous, prices) == (80, "BSE", b)
    assert mark_origin(row, c, previous, prices) == (80, "carried BSE", b)
    with pytest.raises(ValueError):
        mark_origin(row, a, previous, prices)
    with pytest.raises(ValueError):
        mark_origin(dict(row, ticker="OTHER"), c, previous, prices)


def test_missing_and_duplicate_legs_fail():
    s = scheme("VEDL")
    leg = s.legs[0]
    row = dict(event=s.event_id, leg=leg.leg_id, isin=leg.isin, ticker=s.origin,
               boundary=s.ex, whole=5, fraction="0")
    with pytest.raises(ValueError, match="Incomplete"):
        get_legs([row])
    with pytest.raises(ValueError, match="Duplicate"):
        get_legs([row, row])
