from dataclasses import replace
from datetime import date
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from data import portfolio_events as reports
from data.entitlements import (Leg, Rights, Scheme, applicable, combine_claims,
                               entitlements, received_line_available, validate)
from data.share_basis import ShareBasis

DAY = date(2023, 4, 3)
LEG = Leg("industrial", "NEW", "target", "1:1", "review", "2023-05-01")
BASE = Scheme("OLD", "source", "demerger", "2023-04-03", "2023-03-14",
              "terms", "terms later", (LEG,), "review credit", ex="2023-04-03")
OFFER = Rights("RE", "temporary", "2023-04-05", "2023-04-10", "2023-04-15",
               Decimal(5), Decimal(530), Decimal("133.75"))
RIGHTS = replace(BASE, category="rights", rights=OFFER,
                 legs=(replace(LEG, ratio="1:14", isin="partly"),))


def test_application_and_call_are_distinct():
    claim, = entitlements(RIGHTS, 100, choice="subscribe")
    assert claim["exact"] == Fraction(50, 7)
    assert claim["whole"] == claim["requested"] == 7
    assert claim["remainder"] == Fraction(1, 7)
    assert claim["application"] == Decimal("936.25")
    assert claim["balance"] == Decimal("2808.75")
    assert claim["commitment"] == 3745
    assert claim["target"] == "partly"
    assert entitlements(RIGHTS, 13, choice="subscribe")[0]["requested"] == 0


@pytest.mark.parametrize("decision", [None, "sell", "decline"])
def test_optional_rights_create_no_free_shares(decision):
    claim, = entitlements(RIGHTS, 28, choice=decision)
    assert claim["requested"] == 0 and claim["whole"] == 2
    assert claim["target"] == "temporary" and claim["proceeds"] is None
    with pytest.raises(ValueError):
        combine_claims([claim])


def test_no_partly_paid_alias():
    with pytest.raises(ValueError):
        validate([replace(RIGHTS, legs=(replace(LEG, isin="source"),))])


def test_multiple_targets_and_exact_fractions():
    other = Leg("energy", "ENERGY", "energy", "2:3", "trust sale", leg_id="energy")
    event = replace(BASE, legs=(LEG, other))
    first, second = entitlements(event, 100)
    assert first["whole"] == 100 and first["remainder"] == 0
    assert second["whole"] == 66 and second["remainder"] == Fraction(2, 3)
    assert second["cash_in_lieu"] is None


def test_merger_origins_and_replay():
    merger = replace(BASE, category="merger", legs=(replace(LEG, ratio="73:100"),))
    claims = entitlements(merger, 1) + entitlements(replace(merger, isin="another"), 100)
    totals = combine_claims(claims)
    assert totals["target"]["exact"] == Fraction(7373, 100)
    assert len(totals["target"]["origins"]) == 2
    with pytest.raises(ValueError):
        combine_claims(claims * 2)


def test_two_legs_do_not_round_together():
    event = replace(BASE, category="restructuring",
                    legs=(replace(LEG, ratio="1:22"), replace(LEG, label="other", ratio="14:55", leg_id="other")))
    claims = entitlements(event, 100)
    assert sum(c["whole"] for c in claims) == 29
    assert combine_claims(claims)["target"]["exact"] == 30


@pytest.mark.parametrize("bad", ["0:1", "1:0", "-1:1", "a:b", "1:1:1"])
def test_invalid_ratio(bad):
    with pytest.raises(ValueError):
        entitlements(replace(BASE, legs=(replace(LEG, ratio=bad),)), 1)


@pytest.mark.parametrize("bad", [-1, 1.5, True])
def test_invalid_holdings(bad):
    with pytest.raises(ValueError):
        entitlements(BASE, bad)


@pytest.mark.parametrize("bad", [dict(record="2023-02-30"), dict(ex="2023-04-04"),
                                 dict(allotment="2023-01-01"), dict(legs=(LEG, LEG)),
                                 dict(category="split"), dict(category="bonus")])
def test_invalid_scheme(bad):
    with pytest.raises(ValueError):
        validate([replace(BASE, **bad)])


def test_duplicate_or_conflicting_source():
    with pytest.raises(ValueError):
        validate([BASE, replace(BASE, legs=(replace(LEG, ratio="2:1"),))])
    row = dict(eligible="False", status="portfolio", frozen="OLD")
    with pytest.raises(ValueError, match="Duplicate"):
        reports.verify_links([row, row], [], [])


def test_observation_alone_does_not_unlock_delivered_lot():
    later = date(2023, 5, 1)
    assert not received_line_available(DAY, credited=None, listed=DAY, observation=DAY)
    assert not received_line_available(DAY, credited=DAY, listed=None, observation=DAY)
    assert not received_line_available(DAY, credited=DAY, listed=later, observation=DAY)
    assert not received_line_available(later, credited=DAY, listed=later, observation=DAY)
    assert not received_line_available(later, credited=DAY, listed=DAY, observation=later,
                                       suspension=later)
    assert received_line_available(later, credited=DAY, listed=later, observation=later)


@pytest.mark.parametrize("frozen", [{}, {"target": "OLDNAME"}])
def test_registry_cannot_expand_strategy_and_keeps_missing_prices(frozen):
    line = reports.coverage("target", "NEW", "received", str(DAY), str(DAY), {}, [DAY], frozen)
    assert line["frozen_member"] == bool(frozen)
    assert not line["adds_strategy_member"]
    assert line["missing"] == 1 and line["first_open_inr"] is None


def test_release_is_strict_and_future_metadata_is_hidden():
    evidence = {"terms": {"document_date": ""}}
    assert not applicable([BASE], evidence, as_of=DAY)
    evidence["terms"]["document_date"] = "2023-04-03"
    assert not applicable([BASE], evidence, as_of=DAY)
    after = date(2023, 4, 4)
    terms, = applicable([BASE], evidence, as_of=after)
    altered = replace(BASE, legs=(replace(LEG, ticker="RENAMED", listing="2023-09-01"),))
    assert applicable([altered], evidence, as_of=after) == [terms]
    assert "target" not in str(terms) and "listing" not in terms
    evidence["terms"]["document_date"] = "2023-03-30"
    assert not applicable([BASE], evidence, as_of=date(2023, 4, 2))


def test_final_call_is_not_an_initial_term():
    before = reports.events_as_of(date(2025, 12, 18))
    after = reports.events_as_of(date(2025, 12, 19))
    assert all(r["category"] != "call notice" for r in before)
    assert after[-1]["amount"] == Decimal("401.25")
    assert after[-1]["origin"] != before[0]["origin"]


def test_factor_guard_and_audit_agreement():
    fake = dict(eligible="True", category="demerger", status="ready", identity="resolved",
                series="EQ", review="", security_id="A", ex_date=str(DAY), ratio="1:1")
    with pytest.raises(ValueError, match="Portfolio action"):
        reports.verify_links([fake], [], [])
    with pytest.raises(ValueError, match="Unsupported adjustment"):
        ShareBasis([], [fake], DAY, {})


def test_inconsistent_approved_factor_and_relationship():
    split = dict(source_id="a", component="1", factor="2", category="split",
                 security_id="S", ex_date=str(DAY), eligible="True", status="ready")
    with pytest.raises(ValueError, match="Share factors"):
        reports.verify_links([split], [], [dict(split, category="demerger")])


def test_conflicting_scheme_ratio(monkeypatch):
    monkeypatch.setattr(reports, "SCHEMES", [BASE])
    link = dict(predecessor="OLD", successor="NEW", eligible="False", record_date=BASE.record,
                effective="", entitlement="2:1")
    with pytest.raises(ValueError, match="predecessor"):
        reports.verify_links([], [link], [])


def test_call_requires_correct_security_and_sequence(monkeypatch):
    with pytest.raises(ValueError, match="partly paid"):
        reports.check_call(RIGHTS)
    monkeypatch.setitem(reports.CALL, "isin", "partly")
    monkeypatch.setitem(reports.CALL, "opens", "2027-01-01")
    with pytest.raises(ValueError, match="timeline"):
        reports.check_call(RIGHTS)


def test_parent_gap_is_not_a_valuation():
    earlier = date(2023, 3, 31)
    observations = {earlier: {"close": 104.5}, DAY: {"open": 92.45}}
    row = reports.price_discovery(BASE, observations, [earlier, DAY])
    assert row["difference_inr"] == Decimal("12.05")
    assert not row["valuation"]


def test_atomic_repeat_and_interruption(tmp_path, monkeypatch):
    monkeypatch.setattr(reports, "OUTPUT", tmp_path)
    summary = {"revision": "a"}
    monkeypatch.setattr(reports, "build", lambda: ({"events": [{"ticker": "OLD"}]}, summary))
    first = reports.publish()
    assert reports.publish() == first
    pointer = (tmp_path / "current.json").read_bytes()
    summary["revision"] = "b"

    def interrupt(*args):
        raise OSError("interrupted")

    monkeypatch.setattr(Path, "replace", interrupt)
    with pytest.raises(OSError):
        reports.publish()
    assert (tmp_path / "current.json").read_bytes() == pointer


def test_renaming_cannot_create_an_entitlement():
    renamed = replace(LEG, label="revised name")
    first = entitlements(BASE, 100)
    second = entitlements(replace(BASE, legs=(renamed,)), 100)
    with pytest.raises(ValueError, match="Repeated claim"):
        combine_claims(first + second)
    with pytest.raises(ValueError, match="incomplete leg"):
        validate([replace(BASE, category="restructuring", legs=(LEG, renamed))])


@pytest.mark.parametrize("symbol,isin", [("WRONG", "target"), ("NEW", "wrong")])
def test_conflicting_supporting_identity(symbol, isin):
    markets = {"target": {DAY: dict(symbol=symbol, isin=isin)}}
    with pytest.raises(ValueError, match="identity mismatch"):
        reports.coverage("target", "NEW", "received", str(DAY), str(DAY), markets, [DAY], {})


@pytest.mark.parametrize("ticker,alias,day", [
    ("LTI", "LTIM", "2022-12-05"), ("LTI", "LTM", "2026-02-27"),
    ("TATAMOTORS", "TMPV", "2025-10-24"), ("PVR", "PVRINOX", "2023-05-12")])
def test_verified_supporting_rename(ticker, alias, day):
    session = date.fromisoformat(day)
    market = {"id": {session: dict(symbol=alias, isin="id", date=session,
                                   series="EQ", open=1, close=1)}}
    line = reports.coverage("id", ticker, "received", day, day, market, [session], {})
    assert line["symbols"] == alias


def test_future_invalid_events_and_delivery_do_not_affect_history():
    evidence = {"terms": {"document_date": "2023-04-01"}}
    expected = applicable([BASE], evidence, as_of=DAY)
    future = replace(BASE, record="2024-01-01", legs=())
    invalid_delivery = replace(BASE, allotment="bad", legs=(replace(LEG, listing="bad"),))
    assert applicable([future, future, invalid_delivery], evidence, as_of=DAY) == expected
    with pytest.raises(ValueError):
        validate([invalid_delivery])
    with pytest.raises(ValueError):
        applicable([BASE, BASE], evidence, as_of=DAY)
    with pytest.raises(ValueError):
        applicable([replace(BASE, legs=(replace(LEG, ratio="0:1"),))], evidence, as_of=DAY)


def test_future_evidence_and_future_duplicate_are_isolated(monkeypatch):
    as_of = date(2023, 8, 22)
    expected = reports.events_as_of(as_of)
    rows = reports.actions.read(reports.EVIDENCE)
    rows.append(dict(key="ved", document_date="2026-04-20", url="invalid"))
    monkeypatch.setattr(reports.actions, "read", lambda path: rows)
    monkeypatch.setattr(reports, "SCHEMES", reports.SCHEMES + (reports.SCHEMES[-1],))
    assert reports.events_as_of(as_of) == expected
    with pytest.raises(ValueError):
        reports.evidence_index()
