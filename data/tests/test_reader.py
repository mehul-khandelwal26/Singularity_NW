from datetime import date
from decimal import Decimal

import pytest

from data.bhavcopy.reader import read_observations
from data.observations import InvalidReport, Observation

DAY = date(2021, 11, 30)


@pytest.mark.parametrize("day,modern", [(DAY, False), (date(2024, 7, 8), True)])
def test_raw_mapping(make_zip, day, modern):
    def add_last(table):
        header, first, second = table.splitlines()
        last = "LastPric" if modern else "LAST"
        first = first.replace(",11,100,1100", ",11.1234567890123456789,100.0,1100.01")
        return f"{header},{last}\n{first},8\n{second},9"

    path = make_zip(day, modern, change=add_last)
    report, rows = read_observations(path, day, minimum=2)
    assert report.rows == report.equities == len(rows) == 2
    assert rows[0] == Observation(
        day, "ABC0", "EQ", "INE000A01004", Decimal("10"), Decimal("12"),
        Decimal("9"), Decimal("11.1234567890123456789"), 100, Decimal("1100.01"), "NSE"
    )
    assert type(rows[0].volume) is int


def test_non_eq_does_not_inherit_eq_rules(make_zip):
    def change(table):
        return table.replace("EQ,INE000A01004,10", "BE,,n/a", 1)

    path = make_zip(DAY, change=change)
    report, rows = read_observations(path, DAY, minimum=1)
    assert (report.rows, report.equities) == (2, 1)
    assert rows[0].series == "BE"
    assert rows[0].open is None
    assert rows[0].turnover == Decimal("1100")
    _, equities = read_observations(path, DAY, minimum=1, eq_only=True)
    assert equities == [rows[1]]


@pytest.mark.parametrize("before,after,status", [
    ("INE000A01012", "", "IDENTITY_REVIEW"),
    ("INE000A01012", "bad", "IDENTITY_REVIEW"),
    ("30-NOV", "29-NOV", "DATE_MISMATCH"),
    ("11,100,", "13,100,", "ROW_ERROR"),
    ("ABC1", "ABC0", "ROW_ERROR"),
    ("CLOSE", "LAST", "SCHEMA_ERROR"),
])
def test_reject_invalid_rows(make_zip, before, after, status):
    path = make_zip(DAY, change=lambda table: table.replace(before, after))
    with pytest.raises(InvalidReport) as error:
        read_observations(path, DAY, minimum=1)
    assert error.value.status == status


@pytest.mark.parametrize("options,status", [
    ({"name": "other.csv"}, "UNEXPECTED_MEMBER"),
    ({"modern": True}, "SCHEMA_REVIEW"),
    ({}, "LOW_COVERAGE"),
])
def test_no_partial_success(make_zip, options, status):
    with pytest.raises(InvalidReport) as error:
        read_observations(make_zip(DAY, **options), DAY)
    assert error.value.status == status
