import hashlib
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from data import actions, security_history
from data.action_terms import parse
from data.action_verification import assess, reconcile, structured

DAY = date(2022, 1, 5)
DAYS = [DAY - timedelta(days=1), DAY, DAY + timedelta(days=1)]
ID = "INE123A01012"


def sample():
    history = [dict(symbol="ABC", isin=ID, valid_from=DAYS[0], valid_to=DAYS[-1])]
    rows = []
    for day in DAYS:
        rows.append(dict(symbol="ABC", isin=ID, date=day, close=300 if day < DAY else 100,
                         series="EQ"))
    return history, rows


def evaluate(subject="Bonus 2:1", **updates):
    history, rows = sample()
    daily, _ = security_history.build({"ABC": ID}, history, DAYS, rows)
    row = dict(symbol="ABC", isin=ID, snapshot_isins=ID, type="bonus",
               raw_subject=subject, ex_date=DAY, record_date=DAYS[-1])
    row.update(updates)
    return list(assess(row, "ABC", "ABC", history, DAYS, daily))[0]


@pytest.mark.parametrize("text,factor", [
    ("Face Value Split from Rs. 10 to INR 2", 5),
    ("Consolidation from 2 to 10", Fraction(1, 5)),
    ("Bonus 2 : 1", 3), ("BONUS 1/1", 2), ("Bonus 1 for 2", Fraction(3, 2)),
])
def test_exact_factors(text, factor):
    assert parse(text)[0]["factor"] == factor


@pytest.mark.parametrize("text", ["Bonus 1:0", "Bonus -2:1", "Bonus 1:2:3",
                                  "Bonus 0:1", "Split from 10 to 0", "Unknown", ""])
def test_bad_terms(text):
    assert parse(text)[0]["issue"]


def test_multiple_actions_and_exact_total():
    parts = parse("AGM/Final Dividend Rs. 0.35 & Special Div INR 2")
    assert [p["subtype"] for p in parts] == ["AGM", "final", "special"]
    assert parts[1]["cash"] == Decimal("0.35")
    assert not structured({"cash_amount": 2.35}, parts)
    assert structured({"cash_amount": 2}, parts)
    assert parse("Interim dividend 25%")[0]["cash"] is None


def test_rights_price_and_premium_are_separate():
    item = parse("Rights 1:14 @ Rs 535")[0]
    assert item["ratio"] == "1:14" and item["subscription"] == 535
    assert item["factor"] is None
    premium = parse("Rights 1:14 @ Premium Rs 530")[0]
    assert premium["premium"] == 530 and premium["subscription"] is None


@pytest.mark.parametrize("text,kind", [("Demerger", "demerger"), ("Amalgamation", "merger"),
                                        ("Spin-off", "demerger"), ("Capital Reduction", "capital_reduction")])
def test_portfolio_only(text, kind):
    item = evaluate(text, type=kind)
    assert item["status"] == "portfolio" and not item["eligible"]


def test_dates_and_source_conflicts():
    item = evaluate()
    assert item["eligible"] and item["record_date"] != item["ex_date"]
    for changes in (dict(ex_date=None), dict(ex_date=DAY + timedelta(days=5)),
                    dict(record_date=DAYS[0]), dict(ratio_num=1, ratio_den=1),
                    dict(isin="INE456B01011"), dict(type="split")):
        assert not evaluate(**changes)["eligible"]
    assert not evaluate("Cancelled bonus 2:1")["eligible"]
    assert not evaluate("Revised bonus 2:1")["eligible"]
    assert not evaluate("Bonus 2:1 / split from 10 to 5")["eligible"]
    assert not evaluate(record_date="not a date")["eligible"]
    assert not evaluate(symbol="FAKE")["eligible"]


def test_revised_export_requires_review_even_when_selected_events_match(tmp_path, monkeypatch):
    path = tmp_path / "nse.csv"
    monkeypatch.setattr(actions, "NSE", path)
    header = b"SYMBOL,SERIES,EX-DATE,PURPOSE,RECORD DATE,FACE VALUE\n"
    selected = b"ABC,EQ,02-Nov-2026,Dividend,02-Nov-2026,5\n"
    other = b"OTHER,EQ,02-Nov-2026,Dividend,02-Nov-2026,10\n"
    original = header + selected + other
    monkeypatch.setattr(actions, "NSE_SHA256", hashlib.sha256(original).hexdigest())
    path.write_bytes(original)
    _, before, _ = actions.references({"ABC"})

    revised = header + other.replace(b",10\n", b",2\n") + selected
    path.write_bytes(revised)
    with pytest.raises(ValueError, match="changed NSE action export"):
        actions.references({"ABC"})

    expected = hashlib.sha256(revised).hexdigest()
    monkeypatch.setattr(actions, "NSE_SHA256", expected)
    _, after, digest = actions.references({"ABC"})
    assert digest == expected
    assert before[0]["source_id"] == "NSE#2"
    assert after == [dict(before[0], source_id="NSE#3")]


def test_reference_is_evidence_not_a_second_event(tmp_path, monkeypatch):
    path = tmp_path / "nse.csv"
    path.write_text("SYMBOL,SERIES,EX-DATE,PURPOSE,RECORD DATE\n"
                    "ABC,EQ,01-Jan-2024,Bonus 2:1,02-Jan-2024\n"
                    "ABC,EQ,02-Nov-2026,Dividend,-\n")
    monkeypatch.setattr(actions, "NSE", path)
    original = path.read_bytes()
    expected = hashlib.sha256(original).hexdigest()
    monkeypatch.setattr(actions, "NSE_SHA256", expected)
    read_bytes = Path.read_bytes

    def replace_after_read(self):
        content = read_bytes(self)
        if self == path:
            path.write_bytes(original.split(b"ABC,EQ,02-Nov")[0])
        return content

    monkeypatch.setattr(Path, "read_bytes", replace_after_read)
    matches, outside, digest = actions.references({"ABC"})
    assert digest == expected
    with pytest.raises(ValueError, match="changed NSE action export"):
        actions.references({"ABC"})
    assert list(matches.values()) == [[(2, "2024-01-02")]]
    assert len(outside) == 1 and outside[0]["status"] == "outside coverage"
    assert not evaluate(nse_record_date="2022-01-07")["eligible"]


@pytest.mark.parametrize("kind", ["split", "reverse_split", "rights", "buyback",
                                  "merger", "demerger", "capital_reduction"])
def test_separate_same_day_notices(kind):
    bonus = evaluate()
    other = dict(bonus, category=kind, source_id="other", raw_subject=kind)
    cash = evaluate("Dividend Rs 4", type="dividend")
    reconcile([bonus, other, cash])
    assert not bonus["eligible"] and not other["eligible"]
    assert cash["status"] == "no adjustment"


def test_split_and_cash_can_coexist():
    split = dict(evaluate(), category="split")
    cash = evaluate("Dividend Rs 4", type="dividend")
    reconcile([split, cash])
    assert split["eligible"] and cash["status"] == "no adjustment"


def test_cancellation_holds_original():
    first = evaluate()
    cancelled = evaluate("Bonus 2:1 withdrawn")
    reconcile([first, cancelled])
    assert not first["eligible"] and not cancelled["eligible"]


@pytest.mark.parametrize("kind", ["bonus", "split", "reverse_split"])
def test_cancelled_cash_notice_is_independent(kind):
    share = dict(evaluate(), category=kind)
    cash = evaluate("Final Dividend Rs 4", type="dividend")
    withdrawn = evaluate("Cancelled Dividend Rs 4", type="dividend")
    reconcile([withdrawn, cash, share])
    assert share["eligible"]
    assert cash["status"] == withdrawn["status"] == "review"


def test_ambiguous_revision_still_blocks_shares():
    bonus = evaluate()
    unknown = evaluate("Previous notice withdrawn")
    reconcile([bonus, unknown])
    assert not bonus["eligible"]


def test_decision_uses_next_session_even_if_record_date_is_same_day():
    bonus = evaluate(record_date=DAY)
    assert bonus["eligible"] and bonus["confirmation_session"] == DAYS[-1]


def test_duplicates_and_conflicts():
    first = evaluate()
    duplicate = first.copy()
    meeting = evaluate("AGM", type="agm")
    reconcile([first, duplicate, meeting])
    assert first["eligible"] and duplicate["status"] == "duplicate"
    assert meeting["status"] == "no adjustment"
    other = evaluate("Bonus 1:1")
    reconcile([first, other])
    assert not first["eligible"] and not other["eligible"]


def test_rename_and_split_boundaries():
    expected = security_history.expected
    assert expected("LTI", ID, date(2022, 12, 2))[0] == "LTI"
    assert expected("LTI", ID, date(2022, 12, 5))[0] == "LTIM"
    assert expected("LTI", ID, date(2026, 2, 27))[0] == "LTM"
    assert expected("IRCTC", "INE335Y01020", date(2021, 10, 28))[1] == "INE335Y01012"
    assert expected("IRCTC", "INE335Y01020", date(2021, 10, 29))[1] == "INE335Y01020"


@pytest.mark.parametrize("problem", ["reuse", "gap", "overlap", "wrong alias", "duplicate"])
def test_identity_requires_both_sources(problem):
    history, rows = sample()
    if problem == "reuse":
        rows[1]["isin"] = "OTHER"
    elif problem == "gap":
        rows.pop(1)
    elif problem == "overlap":
        history.append(dict(history[0], symbol="XYZ"))
    elif problem == "wrong alias":
        rows[1]["symbol"] = "XYZ"
    else:
        rows.append(rows[1])
    daily, _ = security_history.build({"ABC": ID}, history, DAYS, rows)
    assert daily["ABC", DAY]["status"] == "review"


def test_series_and_future_observations():
    history, rows = sample()
    rows[-1]["series"] = "BE"
    baseline, intervals = security_history.build({"ABC": ID}, history, DAYS, rows)
    assert [i["series"] for i in intervals] == ["EQ", "BE"]
    rows[-1]["isin"] = "OTHER"
    changed, _ = security_history.build({"ABC": ID}, history, DAYS, rows)
    assert baseline["ABC", DAY] == changed["ABC", DAY]


def test_publication_failure_preserves_snapshot(tmp_path, monkeypatch):
    root = tmp_path / "processed"
    inputs = [tmp_path / "universe.csv", tmp_path / "raw"]
    for path in inputs:
        path.write_bytes(b"unchanged")
    tables = {"events": [{"symbol": "ABC"}]}
    first = actions.publish(root, tables, {})
    assert actions.publish(root, tables, {}) == first
    pointer = (root / "current.json").read_bytes()

    def interrupt(*args):
        raise OSError("interrupted")

    monkeypatch.setattr(Path, "replace", interrupt)
    with pytest.raises(OSError):
        actions.publish(root, tables, {"changed": True})
    assert (root / "current.json").read_bytes() == pointer
    assert all(path.read_bytes() == b"unchanged" for path in inputs)
