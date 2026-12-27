"""Offline importer tests. All Parquet data is generated under tmp_path."""

import hashlib
import json
from datetime import date, timedelta

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from data import tejhq
from data.observations import InvalidReport, Observation

DAY = date(2021, 9, 2)
NEXT = DAY + timedelta(days=1)
ROW = {
    "symbol": "ABC", "date": DAY, "isin": "INE000A01004", "series": "EQ",
    "last": 8.0, "turnover": 103.123456789, "volume": 10,
    "open": 10.125, "high": 12.0, "low": 9.0, "close": 11.25,
}


def save_manifest(root, entries):
    path = root / "source_manifest.json"
    path.write_text(json.dumps({"files": entries}), encoding="utf-8")


def write_year(root, rows, year=2021, *, changes=None, corrupt=False):
    path = root / f"nse_{year}.parquet"
    table = pa.Table.from_pylist(rows)
    if changes:
        for name, column in changes.items():
            index = table.schema.get_field_index(name)
            table = table.set_column(index, name, column)
    if corrupt:
        path.write_bytes(b"not parquet")
    else:
        pq.write_table(table, path, row_group_size=1)
    entry = {
        "filename": path.name, "size_bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "provider": "TejHQ", "dataset_repository": "tejhq/indian-markets",
        "revision": "376e581bdbc05aa7705e3724d6f83d112f3adce3",
    }
    save_manifest(root, [entry])
    return entry


def read(root, start=DAY, end=DAY, **options):
    return list(tejhq.read_observations(start, end, root=root, **options))


def test_mapping_inclusive_dates_and_series(tmp_path):
    rows = [dict(ROW, date=NEXT), dict(ROW, series="BZ"), ROW,
            dict(ROW, series="BE"), dict(ROW, date=NEXT + timedelta(days=1))]
    write_year(tmp_path, rows, changes={"isin": pa.array([ROW["isin"]] * 5, pa.large_string())})
    expected = Observation(DAY, "ABC", "EQ", "INE000A01004", 10.125, 12.0, 9.0,
                           11.25, 10, 103.123456789, "TejHQ")
    result = read(tmp_path, DAY, NEXT)
    assert [row.date for row in result] == [DAY, DAY, DAY, NEXT]
    assert sorted(row.series for row in result) == ["BE", "BZ", "EQ", "EQ"]
    assert read(tmp_path, eq_only=True) == [expected]
    assert read(tmp_path, NEXT, NEXT) == [expected._replace(date=NEXT)]
    assert read(tmp_path, DAY - timedelta(days=1), DAY - timedelta(days=1)) == []


def test_multi_year_once_per_file(tmp_path, monkeypatch):
    last = date(2021, 12, 31)
    first = date(2022, 1, 3)
    a = write_year(tmp_path, [dict(ROW, date=last)])
    b = write_year(tmp_path, [dict(ROW, date=first)], 2022)
    save_manifest(tmp_path, [b, a])
    hashed = []
    original = hashlib.file_digest

    def track(source, algorithm):
        hashed.append(source.name)
        return original(source, algorithm)

    monkeypatch.setattr(hashlib, "file_digest", track)
    assert [row.date for row in read(tmp_path, last, first)] == [last, first]
    assert len(hashed) == len(set(hashed)) == 2


def test_invalid_range_before_file_access(tmp_path):
    with pytest.raises(ValueError, match="precedes"):
        read(tmp_path, NEXT, DAY)


@pytest.mark.parametrize("content", [None, "{", "null", "{}", '{"files":[null]}', '{"files":[]}'])
def test_manifest_structure(tmp_path, content):
    if content is not None:
        (tmp_path / "source_manifest.json").write_text(content)
    with pytest.raises(ValueError, match="source_manifest.json"):
        read(tmp_path)


@pytest.mark.parametrize("field,value", [
    ("filename", "nse_2022.parquet"), ("provider", "other"),
    ("dataset_repository", "other"), ("revision", "main"),
    ("size_bytes", 1), ("sha256", "0" * 64), ("sha256", None),
])
def test_manifest_mismatch(tmp_path, field, value):
    entry = write_year(tmp_path, [ROW])
    entry[field] = value
    save_manifest(tmp_path, [entry])
    with pytest.raises(ValueError, match="nse_2021.parquet"):
        read(tmp_path)


def test_duplicate_metadata(tmp_path):
    entry = write_year(tmp_path, [ROW])
    save_manifest(tmp_path, [entry, entry])
    with pytest.raises(ValueError, match="duplicate entry"):
        read(tmp_path)


def test_missing_file(tmp_path):
    entry = write_year(tmp_path, [ROW])
    (tmp_path / entry["filename"]).unlink()
    with pytest.raises(ValueError, match="nse_2021.parquet"):
        read(tmp_path)


def test_corrupt_even_when_hash_matches(tmp_path):
    write_year(tmp_path, [ROW], corrupt=True)
    with pytest.raises(ValueError, match="nse_2021.parquet"):
        read(tmp_path)


def test_close_required_even_with_last(tmp_path):
    row = ROW.copy()
    del row["close"]
    write_year(tmp_path, [row])
    with pytest.raises(ValueError, match="column close"):
        read(tmp_path)


@pytest.mark.parametrize("field,value", [("volume", 10.0), ("date", "2021-09-02"),
                                         ("open", 10), ("symbol", 123)])
def test_wrong_type(tmp_path, field, value):
    write_year(tmp_path, [dict(ROW, **{field: value})])
    with pytest.raises(ValueError, match=f"type for {field}"):
        read(tmp_path)


@pytest.mark.parametrize("bad_date", [None, date(2022, 1, 1)])
def test_dates_checked_before_filter(tmp_path, bad_date):
    write_year(tmp_path, [ROW, dict(ROW, date=bad_date)])
    with pytest.raises(ValueError, match="trading dates|Trading dates"):
        read(tmp_path)


@pytest.mark.parametrize("change,status", [
    ({"series": "Eq"}, "SERIES_REVIEW"), ({"isin": "bad"}, "IDENTITY_REVIEW"),
    ({"low": 0.0}, "ROW_ERROR"), ({"close": 13.0}, "ROW_ERROR"),
    ({"turnover": float("inf")}, "ROW_ERROR"), ({"volume": -1}, "ROW_ERROR"),
    ({"series": "BE", "symbol": ""}, "ROW_ERROR"),
])
def test_validation_precedes_eq_filter(tmp_path, change, status):
    write_year(tmp_path, [dict(ROW, **change)])
    with pytest.raises(InvalidReport, match="nse_2021.parquet.*2021-09-02.*row 1") as error:
        read(tmp_path, eq_only=True)
    assert error.value.status == status


def test_missing_value_in_typed_column(tmp_path):
    write_year(tmp_path, [ROW], changes={"high": pa.array([None], pa.float64())})
    with pytest.raises(InvalidReport, match="Invalid numeric field"):
        read(tmp_path)


@pytest.mark.parametrize("ticker,reason", [("ABC", "Repeated EQ"), ("XYZ", "shared by")])
def test_duplicate_across_batches_after_sort(tmp_path, monkeypatch, ticker, reason):
    monkeypatch.setattr(tejhq, "BATCH_SIZE", 1)
    write_year(tmp_path, [ROW, dict(ROW, date=NEXT), dict(ROW, symbol=ticker)])
    stream = tejhq.read_observations(DAY, NEXT, root=tmp_path)
    assert next(stream).ticker == "ABC"
    with pytest.raises(InvalidReport, match=reason):
        next(stream)


def test_cli_reports_gaps_and_unexpected_dates(tmp_path, capsys):
    saturday = date(2021, 9, 4)
    write_year(tmp_path, [ROW, dict(ROW, date=saturday, series="BE")])
    assert tejhq.main(["--start", str(DAY), "--end", "2021-09-06"], root=tmp_path) == 0
    output = capsys.readouterr().out
    assert "Missing EQ: ['2021-09-03', '2021-09-06']" in output
    assert "Unexpected: ['2021-09-04']" in output
    assert "No observations after 2021-09-04 through 2021-09-06" in output
    assert "Matched EQ sessions: 1 of 3" in output


def test_cli_empty_and_failure(tmp_path, capsys):
    write_year(tmp_path, [dict(ROW, close=-1.0)])
    assert tejhq.main(["--start", str(NEXT), "--end", str(NEXT)], root=tmp_path) == 0
    assert "No observations" in capsys.readouterr().out
    assert tejhq.main(["--start", str(DAY), "--end", str(DAY)], root=tmp_path) == 1
    assert "Validation failed: ROW_ERROR" in capsys.readouterr().out


def test_calendar_coverage():
    from data.bhavcopy.calendar import FIRST, LAST, calendar, reconcile

    plan = calendar(FIRST, LAST, tejhq.CALENDAR)
    assert len(plan) == 2191
    assert plan[date(2026, 11, 8)][0] == "special"
    assert plan[date(2024, 1, 22)][0] == "closed"
    assert plan[date(2023, 6, 28)][0] == "regular"
    matched, missing, tail, unexpected = reconcile(plan, set(), set(), tejhq.COVERAGE_END)
    assert matched == 0
    assert len(missing) == 1453
    assert missing[-1] == tejhq.COVERAGE_END
    assert len(tail) == 34
    assert tail[-1] == LAST
    assert unexpected == []


def test_non_eq_session_and_closed_weekend(tmp_path, capsys):
    write_year(tmp_path, [dict(ROW, series="BE")])
    assert tejhq.main(["--start", str(DAY), "--end", str(DAY)], root=tmp_path) == 0
    assert "Missing EQ: ['2021-09-02']" in capsys.readouterr().out
    assert tejhq.main(["--start", "2021-09-04", "--end", "2021-09-05"], root=tmp_path) == 0
    assert "Matched EQ sessions: 0 of 0" in capsys.readouterr().out


def test_bad_calendar(tmp_path, capsys):
    path = tmp_path / "calendar.csv"
    path.write_text("date,session,source\n")
    args = ["--start", str(DAY), "--end", str(DAY), "--calendar", str(path)]
    assert tejhq.main(args, root=tmp_path) == 1
    assert "Calendar failed: Calendar has gaps" in capsys.readouterr().out
