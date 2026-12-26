import csv
from datetime import date
from io import StringIO

import pytest

from data import restrictions


def notice(**changes):
    row = dict(security_id="A", isin="A", symbol="X", kind="weekly",
               start="2024-01-05", published="2024-01-04", available="2024-01-05",
               end="2024-01-17", end_published="2024-01-16", end_available="2024-01-17",
               reference="entry", source="https://example.org/in", evidence="exchange",
               end_reference="exit", end_source="https://example.org/out", end_evidence="exchange")
    row.update(changes)
    return row


def test_friday_entry_holiday_monday_and_special_saturday():
    days = [date(2024, 1, i) for i in (2, 5, 6, 9, 10, 13, 15, 16, 17)]
    starts = restrictions.first_sessions(days)
    rule = restrictions.parse(notice(), {"A": "X"})
    assert [d.day for d in days if rule.blocks(d, starts)] == [5, 6, 10, 13, 16]
    assert restrictions.first_sessions(days[5:]) == {days[5], days[6]}


@pytest.mark.parametrize("changes", [
    dict(start="2024-02-31"), dict(end="2024-01-05"), dict(end=""),
    dict(available="2024-01-03"), dict(end_available="2024-01-15"),
    dict(end_source=""), dict(reference=""), dict(symbol="Y"), dict(isin="B"),
    dict(kind="halt"), dict(available=""),
])
def test_reject_inconsistent_evidence(changes):
    with pytest.raises(ValueError):
        restrictions.parse(notice(**changes), {"A": "X"})


def test_historical_identity_at_start():
    members = {"INE069I01010": "IBREALEST", "INE797F01012": "JUBLFOOD"}
    renamed = notice(security_id="INE069I01010", symbol="EMBDL", isin="INE069I01010",
                     start="2024-07-08", end="2024-07-12")
    split = notice(security_id="INE797F01012", symbol="JUBLFOOD", isin="INE797F01020")
    restrictions.parse(renamed, members)
    restrictions.parse(split, members)
    renamed["symbol"] = "IBREALEST"
    split["isin"] = "INE797F01012"
    for row in (renamed, split):
        with pytest.raises(ValueError, match="identity"):
            restrictions.parse(row, members)


def test_end_boundary_can_be_reused_but_overlap_is_rejected():
    def load_pair(start):
        stream = StringIO()
        writer = csv.DictWriter(stream, fieldnames=notice().keys())
        writer.writeheader()
        writer.writerow(notice(start=start, end="2024-01-22", kind="withdrawal"))
        writer.writerow(notice())
        return restrictions.load(stream.getvalue().encode(), {"A": "X"})

    assert len(load_pair("2024-01-17")["A"]) == 2
    with pytest.raises(ValueError, match="Overlapping"):
        load_pair("2024-01-16")


def test_truncated_evidence_cannot_silently_remove_restrictions():
    with pytest.raises(ValueError, match="headers"):
        restrictions.load(b"security_id,symbol", {})
    with pytest.raises(ValueError, match="Empty"):
        restrictions.load(",".join(notice()).encode(), {})
