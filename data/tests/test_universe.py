import pytest

from data.universe import START, CUTOFF, freeze_rows, publish
from data.selection import SIZES


def candidates():
    rows = []
    for index, size in SIZES.items():
        for i in range(size):
            rows.append(dict(index=index, ticker=str(len(rows)), cutoff_isin=str(len(rows)),
                             identity_status="unchanged", eq_sessions=60, snapshot=CUTOFF,
                             window_start=START, group=i // 4 + 1, industry=i // 2,
                             selected=i < 20, provisional=True, publication="unverified"))
    return rows


def test_fixed_cohort_retains_publication_warning():
    rows = candidates()
    picks = freeze_rows(rows)
    assert len(picks) == 60
    assert rows[0]["provisional"]
    assert all(not row["provisional"] and row["publication"] == "unverified" for row in picks)


@pytest.mark.parametrize("updates", [
    {"eq_sessions": 59}, {"industry": 1}, {"group": 2}, {"cutoff_isin": "1"},
    {"selected": False}, {"snapshot": START},
])
def test_reject_invalid_selection(updates):
    rows = candidates()
    rows[0].update(updates)
    with pytest.raises(ValueError):
        freeze_rows(rows)


@pytest.mark.parametrize("status", ["review", "pending", ""])
def test_unselected_review_blocks_freeze(status):
    rows = candidates()
    rows[-1]["identity_status"] = status
    with pytest.raises(ValueError, match="Unresolved"):
        freeze_rows(rows)


def test_repeat_and_conflict(tmp_path):
    output = tmp_path / "universe.csv"
    picks = freeze_rows(candidates())
    publish(output, picks)
    original = output.read_bytes()
    publish(output, picks)
    picks[0]["ticker"] = "different"
    with pytest.raises(ValueError, match="differs"):
        publish(output, picks)
    assert output.read_bytes() == original
