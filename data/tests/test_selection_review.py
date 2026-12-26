from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from data import selection_review as review


def originals():
    reports = {}
    for day in (date(2021, 11, 4), review.CUTOFF):
        reports[day] = []
        for ticker, (_, isin) in review.PAIRS.items():
            reports[day].append(SimpleNamespace(date=day, ticker=ticker, isin=isin, series="EQ"))
    return reports


def test_originals_require_both_dates():
    reports = originals()
    review.check_originals(reports)
    reports[review.CUTOFF][0].isin = "different"
    with pytest.raises(ValueError, match="identity mismatch"):
        review.check_originals(reports)


def test_duplicate_original():
    reports = originals()
    rows = reports[review.CUTOFF]
    rows.append(rows[0])
    with pytest.raises(ValueError, match="Expected one"):
        review.check_originals(reports)


def test_stale_review_scope():
    with pytest.raises(ValueError, match="scope changed"):
        review.hypothetical_metrics([], [], set())


def test_all_combinations_and_baseline(monkeypatch):
    def picks(baseline, assumed, medians):
        if "IRCTC" in assumed:
            return {"IRCTC"}
        return {"ABC"}

    monkeypatch.setattr(review, "scenario", picks)
    rows = review.compare_scenarios([dict(ticker="ABC", selected=True)], {})
    assert len(rows) == 8
    assert sum(row["added"] == "IRCTC" for row in rows) == 4
    assert rows[-1]["removed"] == "ABC"
    with pytest.raises(ValueError, match="Baseline mismatch"):
        review.compare_scenarios([], {})


@pytest.fixture
def baseline():
    rows = []
    for index in review.selection.SIZES:
        for group in range(1, 6):
            for rank in range(1, 5):
                ticker = f"{index}-{group}-{rank}"
                rows.append(dict(index=index, group=group, ticker=ticker, industry=ticker,
                                 cutoff_isin=ticker, identity_status="unchanged",
                                 index_cap_crore=100, liquidity_rank=rank,
                                 mdtv_inr=Decimal(10 - rank), selected=True))
    for ticker, (_, isin) in review.PAIRS.items():
        rows.append(dict(index="NIFTY Midcap 150", group=1, ticker=ticker, industry=ticker,
                         cutoff_isin=isin, identity_status="review", index_cap_crore=100,
                         liquidity_rank=None, mdtv_inr=None, selected=False))
    return rows


def test_real_optimisation_keeps_short_history_out_and_baseline_intact(baseline):
    before = [row.copy() for row in baseline]
    medians = {"IRCTC": Decimal(20), "AFFLE": None, "KPRMILL": Decimal(0)}
    results = review.compare_scenarios(baseline, medians)
    for row in results:
        if "IRCTC" in row["assumed_links"].split():
            assert row["added"] == "IRCTC"
            assert row["removed"] == "NIFTY Midcap 150-1-4"
            assert row["common"] == 59
        else:
            assert row["common"] == 60
    assert baseline == before


def test_assumed_link_requires_measurement(baseline):
    with pytest.raises(ValueError, match="Missing hypothetical"):
        review.scenario(baseline, {"IRCTC"}, {})


@pytest.mark.parametrize("value", [Decimal(-1), Decimal("NaN"), Decimal("Infinity")])
def test_invalid_hypothetical_measurement(baseline, value):
    with pytest.raises(ValueError, match="Invalid hypothetical"):
        review.scenario(baseline, {"IRCTC"}, {"IRCTC": value})


def test_wrong_assumed_identifier(baseline):
    row = next(row for row in baseline if row["ticker"] == "IRCTC")
    row["cutoff_isin"] = "different"
    with pytest.raises(ValueError, match="cutoff ISIN"):
        review.scenario(baseline, {"IRCTC"}, {"IRCTC": Decimal(20)})


def test_repeated_scenario_identifier(baseline):
    baseline[0]["cutoff_isin"] = review.PAIRS["IRCTC"][1]
    with pytest.raises(ValueError, match="repeated scenario ISIN"):
        review.scenario(baseline, {"IRCTC"}, {"IRCTC": Decimal(20)})
