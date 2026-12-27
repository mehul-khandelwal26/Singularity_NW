from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from data.identity import CUTOFF, selection_sessions
from data.liquidity import coverage_counts, measure


def history(values):
    rows = []
    for i, day in enumerate(sorted(selection_sessions())):
        if i < len(values):
            rows.append(SimpleNamespace(date=day, series="EQ", turnover=values[i]))
        else:
            rows.append(SimpleNamespace(date=day, series="BE", turnover=100))
    return rows


def calculate(*values):
    rows = history(values)
    report = [{"ticker": "ABC", "status": "unchanged"}]
    return measure({"ABC": rows}, report)[0]


def test_even_median_excludes_be():
    result = calculate(10.01, 20.02)
    assert result["mdtv_inr"] == Decimal("15.015")
    assert result["eq_sessions"] == 2


def test_real_zero_is_retained():
    result = calculate(3, 0, 1)
    assert result["zero_turnover_sessions"] == 1
    assert result["mdtv_inr"] == 1


def test_be_only_has_no_median():
    assert calculate()["eq_sessions"] == 0
    assert calculate()["mdtv_inr"] is None


def test_pending_review_has_no_measurement():
    result = measure({}, [{"ticker": "ABC", "status": "review"}])[0]
    assert result["eq_sessions"] is None
    assert result["mdtv_inr"] is None


def test_zero_median_is_a_measurement_and_bz_is_excluded():
    rows = history([0, 0, 5])
    rows[-1].series = "BZ"
    report = [{"ticker": "ABC", "status": "verified rename"}]
    result, = measure({"ABC": rows}, report)
    assert result["mdtv_inr"] == 0
    assert result["zero_turnover_sessions"] == 2
    assert result["eq_sessions"] == 3


@pytest.mark.parametrize("problem", ["future", "duplicate", "gap", "unknown series"])
def test_invalid_session_cannot_contribute(problem):
    rows = history([1, 2, 3])
    if problem == "future":
        rows[0].date = CUTOFF + timedelta(days=1)
    elif problem == "duplicate":
        rows[0].date = rows[1].date
    elif problem == "gap":
        rows.pop()
    else:
        rows[-1].series = "XX"
    with pytest.raises(ValueError, match="session|series"):
        measure({"ABC": rows}, [{"ticker": "ABC", "status": "unchanged"}])


@pytest.mark.parametrize("value", [None, -1, float("nan"), float("inf")])
def test_invalid_eq_turnover_is_not_zero(value):
    with pytest.raises(ValueError, match="turnover"):
        calculate(value)


def test_unknown_identity_status_cannot_contribute():
    with pytest.raises(ValueError, match="Unknown identity status"):
        measure({"ABC": history([10])}, [{"ticker": "ABC", "status": "pending"}])


def test_split_uses_raw_turnover_on_both_sides():
    rows = history(range(60))
    report = [{"ticker": "CESC", "status": "verified split"}]
    result, = measure({"CESC": rows}, report)
    assert result["mdtv_inr"] == Decimal("29.5")
    assert [row.turnover for row in rows] == list(range(60))


def test_inclusive_thresholds_count_zero_medians_and_exclude_blanks():
    results = [calculate(*([0] * n)) for n in (60, 59, 57, 56, 54, 53, 0)]
    results.append({"mdtv_inr": None, "eq_sessions": None})
    assert coverage_counts(results) == {60: 1, 57: 3, 54: 5}
