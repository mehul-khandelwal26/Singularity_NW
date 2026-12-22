from datetime import date

import pytest

from data.bhavcopy.validator import InvalidReport, validate

DAY = date(2021, 11, 30)


@pytest.mark.parametrize("modern,day", [(False, DAY), (True, date(2024, 7, 8))])
def test_headers(make_zip, modern, day):
    def reorder(table):
        return "\ufeff" + "\n".join(",".join(reversed(row.split(","))) + "," for row in table.splitlines())
    result = validate(make_zip(day, modern, change=reorder), day, 2)
    assert result.equities == result.rows == 2
    assert result.schema == ("udiff" if modern else "legacy")


@pytest.mark.parametrize("before,after,status", [
    ("CLOSE", "LAST", "SCHEMA_ERROR"),
    ("TOTTRDVAL", "OTHER", "SCHEMA_ERROR"),
    ("30-NOV", "29-NOV", "DATE_MISMATCH"),
    ("ABC1", "ABC0", "ROW_ERROR"),
    ("1100", "NaN", "ROW_ERROR"),
    ("100,", "1.5,", "ROW_ERROR"),
    (",12,", ",8,", "ROW_ERROR"),
])
def test_bad_row(make_zip, before, after, status):
    with pytest.raises(InvalidReport) as error:
        validate(make_zip(DAY, change=lambda t: t.replace(before, after, 1)), DAY, 1)
    assert error.value.status == status


def test_archive(make_zip):
    with pytest.raises(InvalidReport):
        validate(make_zip(DAY, name="../bad.csv"), DAY, 1)
    path = make_zip(DAY)
    with pytest.raises(InvalidReport, match="distinct EQ"):
        validate(path, DAY)
    for body in (path.read_bytes()[:-30], b"<html>error</html>", b""):
        path.write_bytes(body)
        with pytest.raises(InvalidReport):
            validate(path, DAY, 1)


def test_non_eq_retained(make_zip):
    path = make_zip(DAY, change=lambda t: t.replace(",EQ,", ",BE,", 1))
    result = validate(path, DAY, 1)
    assert (result.rows, result.equities) == (2, 1)
