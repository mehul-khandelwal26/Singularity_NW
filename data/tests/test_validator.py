from datetime import date

import pytest

from data.bhavcopy.validator import InvalidReport, valid_isin, validate

DAY = date(2021, 11, 30)


@pytest.mark.parametrize("modern,day", [(False, DAY), (True, date(2024, 7, 8))])
def test_headers(make_zip, modern, day):
    def reorder(table):
        rows = []
        for row in table.splitlines():
            columns = row.split(",")
            columns.reverse()
            rows.append(",".join(columns) + ",")
        return "\ufeff" + "\n".join(rows)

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
    def change_first_field(table):
        return table.replace(before, after, 1)

    with pytest.raises(InvalidReport) as error:
        path = make_zip(DAY, change=change_first_field)
        validate(path, DAY, 1)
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


@pytest.mark.parametrize("series", ["eq", "Eq", "eQ"])
def test_mixed_case_eq_cannot_skip_checks(make_zip, series):
    path = make_zip(DAY, change=lambda t: t.replace(",EQ,", f",{series},", 1))
    with pytest.raises(InvalidReport, match="Unexpected series"):
        validate(path, DAY, 1)


def test_row_failure_precedes_schema_review(make_zip):
    path = make_zip(DAY, modern=True, change=lambda t: t.replace("INE", "!", 1))
    with pytest.raises(InvalidReport) as error:
        validate(path, DAY, 1)
    assert error.value.status == "IDENTITY_REVIEW"


@pytest.mark.parametrize("day,modern", [
    (DAY, True), (date(2024, 7, 7), True), (date(2024, 7, 8), False)
])
def test_unexpected_schema(make_zip, day, modern):
    with pytest.raises(InvalidReport) as error:
        validate(make_zip(day, modern), day, 2)
    assert error.value.status == "SCHEMA_REVIEW"
    assert str(day) in str(error.value)


def test_last_legacy_session(make_zip):
    day = date(2024, 7, 5)
    assert validate(make_zip(day), day, 2).schema == "legacy"


def replace_isin(table, value):
    header, first, second = table.splitlines()
    fields = second.split(",")
    fields[3] = first.split(",")[3] if value is None else value
    return "\n".join([header, first, ",".join(fields)])


@pytest.mark.parametrize("value", ["", "IN1", "1N0000000000", "IN000000000X",
                                   "IN0000-00000", "US0378331006", None])
def test_identity_review(make_zip, value):
    path = make_zip(DAY, change=lambda table: replace_isin(table, value))
    with pytest.raises(InvalidReport) as error:
        validate(path, DAY, 2)
    assert error.value.status == "IDENTITY_REVIEW"
    assert "row 3" in str(error.value)
    if value is None:
        assert "ABC0 and ABC1" in str(error.value)


def test_identity_scope(make_zip):
    assert valid_isin("US0378331005")
    assert valid_isin("INE002A01018")
    assert validate(make_zip(DAY), DAY, 2).rows == 2
    other = date(2021, 11, 29)
    path = make_zip(other, change=lambda t: t.replace("ABC0", "OLD"))
    assert validate(path, other, 2).rows == 2

    def non_eq_without_isin(table):
        table = replace_isin(table, "")
        return table.replace("ABC1,EQ", "ABC1,BE")

    path = make_zip(DAY, change=non_eq_without_isin)
    assert validate(path, DAY, 1).equities == 1
