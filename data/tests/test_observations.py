"""Synthetic checks for the common raw observation contract."""

from datetime import date
from decimal import Decimal
from typing import get_type_hints

import pytest

from data.bhavcopy.validator import validate
from data.observations import InvalidReport, Observation, validate_observations

DAY = date(2021, 11, 30)
NEXT_DAY = date(2021, 12, 1)
ROW = Observation(DAY, "ABC", "EQ", "INE000A01004", 10.25, 12.0, 9.0, 11.0,
                  100, 1050.25, "TejHQ")


def test_schema_and_raw_precision():
    assert Observation._fields == (
        "date", "ticker", "series", "isin", "open", "high", "low", "close",
        "volume", "turnover", "source",
    )
    types = get_type_hints(Observation)
    assert types["date"] is date
    assert types["ticker"] is types["series"] is str
    assert types["isin"] == str | None
    assert types["volume"] == int | None
    for field in ("open", "high", "low", "close", "turnover"):
        assert types[field] == Decimal | float | int | None

    price = Decimal("10.00000000000000000001")
    turnover = Decimal("1000.000000000000000001")
    nse = ROW._replace(source="NSE", open=price, high=price, low=price,
                       close=price, turnover=turnover)
    validate_observations([ROW, nse])
    assert nse.open.as_tuple() == price.as_tuple()
    assert nse.turnover.as_tuple() == turnover.as_tuple()
    assert ROW.open == 10.25
    assert ROW.volume == 100


def test_separate_sources_and_days():
    nse = ROW._replace(source="NSE")
    validate_observations(iter([ROW, nse, ROW._replace(date=NEXT_DAY),
                                nse._replace(date=NEXT_DAY, ticker="NEW")]))


def test_duplicate_across_interleaved_sources():
    rows = [ROW, ROW._replace(source="NSE"), ROW._replace(isin="INE000A01012")]
    with pytest.raises(InvalidReport, match="Repeated EQ symbol ABC at row 3") as error:
        validate_observations(rows)
    assert error.value.status == "ROW_ERROR"


def test_shared_isin():
    with pytest.raises(InvalidReport, match="shared by ABC and XYZ") as error:
        validate_observations([ROW, ROW._replace(ticker="XYZ")])
    assert error.value.status == "IDENTITY_REVIEW"


def test_revisiting_an_earlier_day_cannot_hide_duplicates():
    with pytest.raises(InvalidReport, match="Out-of-order date"):
        validate_observations([ROW, ROW._replace(date=NEXT_DAY), ROW])


def test_non_eq_skips_eq_rules():
    other = ROW._replace(series="BE", isin=None, close=None)
    validate_observations([other, ROW])


@pytest.mark.parametrize("field,value,status", [
    ("ticker", None, "ROW_ERROR"), ("ticker", " ", "ROW_ERROR"),
    ("series", "", "ROW_ERROR"), ("series", None, "ROW_ERROR"),
    ("series", "EQ ", "ROW_ERROR"), ("series", "Eq", "SERIES_REVIEW"),
    ("isin", None, "IDENTITY_REVIEW"), ("isin", "", "IDENTITY_REVIEW"),
    ("isin", "invalid", "IDENTITY_REVIEW"), ("isin", "INE000A01005", "IDENTITY_REVIEW"),
    ("source", "unknown", "ROW_ERROR"), ("date", None, "ROW_ERROR"),
])
def test_invalid_identity(field, value, status):
    with pytest.raises(InvalidReport) as error:
        validate_observations([ROW._replace(**{field: value})])
    assert error.value.status == status


@pytest.mark.parametrize("field", ["open", "high", "low", "close", "volume", "turnover"])
@pytest.mark.parametrize("value", [None, float("nan"), float("inf"), Decimal("-Infinity")])
def test_missing_or_nonfinite(field, value):
    with pytest.raises(InvalidReport, match="Invalid numeric field") as error:
        validate_observations([ROW._replace(**{field: value})])
    assert error.value.status == "ROW_ERROR"


@pytest.mark.parametrize("changes", [
    {"low": 0}, {"low": -1}, {"high": 8}, {"open": 8}, {"open": 13},
    {"close": 8}, {"close": 13}, {"volume": -1}, {"volume": 1.5},
    {"volume": Decimal("1.000000000000000000001")}, {"turnover": -0.01},
])
def test_financial_bounds(changes):
    with pytest.raises(InvalidReport, match="Invalid EQ values") as error:
        validate_observations([ROW._replace(**changes)])
    assert error.value.status == "ROW_ERROR"


def test_inclusive_bounds_and_zero_volume():
    validate_observations([ROW._replace(open=ROW.low, close=ROW.high, volume=0, turnover=0)])


def test_stream_stops_at_first_bad_row():
    def rows():
        yield ROW._replace(high=None)
        pytest.fail("Read beyond the first invalid observation")

    with pytest.raises(InvalidReport, match="row 1"):
        validate_observations(rows())


@pytest.mark.parametrize("quantity", ["0", "100.0"])
def test_whole_csv_quantity(make_zip, quantity):
    def change(table):
        return table.replace(",100,", f",{quantity},")

    assert validate(make_zip(DAY, change=change), DAY, 2).equities == 2


def test_archive_identity_error_precedes_numeric_error(make_zip):
    def break_both_fields(table):
        return table.replace("ABC1,EQ,INE000A01012,10", "ABC0,EQ,INE000A01012,NaN")

    with pytest.raises(InvalidReport, match="Repeated EQ symbol ABC0 at row 3"):
        validate(make_zip(DAY, change=break_both_fields), DAY, 1)
