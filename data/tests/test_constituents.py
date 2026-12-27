import csv
import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pytest

from data.constituents import (
    START, CUTOFF, REPORTS, audit, page_rows, print_summary, read_snapshot, write_csv,
)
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


@pytest.mark.parametrize("wrap_name", [False, True])
def test_wrapped_industry_stays_with_its_row(wrap_name):
    class Page:
        def extract_words(self):
            cells = [
                (400, 56, "Constituents of NIFTY 100 November 30, 2021"),
                (230, 138, "MEDIA AND"), (28, 144, "ABC"),
                (420, 144, "10.00"), (490, 144, "800"), (554, 144, "0.25"),
                (230, 149, "PUBLISHING"),
                (28, 167, "NEXT"), (105, 167, "Next Ltd."), (230, 167, "IT"),
                (420, 167, "7.50"), (490, 167, "600"), (554, 167, "0.15"),
            ]
            if wrap_name:
                cells.extend([(105, 138, "Example"), (105, 149, "Ltd.")])
            else:
                cells.append((105, 144, "Example Ltd."))
            return [dict(x0=x, top=y, text=text) for x, y, text in cells]

    first, second = page_rows(Page(), "NIFTY 100")
    assert first["industry"] == "MEDIA AND PUBLISHING"
    assert first["name"] == "Example Ltd."
    assert second["industry"] == "IT"
    assert second["name"] == "Next Ltd."


def test_unknown_series_cannot_disappear_from_counts():
    other = FIRST._replace(ticker="OTHER", isin="INE009A01021")
    with pytest.raises(ValueError, match="Unexpected series 'XX': ABC 2021-09-02"):
        audit(MEMBERS, [other, FIRST._replace(series="XX"), LAST], DAYS)


def test_known_series_and_absences_account_for_every_session():
    middle = START + timedelta(days=1)
    gap = middle + timedelta(days=3)
    sessions = DAYS | {middle, gap}
    others = [FIRST._replace(ticker="OTHER", date=day) for day in (START, middle, gap)]
    rows = [FIRST._replace(series="BE"), FIRST._replace(date=middle, series="BZ"), LAST]
    result, = audit(MEMBERS, rows + others, sessions)
    assert [result[key] for key in ("eq", "be", "bz", "absent")] == [1, 1, 1, 1]
    assert not result["full_eq"]
    periods = json.loads(result["identity_periods"])
    assert [p["sessions"] for p in periods if p["ticker"] == "ABC"] == [2, 1]


def test_coverage_summary_separates_isin_changes_from_close_mismatches(capsys):
    changed = FIRST._replace(isin="INE009A01021")
    flagged, = audit(MEMBERS, [LAST, changed], DAYS)
    mismatch, = audit(MEMBERS, [FIRST, LAST._replace(close=11)], DAYS)
    assert flagged["full_eq"] and flagged["identity_review"]
    assert mismatch["full_eq"] and not mismatch["identity_review"]
    assert json.loads(flagged["identity_periods"]) == [
        dict(ticker="ABC", isin=changed.isin, first=str(START), last=str(START), sessions=1),
        dict(ticker="ABC", isin=LAST.isin, first=str(CUTOFF), last=str(CUTOFF), sessions=1),
    ]
    print_summary([flagged, mismatch])
    output = capsys.readouterr().out
    assert "Full EQ coverage by ticker: 2" in output
    assert "Full EQ coverage with identity flags: 1" in output
    assert "Full EQ coverage without identity flags: 1" in output


def test_alias_periods_are_evidence_only(tmp_path):
    old = FIRST._replace(ticker="OLD")
    result, = audit(MEMBERS, [old, LAST], DAYS)
    output = tmp_path / "audit.csv"
    write_csv(output, [result])
    with output.open(encoding="utf-8", newline="") as stream:
        saved, = csv.DictReader(stream)
    assert saved["identity_review"] == "True"
    assert saved["eq"] == saved["absent"] == "1"
    assert json.loads(saved["identity_periods"]) == [
        dict(ticker="OLD", isin=LAST.isin, first=str(START), last=str(START), sessions=1),
        dict(ticker="ABC", isin=LAST.isin, first=str(CUTOFF), last=str(CUTOFF), sessions=1),
    ]


def test_later_observation_rejected_even_with_bad_calendar():
    later = CUTOFF + timedelta(days=1)
    with pytest.raises(ValueError, match="Unexpected observation on 2021-12-01"):
        audit(MEMBERS, [FIRST, LAST, LAST._replace(date=later)], DAYS | {later})


def test_overlapping_writers_use_distinct_files(tmp_path, monkeypatch):
    output = tmp_path / "audit.csv"
    replace = Path.replace
    writers = []

    def overlap(path, target):
        writers.append(path)
        if len(writers) == 1:
            write_csv(output, [{"ticker": "SECOND"}])
            assert "SECOND" in output.read_text()
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", overlap)
    write_csv(output, [{"ticker": "FIRST"}])
    assert len(set(writers)) == 2
    assert output.read_text().splitlines() == ["ticker", "FIRST"]
    assert list(tmp_path.iterdir()) == [output]


@pytest.mark.parametrize("failure", ["write", "replace"])
def test_failed_publication_preserves_previous_csv(tmp_path, monkeypatch, failure):
    output = tmp_path / "audit.csv"
    output.write_bytes(b"previous")

    def fail(*args):
        raise OSError("interrupted")

    if failure == "write":
        monkeypatch.setattr(csv.DictWriter, "writerows", fail)
    else:
        monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError, match="interrupted"):
        write_csv(output, [{"ticker": "NEW"}])
    assert output.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [output]
