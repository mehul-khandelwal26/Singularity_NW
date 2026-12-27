from decimal import Decimal

import pytest

from data import selection
from data.selection import optimise, rank_index


def candidates():
    rows = []
    for i in range(25):
        rows.append(dict(index="sample", ticker=f"T{i:02}", industry=f"I{i // 2}",
                         weight_pct=25 - i, index_cap_crore=100, identity_status="unchanged",
                         eq_sessions=60, mdtv_inr=Decimal(25 - i)))
    return rows


def test_groups_are_fixed_before_coverage_and_identity_checks():
    rows = candidates()
    rows[0]["eq_sessions"] = 59
    rows[5]["identity_status"] = "review"
    ranked = rank_index(rows)
    assert ranked[0]["liquidity_rank"] is None
    assert ranked[4]["group"] == 1
    assert ranked[5]["group"] == 2
    assert ranked[6]["liquidity_rank"] == 1
    assert ranked[5]["reason"] == "identity review"


def test_ties_use_cap_then_ticker():
    rows = candidates()
    for row in rows:
        row.update(weight_pct=1, mdtv_inr=Decimal(0))
    rows[3]["index_cap_crore"] = 200
    ordered = rank_index(rows[::-1])
    assert [row["ticker"] for row in ordered[:3]] == ["T03", "T00", "T01"]
    assert [row["liquidity_rank"] for row in ordered[:3]] == [1, 2, 3]


def test_later_group_can_force_a_lower_ranked_early_pick():
    rows = candidates()
    for i in (0, 5, 6):
        rows[i]["industry"] = "shared"
    rows[1]["industry"] = "other"
    rows[9]["eq_sessions"] = 54
    ranked = rank_index(rows)
    chosen = optimise(ranked)
    assert len(chosen) == 20
    assert "T00" not in chosen
    assert {"T04", "T05", "T06"} <= chosen
    assert chosen == optimise(ranked[::-1])


def test_equal_cost_solutions_are_deterministic():
    rows = candidates()
    for i in (0, 5, 10):
        rows[i]["industry"] = "shared"
    ranked = rank_index(rows)
    chosen = optimise(ranked)
    assert {"T00", "T05", "T14"} <= chosen
    assert "T10" not in chosen


def test_industry_limit_never_relaxed():
    rows = candidates()
    for row in rows:
        row["industry"] = "one industry"
    with pytest.raises(ValueError, match="industry cap"):
        optimise(rank_index(rows))


def test_group_shortage():
    rows = candidates()
    rows[0]["eq_sessions"] = rows[1]["eq_sessions"] = 57
    with pytest.raises(ValueError, match="group 1"):
        rank_index(rows)


@pytest.mark.parametrize("value", [None, Decimal("NaN"), Decimal("-1")])
def test_bad_median(value):
    rows = candidates()
    rows[0]["mdtv_inr"] = value
    with pytest.raises(ValueError, match="Invalid median"):
        rank_index(rows)


@pytest.fixture
def audits(monkeypatch):
    monkeypatch.setattr(selection, "SIZES", {"A": 25, "B": 25, "C": 25})
    members = {}
    metrics = []
    checks = []
    for index in selection.SIZES:
        for row in candidates():
            ticker = index + row["ticker"]
            members[ticker] = dict(index=index, ticker=ticker, snapshot=selection.CUTOFF,
                                   industry=row["industry"], weight_pct=row["weight_pct"],
                                   index_cap_crore=row["index_cap_crore"])
            metrics.append(dict(ticker=ticker, identity_status="unchanged",
                                eq_sessions=60, mdtv_inr=row["mdtv_inr"]))
            checks.append(dict(ticker=ticker, cutoff_isin="ID" + ticker, status="unchanged",
                               history_complete=True, linked_eq=60))
    return members, metrics, checks


@pytest.mark.parametrize("change", [{"status": "review"}, {"linked_eq": 59},
                                     {"history_complete": False}])
def test_stale_liquidity_cannot_override_identity_audit(audits, change):
    members, metrics, checks = audits
    checks[0].update(change)
    with pytest.raises(ValueError, match="AT00"):
        selection.preview(members, metrics, checks)


def test_wrong_snapshot_rejected(audits):
    members, metrics, checks = audits
    members["AT00"]["snapshot"] = selection.CUTOFF.replace(day=29)
    with pytest.raises(ValueError, match="Unexpected snapshot"):
        selection.preview(members, metrics, checks)


def test_preview_is_provisional_and_independent_of_input_order(audits):
    members, metrics, checks = audits
    report = selection.preview(members, metrics, checks)
    reversed_members = dict(reversed(list(members.items())))
    assert report == selection.preview(reversed_members, metrics[::-1], checks[::-1])
    assert all(row["provisional"] for row in report)
    assert len({row["cutoff_isin"] for row in report if row["selected"]}) == 60


def test_repeated_selected_isin_across_indices_rejected(audits):
    members, metrics, checks = audits
    checks[25]["cutoff_isin"] = checks[0]["cutoff_isin"]
    with pytest.raises(ValueError, match="repeated selected ISIN"):
        selection.preview(members, metrics, checks)
