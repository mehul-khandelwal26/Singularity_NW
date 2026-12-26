from datetime import date

import pytest

from data.bhavcopy.calendar import START, CUTOFF, calendar, last_sessions


def test_pilot():
    rows = calendar(START, CUTOFF)
    assert rows[date(2021, 11, 4)][0] == "special"
    assert rows[date(2021, 11, 5)][0] == "closed"
    sessions = [kind for kind, source in rows.values() if kind != "closed"]
    assert len(sessions) == 60
    assert min(last_sessions(rows, 60)) == START
    with pytest.raises(ValueError):
        last_sessions(rows, 61)


def test_weekend_and_gaps(tmp_path):
    day = date(2024, 1, 20)
    path = tmp_path / "calendar.csv"
    path.write_text("date,session,source\n2024-01-20,special,synthetic\n")
    assert calendar(day, day, path)[day][0] == "special"
    with pytest.raises(ValueError):
        calendar(day, date(2024, 1, 21), path)
    with pytest.raises(ValueError):
        calendar(day, day)
