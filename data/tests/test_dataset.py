import csv
import json
from datetime import date, timedelta

import pytest

from data import actions, dataset, market, pipeline

DAYS = [date(2024, 1, 1) + timedelta(days=i) for i in range(5)]
MEMBERS = {"A": "OLD"}


def bar(index, series="EQ"):
    return dict(security_id="A", date=DAYS[index], frozen="OLD", series=series,
                symbol="OLD" if index < 2 else "NEW", isin="A" if index < 2 else "B",
                open=10.0, high=11.0, low=9.0, close=10.123456789012345,
                volume=9007199254740993, turnover=12.34, eligible=series == "EQ",
                adjusted_close=5, references="future", factor="2")


def sample(days=DAYS):
    bars = [bar(0), bar(1), bar(2), bar(3, "BE")]
    cells = []
    gaps = []
    for i, day in enumerate(days):
        row = bars[i] if i < len(bars) else {}
        eq = row.get("series") == "EQ"
        cells.append(dict(security_id="A", date=day, series=row.get("series", ""),
                          symbol=row.get("symbol", ""), isin=row.get("isin", ""),
                          observed=bool(row), indicator_input=eq, ready_2=i == 1,
                          schedule_permitted=i != 4, restriction="weekly" if i == 4 else ""))
        if not row:
            gaps.append(dict(security_id="A", frozen="OLD", date=str(day), category="future"))
    return bars, cells, gaps


def history(days=DAYS, *, include_split=True):
    bars, cells, gaps = sample(days)
    grid = dataset.reconcile(MEMBERS, days, cells, bars, gaps)
    split = dict(category="split", security_id="A", eligible="True", status="ready",
                 ex_date=str(DAYS[2]), confirmation_session=str(DAYS[3]), announcement=str(DAYS[3]),
                 series="EQ", identity="resolved", review="", ratio="2:1", factor="2",
                 old_face="10", new_face="5", source_id="test")
    rights = dict(category="rights", security_id="A", eligible="False", status="portfolio",
                  ex_date=str(DAYS[0]), announcement=str(DAYS[3]))
    events = [split, rights] if include_split else [rights]
    return market.Market(MEMBERS, days, bars, grid, events, [])


def test_export_orders_frozen_keys_preserves_precision_and_rejects_duplicates(tmp_path):
    path = tmp_path / "prices.csv"
    bars, cells, gaps = sample()
    grid = dataset.reconcile(MEMBERS, DAYS, cells, bars, gaps)
    second = dict(bar(0), frozen="ABC", security_id="B")
    grid["B", DAYS[0]] = cells[0]
    assert dataset.write_prices(path, [*reversed(bars), second], grid) == 4
    with path.open() as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == ["date", "ticker", "open", "high", "low", "close", "volume"]
        rows = list(reader)
    assert [(r["date"], r["ticker"]) for r in rows] == [
        (str(DAYS[0]), "ABC"), (str(DAYS[0]), "OLD"), (str(DAYS[1]), "OLD"), (str(DAYS[2]), "OLD")]
    assert int(rows[0]["volume"]) == 9007199254740993
    assert float(rows[0]["close"]) == bars[0]["close"]
    with pytest.raises(ValueError, match="Duplicate"):
        dataset.write_prices(path, [bar(0), bar(0)], grid)


def test_reconcile_detects_duplicate_rows_and_lost_gaps():
    bars, cells, gaps = sample()
    for coverage, records, missing in [
            (cells[:-1], bars, gaps), (cells + cells[:1], bars, gaps),
            (cells, bars * 2, gaps), (cells, bars, []), (cells, bars, gaps * 2),
            (cells, [dict(bars[0], isin="unexpected"), *bars[1:]], gaps)]:
        with pytest.raises(ValueError):
            dataset.reconcile(MEMBERS, DAYS, coverage, records, missing)


def test_publication_is_repeatable_and_preserves_existing_files(tmp_path):
    output = tmp_path / "prices.csv"
    exports = tmp_path / "exports"
    bars, cells, gaps = sample()
    grid = dataset.reconcile(MEMBERS, DAYS, cells, bars, gaps)

    def publish():
        return dataset.publish(output, exports, {"version": "abc"}, bars, grid, "cohort")

    first = publish()
    original = output.read_bytes()
    assert first == publish()
    assert (first / "prices.csv").read_bytes() == original
    grid["A", DAYS[1]]["schedule_permitted"] = False
    with pytest.raises(ValueError, match="eligibility"):
        publish()
    assert output.read_bytes() == original
    grid["A", DAYS[1]]["schedule_permitted"] = True
    output.write_bytes(b"unrelated")
    with pytest.raises(ValueError, match="differs"):
        publish()
    assert output.read_bytes() == b"unrelated"
    assert (first / "prices.csv").read_bytes() == original


def test_extend_archived_export_only_when_prior_rows_are_identical(tmp_path):
    output = tmp_path / "prices.csv"
    exports = tmp_path / "exports"
    bars, cells, gaps = sample()
    grid = dataset.reconcile(MEMBERS, DAYS, cells, bars, gaps)
    prior = dataset.publish(output, exports, {"version": "old"}, bars[:1], grid, "cohort")
    before = output.read_bytes()
    with pytest.raises(ValueError, match="differs"):
        dataset.publish(output, exports, {"version": "bad"}, bars[1:], grid, "cohort")
    dataset.publish(output, exports, {"version": "new"}, bars, grid, "cohort")
    assert output.read_bytes().startswith(before) and output.read_bytes() != before
    assert (prior / "prices.csv").read_bytes() == before


def test_stale_corrupt_and_missing_inputs(tmp_path):
    folder = actions.publish(tmp_path, {}, {"example": 1})
    pointer = json.loads((tmp_path / "current.json").read_text())
    assert dataset.checked(tmp_path, pointer)[0] == folder
    with pytest.raises(ValueError, match="Stale"):
        dataset.checked(tmp_path, {"version": "old"})
    path = folder / "corporate_actions_summary.json"
    path.write_bytes(b"damaged")
    with pytest.raises(ValueError, match="Damaged"):
        dataset.checked(tmp_path)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        dataset.checked(tmp_path)


@pytest.mark.parametrize("failures", [1, 4])
def test_snapshot_rename_retries_without_partial_prices(tmp_path, monkeypatch, failures):
    output = tmp_path / "prices.csv"
    exports = tmp_path / "exports"
    bars, cells, gaps = sample()
    grid = dataset.reconcile(MEMBERS, DAYS, cells, bars, gaps)
    rename = dataset.Path.rename
    attempts = []

    def busy(source, target):
        if source.name == "snapshot":
            attempts.append(target)
            if len(attempts) <= failures:
                raise PermissionError("busy")
        return rename(source, target)

    monkeypatch.setattr(dataset.Path, "rename", busy)
    args = output, exports, {"version": "abc"}, bars, grid, "cohort"
    if failures == 1:
        folder = dataset.publish(*args)
        assert output.read_bytes() == (folder / "prices.csv").read_bytes()
    else:
        with pytest.raises(PermissionError):
            dataset.publish(*args)
        assert not output.exists() and not (exports / "abc").exists()
        assert len(attempts) == 4


def test_as_of_information_and_delayed_confirmation():
    data = history()
    assert data.universe == ("OLD",)
    previous = data.history("OLD", DAYS[0], as_of=DAYS[2], opening=True)
    assert [row["date"] for row in previous] == DAYS[:2]
    assert previous[-1]["isin"] == "A" and previous[-1]["ticker"] == "OLD"
    assert not {"references", "factor", "adjusted_close", "security_id"} & previous[-1].keys()
    assert data.status("OLD", DAYS[2], opening=True)["date"] == DAYS[1]
    assert data.ready("OLD", DAYS[2], 2, opening=True)
    assert not data.ready("OLD", DAYS[2], 2)
    before = data.history("OLD", DAYS[0], as_of=DAYS[1], adjusted=True)
    assert before[0]["factor"] == 1 and before[0]["economic_boundaries"] == ()
    control = history(include_split=False)
    for day, opening in [(DAYS[2], False), (DAYS[3], False), (DAYS[4], True)]:
        query = dict(as_of=day, adjusted=True, opening=opening)
        assert data.history("OLD", DAYS[0], **query) == control.history("OLD", DAYS[0], **query)
    assert data.events("OLD", as_of=DAYS[3]) == []
    assert data.events("OLD", as_of=DAYS[4], opening=True) == []
    assert data.events("OLD", as_of=DAYS[4])[0]["factor"] == "2"
    after = data.history("OLD", DAYS[0], as_of=DAYS[4], adjusted=True)
    assert after[0]["economic_boundaries"] == ((DAYS[0], "rights"),)
    assert [r["factor"] for r in after] == [2, 2, 1]
    assert after[-1]["ticker"] == "NEW" and after[-1]["isin"] == "B"
    assert after[0]["volume"] == previous[0]["volume"] * 2
    assert after == data.history("OLD", DAYS[0], as_of=DAYS[4], adjusted=True)


def test_share_confirmation_is_specific_to_notice_and_component():
    data = history()
    original, = data._changes
    data._changes.extend([dict(original, source_id="other"), dict(original, component="2")])
    events = data.events("OLD", as_of=DAYS[-1])
    assert [event["event_id"] for event in events] == [original["source_id"]]


@pytest.mark.parametrize("origin,successor,day,published", [
    ("INOXLEISUR", "PVR", "2023-02-06", "2023-02-07"),
    ("MINDTREE", "LTI", "2022-11-14", "2022-11-14"),
    ("TATACOFFEE", "TATACONSUM", "2024-01-01", "2023-12-28"),
    ("TV18BRDCST", "NETWORK18", "2024-10-16", "2024-10-04"),
])
def test_scheme_warning_obeys_boundary_filing_on_both_sides(origin, successor, day, published):
    effective = date.fromisoformat(day)
    visible = max(effective, date.fromisoformat(published) + timedelta(days=1))
    days = [visible - timedelta(days=1), visible]
    scheme = next(row for row in actions.RELATIONS if row[0] == origin)
    relation = dict(predecessor=origin, successor=successor, effective=scheme[2], record_date=scheme[3])
    label = "scheme effective" if scheme[2] else "scheme record"
    members = {"A": origin, "B": successor}
    bars = []
    grid = {}
    for key in members:
        for session in days:
            bars.append(dict(bar(0), date=session, security_id=key))
            grid[key, session] = {}
    data = market.Market(members, days, bars, grid, [], [relation])
    for ticker in members.values():
        early = data.history(ticker, days[0], as_of=visible, adjusted=True, opening=True)
        assert early[0]["economic_boundaries"] == ()
        current = data.history(ticker, days[0], as_of=visible, adjusted=True)
        assert current[0]["economic_boundaries"] == ((effective, label),)


def test_unmapped_scheme_cannot_publish_an_ungated_warning():
    scheme = dict(predecessor="OLD", successor="NEW", effective=str(DAYS[0]), record_date="")
    with pytest.raises(ValueError, match="Missing scheme disclosure"):
        market.Market(MEMBERS, DAYS, [], {}, [], [scheme])


def test_missing_be_restricted_and_extended_coverage():
    data = history()
    assert data.history("OLD", DAYS[3], as_of=DAYS[4])[0]["series"] == "BE"
    assert data.history("OLD", DAYS[4], as_of=DAYS[4]) == []
    assert not data.status("OLD", DAYS[4])["observed"]
    assert "category" not in data.status("OLD", DAYS[4])
    assert data.schedule("OLD", DAYS[4]) == dict(schedule_permitted=False, restriction="weekly")
    next_day = date(2024, 1, 8)
    with pytest.raises(ValueError):
        data.status("OLD", next_day)
    extended = history(DAYS + [next_day])
    assert extended.sessions(DAYS[-1], next_day) == (DAYS[-1], next_day)
    assert extended.status("OLD", DAYS[2]) == data.status("OLD", DAYS[2])
    assert not extended.status("OLD", next_day)["observed"]


def test_invalid_queries_fail_explicitly():
    data = history()
    with pytest.raises(ValueError, match="Unknown"):
        data.status("NEW", DAYS[0])
    with pytest.raises(ValueError, match="Lookback"):
        data.ready("OLD", DAYS[0], 3)
    with pytest.raises(ValueError, match="preceding"):
        data.history("OLD", DAYS[0], as_of=DAYS[0], opening=True)
    with pytest.raises(ValueError):
        data.history("OLD", DAYS[2], as_of=DAYS[1])
    with pytest.raises(ValueError):
        data.status("OLD", DAYS[0] - timedelta(days=1))
    with pytest.raises(ValueError):
        data.sessions(date(2020, 1, 1), DAYS[0])


def test_manifest_checks_are_read_only(tmp_path, monkeypatch):
    source = actions.source
    path = tmp_path / "file"
    path.write_bytes(b"verified")
    monkeypatch.setattr(source, "FILES", {"file": (8, dataset.digest(path))})
    with pytest.raises(FileNotFoundError):
        source.verify_local(tmp_path)
    assert list(tmp_path.iterdir()) == [path]
    source.acquire(tmp_path)
    manifest = tmp_path / "manifest.json"
    original = manifest.read_bytes()
    source.verify_local(tmp_path)
    assert manifest.read_bytes() == original
    path.write_bytes(b"corrupt!")
    with pytest.raises(ValueError, match="differs"):
        source.verify_local(tmp_path)
    assert path.read_bytes() == b"corrupt!" and manifest.read_bytes() == original


def test_future_extension_requires_matching_pins_and_actual_sessions(monkeypatch):
    from types import SimpleNamespace

    provider = pipeline.tejhq
    plan = {day: ("regular", "fixture") for day in DAYS}
    monkeypatch.setattr(pipeline, "calendar", lambda start, end, path: {d: plan[d] for d in DAYS if d <= end})
    rows = [SimpleNamespace(date=day, series="EQ") for day in DAYS[:-1]]
    monkeypatch.setattr(pipeline.hybrid, "read_observations", lambda *args: rows)
    monkeypatch.setattr(provider, "COVERAGE_END", DAYS[-2])
    monkeypatch.setattr(actions.source, "END", DAYS[-2])
    pipeline.check_sessions(provider.COVERAGE_END)
    monkeypatch.setattr(provider, "COVERAGE_END", DAYS[-1])
    with pytest.raises(ValueError, match="pins"):
        pipeline.check_sessions(provider.COVERAGE_END)
    monkeypatch.setattr(actions.source, "END", DAYS[-1])
    with pytest.raises(ValueError, match="coverage"):
        pipeline.check_sessions(provider.COVERAGE_END)
    rows.append(SimpleNamespace(date=DAYS[-1], series="EQ"))
    pipeline.check_sessions(provider.COVERAGE_END)
    monkeypatch.setattr(provider, "REVISION", "unreviewed")
    with pytest.raises(ValueError, match="pins"):
        pipeline.check_sessions(provider.COVERAGE_END)


def test_load_rejects_changed_convenience_copy(tmp_path, monkeypatch):
    bars, cells, gaps = sample()
    grid = dataset.reconcile(MEMBERS, DAYS, cells, bars, gaps)
    pointer = {"version": "version"}
    cohort = tmp_path / "universe.csv"
    cohort.write_text("synthetic cohort")
    output = tmp_path / "prices.csv"
    exports = tmp_path / "exports"
    folder = dataset.publish(output, exports, pointer, bars, grid, dataset.digest(cohort))
    monkeypatch.setattr(dataset, "EXPORTS", exports)
    monkeypatch.setattr(dataset, "OUTPUT", output)
    monkeypatch.setattr(dataset.universe, "OUTPUT", cohort)
    summary = {"series": {"EQ": 3}}
    monkeypatch.setattr(dataset, "sources", lambda: (folder, pointer, summary, tmp_path))
    monkeypatch.setattr(dataset, "read_tables", lambda *args: (MEMBERS, DAYS, bars, grid))
    monkeypatch.setattr(actions, "read", lambda path: [])
    assert market.load().universe == ("OLD",)
    output.write_text("incomplete")
    with pytest.raises(ValueError, match="corrupt"):
        market.load()
