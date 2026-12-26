from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from data import actions, adjustments, adjustment_checks
from data.share_basis import PendingAdjustment, ShareBasis

BEFORE = date(2022, 5, 2)
EX = BEFORE + timedelta(days=1)
AFTER = EX + timedelta(days=1)
LATER = AFTER + timedelta(days=1)


def raw(day=BEFORE, **changes):
    row = dict(date=day, security_id="A", symbol="OLD", isin="original", frozen="OLD",
               open=90, high=120, low=80, close=100, volume=11, turnover=1050.75, series="EQ")
    row.update(changes)
    return row


def notice(**changes):
    item = dict(ex_date=str(EX), record_date=str(AFTER), category="split", security_id="A",
                eligible="True", status="ready", review="", identity="resolved", series="EQ",
                old_face="10", new_face="2", ratio="5:1", factor="5", source_id="one",
                confirmation_session=str(AFTER))
    item.update(changes)
    return item


def test_as_of_cumulative_and_delayed_rename():
    rows = [raw(), raw(EX), raw(AFTER, symbol="NEW", isin="new")]
    bonus = notice(category="bonus", ratio="1:1", factor="2", ex_date=str(AFTER),
                   source_id="two", confirmation_session=str(LATER))
    book = ShareBasis(rows, [bonus, notice()], LATER, {"A": [(AFTER, "rights", AFTER)]})
    assert book.history("A", as_of=BEFORE)[0]["close"] == 100
    with pytest.raises(PendingAdjustment):
        book.history("A", as_of=EX)
    on, = book.history("A", start=EX, as_of=EX)
    assert on["factor"] == 1 and on["isin"] == "original"
    assert on["economic_boundaries"] == ((EX, "pending share change"),)
    assert "announcement" not in on
    with pytest.raises(PendingAdjustment):
        book.history("A", as_of=AFTER)
    result = book.history("A", as_of=LATER)
    assert [r["factor"] for r in result] == [10, 2, 1]
    assert result[2]["ticker"] == "NEW" and result[2]["isin"] == "new"
    assert result[2]["economic_boundaries"] == ((AFTER, "rights"),)
    assert book.history("A", start=EX, as_of=LATER) == result[1:]
    assert rows[0] == raw()
    assert list(book.research_rows())[0]["references"] == "one|two"
    with pytest.raises(ValueError):
        book.factor("A", AFTER, as_of=EX)
    with pytest.raises(ValueError):
        book.history("A", as_of=LATER + timedelta(days=1))


def test_fractional_bonus_and_reverse_split():
    bonus = notice(category="bonus", ratio="1:2", factor="3/2")
    reverse = notice(category="reverse_split", old_face="2", new_face="10",
                     ratio="1:5", factor="1/5", ex_date=str(AFTER), source_id="two",
                     confirmation_session=str(LATER))
    book = ShareBasis([raw(), raw(EX), raw(AFTER)], [bonus, reverse], AFTER, {})
    previous = ShareBasis([raw()], [bonus], AFTER, {}).history("A", as_of=AFTER)[0]
    assert previous["close"] == Decimal("66.666666666666666667")
    assert previous["volume"] == Fraction(33, 2)
    first, second, third = book.research_rows()
    assert first["factor"] == "3/10" and first["adjusted_volume"] == "33/10"
    assert second["adjusted_volume"] == "11/5" and second["adjusted_close"] == 500
    assert third["factor"] == "1" and first["turnover"] == 1050.75


@pytest.mark.parametrize("change", [dict(factor=""), dict(factor="0"), dict(factor="-1"),
                                    dict(new_face="0"), dict(ratio="1:0"), dict(factor="2"),
                                    dict(identity="review"), dict(category="dividend"),
                                    dict(status="review"), dict(eligible="False")])
def test_invalid_eligible_event(change):
    with pytest.raises(ValueError):
        ShareBasis([raw()], [notice(**change)], AFTER, {})


@pytest.mark.parametrize("change", [dict(open=0), dict(high=float("inf")), dict(low=-1),
                                    dict(close=float("nan")), dict(volume=1.5), dict(volume=-1),
                                    dict(turnover=-1), dict(low=101), dict(close=None)])
def test_invalid_bar(change):
    with pytest.raises(ValueError):
        ShareBasis([raw(**change)], [], AFTER, {})


def test_no_fill_or_cross_security_and_no_double_adjustment():
    rows = [raw(), raw(AFTER, series="BE"), raw(security_id="B", turnover=0)]
    book = ShareBasis(rows, [notice()], AFTER, {}, ["C"])
    assert book.history("C", as_of=AFTER) == []
    assert len(book.history("A", as_of=AFTER)) == 1
    first, excluded, other = book.research_rows()
    assert excluded["adjusted_volume"] is None and not excluded["eligible"]
    assert other["adjusted_close"] == 100 and other["turnover"] == 0
    with pytest.raises(ValueError):
        ShareBasis([first], [], AFTER, {})
    with pytest.raises(ValueError):
        ShareBasis([raw(), raw()], [], AFTER, {})
    with pytest.raises(ValueError):
        ShareBasis(rows, [notice(), notice()], AFTER, {})


def test_cancelled_duplicate_and_future_are_excluded():
    cancelled = notice(eligible="False", status="review", review="cancellation")
    duplicate = notice(eligible="False", status="duplicate")
    book = ShareBasis([raw()], [cancelled, duplicate, notice()], BEFORE, {})
    assert book.factor("A", BEFORE, as_of=BEFORE) == 1
    book = ShareBasis([raw()], [cancelled, duplicate], AFTER, {})
    with pytest.raises(PendingAdjustment):
        book.factor("A", BEFORE, as_of=AFTER)
    assert next(book.research_rows())["factor"] == "1"


@pytest.mark.parametrize("confirmation", ["", str(BEFORE), str(EX)])
def test_invalid_confirmation_session(confirmation):
    with pytest.raises(ValueError, match="confirmation"):
        ShareBasis([raw()], [notice(confirmation_session=confirmation)], AFTER, {})


def test_late_announcement_delays_simulation_only():
    event = notice(announcement=str(AFTER))
    book = ShareBasis([raw(), raw(EX)], [event], LATER, {})
    control = ShareBasis([raw(), raw(EX)], [], LATER, {})
    for day in (EX, AFTER):
        assert book.history("A", as_of=day) == control.history("A", as_of=day)
    assert book.factor("A", BEFORE, as_of=LATER) == 5
    assert book.history("A", as_of=LATER)[0]["close"] == 20
    early = ShareBasis([raw(), raw(EX)], [event], EX, {})
    assert next(early.research_rows())["adjusted_close"] == 20
    assert early.history("A", as_of=EX) == control.history("A", as_of=EX)


def test_future_review_outcome_cannot_leak_through_flags():
    bars = [raw(), raw(EX)]
    ready = ShareBasis(bars, [notice()], AFTER, {})
    review = notice(eligible="False", status="review", review="missing adjacent EQ evidence")
    held = ShareBasis(bars, [review], AFTER, {"A": [(EX, "split", EX)]})
    for book in (ready, held):
        adjustment_checks.check_pending(book, "A", BEFORE, EX, EX)
    assert ready.history("A", start=EX, as_of=EX) == held.history("A", start=EX, as_of=EX)
    assert ready.history("A", as_of=AFTER)[0]["close"] == 20
    with pytest.raises(PendingAdjustment):
        held.history("A", as_of=AFTER)


def test_next_session_evidence_cannot_change_ex_date_queries():
    isin = "INE123A01012"
    days = [BEFORE, EX, AFTER]
    names = [dict(symbol="OLD", isin=isin, valid_from=BEFORE, valid_to=AFTER)]
    candidate = dict(symbol="OLD", isin=isin, snapshot_isins=isin, type="bonus",
                     raw_subject="Bonus 2:1", ex_date=EX, record_date=EX, source_id="test")
    bars = [raw(day, security_id=isin, isin=isin) for day in days]
    bars[0].update(open=300, high=305, low=295, close=300)
    results = []
    for observations in (bars, bars[:2]):
        daily, _ = actions.history.build({"OLD": isin}, names, days, observations)
        events = list(actions.assess(candidate, "OLD", "OLD", names, days, daily))
        actions.reconcile(events)
        event = {k: str(v) for k, v in events[0].items() if v is not None}
        flags = adjustments.economic_flags([event], [], {"OLD": isin})
        book = ShareBasis(observations, [event], AFTER, flags)
        adjustment_checks.check_pending(book, isin, BEFORE, EX, EX)
        results.append(book.history(isin, start=EX, as_of=EX))
        if len(observations) == 3:
            assert book.factor(isin, BEFORE, as_of=AFTER) == 3
        else:
            with pytest.raises(PendingAdjustment):
                book.factor(isin, BEFORE, as_of=AFTER)
    assert results[0] == results[1]


@pytest.mark.parametrize("field", ["turnover", "adjusted_volume", "adjusted_open", "factor"])
def test_independent_check_detects_corruption(field):
    book = ShareBasis([raw()], [], AFTER, {})
    row = next(book.research_rows())
    row[field] = 0
    with pytest.raises(ValueError, match="verification failed"):
        adjustment_checks.check_bar(row, raw(), [], book)


def test_stale_and_damaged_inputs(tmp_path, monkeypatch):
    tables = {"terms": [{"factor": 2}]}
    summary = {"universe_sha256": "first"}
    monkeypatch.setattr(actions, "build_reports", lambda: (tables, summary))
    folder = actions.publish(tmp_path, tables, summary)
    assert adjustments.checked_snapshot(tmp_path)[0] == folder
    summary["universe_sha256"] = "second"
    with pytest.raises(ValueError, match="Stale"):
        adjustments.checked_snapshot(tmp_path)
    summary["universe_sha256"] = "first"
    (folder / "terms.csv").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Damaged"):
        adjustments.checked_snapshot(tmp_path)


def test_interrupted_verification_and_retry(tmp_path):
    def write(folder):
        (folder / "bars.parquet").write_bytes(b"complete")

    def fail(folder):
        write(folder)
        raise ValueError("verification failed")

    first = actions.publish(tmp_path, {}, {}, write_extra=write)
    pointer = (tmp_path / "current.json").read_bytes()
    with pytest.raises(ValueError):
        actions.publish(tmp_path, {}, {"basis": "later"}, write_extra=fail)
    assert (tmp_path / "current.json").read_bytes() == pointer
    assert actions.publish(tmp_path, {}, {}, write_extra=write) == first
    assert actions.publish(tmp_path, {}, {"basis": "later"}, write_extra=write) != first


def test_directory_rename_lock(tmp_path, monkeypatch):
    actions.publish(tmp_path, {}, {})
    original = Path.rename
    attempts = []

    def locked(path, target):
        attempts.append(path)
        if len(attempts) != 2:
            raise PermissionError("busy")
        return original(path, target)

    monkeypatch.setattr(Path, "rename", locked)
    actions.publish(tmp_path, {}, {"revision": 2})
    assert len(attempts) == 2
    current = (tmp_path / "current.json").read_bytes()
    with pytest.raises(PermissionError):
        actions.publish(tmp_path, {}, {"revision": 3})
    assert len(attempts) == 6
    assert (tmp_path / "current.json").read_bytes() == current


def test_hidden_split_does_not_suppress_a_confirmed_bonus():
    end = LATER + timedelta(days=1)
    split = notice(announcement=str(LATER))
    bonus = notice(category="bonus", ratio="1:1", factor="2", ex_date=str(AFTER),
                   source_id="two", confirmation_session=str(LATER))
    rows = [raw(day) for day in (BEFORE, EX, AFTER, LATER, end)]
    book = ShareBasis(rows, [split, bonus], end, {})
    control = ShareBasis(rows, [bonus], end, {})
    assert book.history("A", as_of=LATER) == control.history("A", as_of=LATER)
    assert book.factor("A", BEFORE, as_of=LATER) == 2
    assert book.factor("A", BEFORE, as_of=end) == 10
    assert book.factor("A", EX, as_of=end) == 2


def reconciled_book(notices):
    actions.reconcile(notices)
    records = []
    for event in notices:
        records.append({k: str(v) if v is not None else "" for k, v in event.items()})
    return ShareBasis([raw(), raw(EX), raw(AFTER), raw(LATER)], records, LATER, {})


def disclosure(when, source):
    return notice(announcement=when, source_id=source, eligible=True, subtype="",
                  component=1, symbol="OLD", isin="original", raw_subject="Split 10 to 2")


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("second", [LATER, None, EX])
def test_duplicate_split_disclosure_order(reverse, second):
    notices = [disclosure(EX, "a"), disclosure(second, "b")]
    if reverse:
        notices.reverse()
    book = reconciled_book(notices)
    assert [e["source_id"] for e in notices if e["eligible"]] == ["a"]
    assert book.factor("A", BEFORE, as_of=EX) == 1
    assert book.confirmed("A", EX, as_of=AFTER)
    assert book.factor("A", BEFORE, as_of=AFTER) == 5
    assert book.history("A", as_of=AFTER)[0]["close"] == 20
    assert book.history("A", as_of=LATER)[0]["close"] == 20


@pytest.mark.parametrize("reverse", [False, True])
def test_undated_duplicate_cannot_backdate_a_late_notice(reverse):
    notices = [disclosure(None, "a"), disclosure(AFTER, "b")]
    if reverse:
        notices.reverse()
    book = reconciled_book(notices)
    assert book.factor("A", BEFORE, as_of=AFTER) == 1
    assert book.history("A", as_of=AFTER)[0]["economic_boundaries"] == ()
    assert book.factor("A", BEFORE, as_of=LATER) == 5


@pytest.mark.parametrize("reverse", [False, True])
def test_conflicting_structured_terms_are_not_duplicates(reverse):
    notices = [disclosure(BEFORE, "a"), disclosure(AFTER, "b")]
    notices[1].update(factor="2", ratio="2:1", new_face="5")
    if reverse:
        notices.reverse()
    book = reconciled_book(notices)
    assert all(e["status"] == "review" for e in notices)
    control = reconciled_book([disclosure(BEFORE, "a")])
    adjustment_checks.check_pending(book, "A", BEFORE, EX, EX)
    assert book.history("A", as_of=AFTER) == control.history("A", as_of=AFTER)
    assert book.confirmed("A", EX, as_of=AFTER)
    assert not book.confirmed("A", EX, as_of=LATER)
    assert next(book.research_rows())["factor"] == "1"
    with pytest.raises(PendingAdjustment):
        book.factor("A", BEFORE, as_of=LATER)


def test_conflict_at_confirmation_never_releases_factor():
    original = disclosure(BEFORE, "a")
    competing = disclosure(EX, "b")
    competing.update(factor="2", ratio="2:1", new_face="5")
    book = reconciled_book([original, competing])
    for day in (EX, AFTER, LATER):
        assert not book.confirmed("A", EX, as_of=day)
        adjustment_checks.check_pending(book, "A", BEFORE, EX, day)


def test_duplicate_bonus_uses_earliest_disclosure_once():
    notices = [disclosure(LATER, "a"), disclosure(EX, "b")]
    for event in notices:
        event.update(category="bonus", raw_subject="Bonus 1:1", ratio="1:1", factor="2")
    book = reconciled_book(notices)
    assert book.factor("A", BEFORE, as_of=AFTER) == 2
    assert book.factor("A", BEFORE, as_of=LATER) == 2
