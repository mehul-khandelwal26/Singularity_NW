"""Comparison fixtures use only temporary archives, Parquet files and SQLite."""

import hashlib
from datetime import date
from decimal import Decimal

import pytest

from data import compare
from data.bhavcopy.manifest import cache_root, open_cache
from data.observations import Observation
from data.tests.conftest import synthetic_isin
from data.tests.test_tejhq import write_year

DAY = date(2021, 11, 30)
EARLIER = date(2021, 11, 4)
ARGS = ["--date", str(DAY)]
NSE = Observation(DAY, "ABC", "EQ", synthetic_isin(0), Decimal("10.1"), Decimal("12"),
                  Decimal("9"), Decimal("11"), 100, Decimal("1100.10"), "NSE")
TEJ = NSE._replace(source="TejHQ", open=10.1, high=12.0, low=9.0, close=11.0, turnover=1100.1)


def test_decimal_and_float_match():
    counts, details = compare.compare_day(DAY, [NSE], [TEJ])
    assert not details
    assert counts["matched"] == 1
    assert counts["comparisons"] == 6
    assert counts["numerical mismatches"] == 0


@pytest.mark.parametrize("field,value", [
    ("open", 10.100000000000001), ("high", 12.1), ("low", 8.9999),
    ("close", 11.01), ("volume", 101), ("turnover", 1100.1000000000001),
])
def test_one_exact_mismatch(field, value):
    changed = TEJ._replace(**{field: value})
    counts, details = compare.compare_day(DAY, [NSE], [changed])
    assert counts[field] == counts["numerical mismatches"] == 1
    assert counts["comparisons"] == 6
    assert len(details) == 1
    assert field in details[0]
    assert str(value) in details[0]


def test_large_values_keep_precision():
    original = NSE._replace(volume=2**53 + 1, turnover=Decimal("123456789012345678901234567890.01"))
    other = TEJ._replace(volume=2**53, turnover=0.0)
    counts, details = compare.compare_day(DAY, [original], [other])
    assert counts["numerical mismatches"] == 2
    assert "NSE minus TejHQ 1" in details[0]
    assert "NSE minus TejHQ 123456789012345678901234567890.01" in details[1]


def test_both_missing_and_matched():
    one = NSE._replace(ticker="DEF", isin=synthetic_isin(1))
    two = TEJ._replace(ticker="GHI", isin=synthetic_isin(2))
    counts, details = compare.compare_day(DAY, [NSE, one], [TEJ, two])
    assert counts["NSE-only"] == counts["TejHQ-only"] == counts["matched"] == 1
    assert counts["identity conflicts"] == 0
    assert len(details) == 2


@pytest.mark.parametrize("change", [{"ticker": "NEW"}, {"isin": synthetic_isin(1)}])
def test_identity_conflict_is_not_counted_as_missing(change):
    counts, details = compare.compare_day(DAY, [NSE], [TEJ._replace(**change)])
    assert counts["identity conflicts"] == len(details) == 1
    assert counts["NSE-only"] == counts["TejHQ-only"] == counts["comparisons"] == 0


@pytest.mark.parametrize("original,provider", [
    ([NSE, NSE], [TEJ]), ([NSE], [TEJ, TEJ]),
    ([NSE], [TEJ, TEJ._replace(ticker="NEW")]),
    ([NSE._replace(date=EARLIER)], [TEJ]), ([NSE], [TEJ._replace(series="BE")]),
    ([TEJ], [NSE]),
])
def test_wrong_or_duplicate_identity(original, provider):
    with pytest.raises(ValueError):
        compare.compare_day(DAY, original, provider)


def provider_rows(day):
    return [
        {"date": day, "symbol": f"ABC{i}", "series": "EQ", "isin": synthetic_isin(i),
         "open": 10.0, "high": 12.0, "low": 9.0, "close": 11.0, "volume": 100,
         "turnover": 1100.0}
        for i in range(1000)
    ]


@pytest.fixture
def sample(tmp_path, make_zip):
    root = tmp_path / "raw"
    inbox = root / "inbox"
    inbox.mkdir(parents=True)
    (root / "tejhq").mkdir()
    path = make_zip(DAY, count=1000)
    path.rename(inbox / path.name)
    write_year(root / "tejhq", provider_rows(DAY))
    return root


def snapshot(root):
    root = cache_root(root)
    return {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}


def test_cached_and_direct_multiple_days(sample, make_zip, capsys, monkeypatch):
    with open_cache(sample) as cache:
        assert cache.reconcile(DAY, folder=sample / "inbox") == "VERIFIED"
    next((sample / "inbox").glob("*.zip")).write_bytes(b"invalid inbox copy")
    other = make_zip(EARLIER, count=1000)
    other.rename(sample / "inbox" / other.name)
    # This unrelated date would fail financial checks if the importer selected it.
    unrelated = dict(provider_rows(DAY)[0], date=date(2021, 11, 15), close=-1.0)
    write_year(sample / "tejhq", provider_rows(DAY) + [unrelated] + provider_rows(EARLIER))
    before = snapshot(sample)
    hashed = []
    original = hashlib.file_digest

    def track(stream, algorithm):
        hashed.append(stream.name)
        return original(stream, algorithm)

    monkeypatch.setattr(hashlib, "file_digest", track)
    assert compare.main(ARGS + ["--date", str(EARLIER)] + ARGS, root=sample) == 0
    output = capsys.readouterr().out
    assert "accepted cache" in output and "direct inbox" in output
    assert "matched=2000" in output and "Numerical comparisons: 12000" in output
    assert len(hashed) == len(set(hashed)) == 3
    assert before == snapshot(sample)


def test_explicit_archive_outside_calendar(sample, make_zip, capsys):
    day = date(2024, 7, 8)
    path = make_zip(day, modern=True, count=1000)
    write_year(sample / "tejhq", provider_rows(day), year=2024)
    args = ["--date", str(day), "--archive", str(path)]
    assert compare.main(args, root=sample) == 0
    assert "direct archive" in capsys.readouterr().out


@pytest.mark.parametrize("issue", ["pending", "damaged", "replaced", "review", "notice"])
def test_no_inbox_fallback_during_investigation(sample, make_zip, issue):
    with open_cache(sample) as cache:
        cache.reconcile(DAY, folder=sample / "inbox")
        saved = next((cache.root / "bhavcopy").rglob("*.zip"))
        if issue == "pending":
            make_zip(DAY, count=1001)
            assert cache.reconcile(DAY, folder=sample.parent, refresh=True) == "REVISION_PENDING"
        elif issue == "damaged":
            saved.write_bytes(b"invalid")
        elif issue == "replaced":
            saved.write_bytes(make_zip(DAY, count=1001).read_bytes())
        elif issue == "review":
            cache.log(DAY, "test", "IDENTITY_REVIEW")
            cache.log(DAY, "test", "CACHED")
        else:
            cache.reconcile(DAY, pending_notice="synthetic")
    before = snapshot(sample)
    assert compare.main(ARGS, root=sample) == 2
    assert snapshot(sample) == before


@pytest.mark.parametrize("issue", ["missing", "corrupt", "missing parquet", "empty"])
def test_unavailable_or_invalid_input(sample, issue, capsys):
    path = next((sample / "inbox").glob("*.zip"))
    if issue == "missing":
        path.unlink()
    elif issue == "corrupt":
        path.write_bytes(b"invalid")
    elif issue == "missing parquet":
        next((sample / "tejhq").glob("*.parquet")).unlink()
    else:
        write_year(sample / "tejhq", provider_rows(EARLIER))
    assert compare.main(ARGS, root=sample) == 2
    assert "No observations compared" in capsys.readouterr().out


def test_nonzero_exit_on_mismatch(sample, capsys):
    rows = provider_rows(DAY)
    rows[0]["volume"] += 1
    write_year(sample / "tejhq", rows)
    assert compare.main(ARGS, root=sample) == 1
    assert "volume=1" in capsys.readouterr().out
