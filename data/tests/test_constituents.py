from decimal import Decimal
from zipfile import ZipFile

import pytest

from data.constituents import START, CUTOFF, REPORTS, audit, read_snapshot
from data.observations import Observation

MEMBERS = {"ABC": {"ticker": "ABC", "close": Decimal("10")}}
LAST = Observation(CUTOFF, "ABC", "EQ", "INE002A01018", 10, 10, 10, 10, 1, 10, "TejHQ")
FIRST = LAST._replace(date=START)
DAYS = {START, CUTOFF}


def test_identity_change():
    old = FIRST._replace(isin="INE009A01021")
    result = audit(MEMBERS, [old, LAST], DAYS)[0]
    assert result["review"] == "ISIN change"
    assert result["cutoff_isin"] == LAST.isin


def test_alias_not_combined():
    old = FIRST._replace(ticker="OLD")
    result = audit(MEMBERS, [old, LAST], DAYS)[0]
    assert result["other_tickers"] == "OLD"
    assert result["review"] == "shared ISIN"
    assert result["eq"] == result["absent"] == 1


def test_series_and_close():
    other = FIRST._replace(ticker="OTHER", isin="INE009A01021")
    result = audit(MEMBERS, [other, FIRST._replace(series="BE"), LAST._replace(close=11)], DAYS)[0]
    assert result["be"] == result["eq"] == 1
    assert result["absent"] == 0
    assert result["review"] == "close mismatch"


def test_missing_cutoff():
    other = LAST._replace(ticker="OTHER", isin="INE009A01021")
    assert audit(MEMBERS, [FIRST, other], DAYS)[0]["review"] == "missing cutoff"


@pytest.mark.parametrize("rows, message", [
    ([FIRST], "missing EQ"),
    ([FIRST, LAST, LAST], "Ambiguous"),
    ([FIRST, LAST._replace(isin=None)], "Invalid identity"),
])
def test_invalid_history(rows, message):
    with pytest.raises(ValueError, match=message):
        audit(MEMBERS, rows, DAYS)


def test_duplicate_identity():
    other = LAST._replace(ticker="OTHER")
    members = dict(MEMBERS, OTHER={"ticker": "OTHER", "close": Decimal("10")})
    with pytest.raises(ValueError, match="Duplicate cutoff"):
        audit(members, [FIRST, LAST, other], DAYS)


def test_changed_report(tmp_path):
    path = tmp_path / "reports.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr(next(iter(REPORTS)), b"changed")
    with pytest.raises(ValueError, match="Report changed"):
        read_snapshot(path)


def test_wrapped_company_name():
    from data.constituents import page_rows

    class Page:
        def extract_words(self):
            cells = [
                (400, 56, "Constituents of NIFTY 100 November 30, 2021"),
                (105, 138, "Example"), (28, 144, "ABC"), (230, 144, "IT"),
                (420, 144, "10.00"), (490, 144, "800"), (554, 144, "0.25"),
                (105, 149, "Ltd."), (23, 762, "Disclaimer:"),
            ]
            return [dict(x0=x, top=y, text=text) for x, y, text in cells]

    row, = page_rows(Page(), "NIFTY 100")
    assert row["name"] == "Example Ltd."
    assert row["industry"] == "IT"
    assert row["weight_pct"] == Decimal("0.25")
