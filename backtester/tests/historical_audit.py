"""Opt-in source-backed regressions. Run as a module with a verified v2 study path."""
import csv
import json
import shutil
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from backtester import schema, study, verify
from backtester.engine import simulate
from data import dataset
from data.bhavcopy.calendar import FIRST


def missing_fields(path, info):
    for section, value in info.items():
        modified = info.copy()
        del modified[section]
        path.write_text(json.dumps(modified))
        with pytest.raises(ValueError, match="fields"):
            schema.summary(path)
        if isinstance(value, dict):
            for key in value:
                modified[section] = value.copy()
                del modified[section][key]
                path.write_text(json.dumps(modified))
                with pytest.raises(ValueError, match="fields"):
                    schema.summary(path)
    path.write_text(json.dumps(info))


def false_orders(folder, market, orders, names, scenario, **options):
    intraday = scenario != "overnight_infy"
    result = study.replay(market, names, study.EVALUATION, study.END, orders,
                          intraday=intraday, **options)
    out = folder / scenario
    study.export(result, out)
    study.write_table(out / "periods.csv", schema.STRATEGY["periods"], study.periods(result))
    summary = dict(study.summarize(result), final=result.days[-1].equity,
                   fills=len(result.trades), rejected=len(result.rejected),
                   tickers_filled=len({t.ticker for t in result.trades}))
    if not intraday:
        summary.update(study.dividend_report(result, study.catalogue(), out))
    return summary


def coordinated(folder, market, ticker, day, original, changed):
    info = schema.summary(folder / "summary.json")
    orders = {}
    rows = list(verify.read(folder / "signals.csv"))
    for row in rows:
        if (row["ticker"], row["execution_date"]) == (ticker, day):
            assert row["target"] == original
            row["target"] = changed
        decision = date.fromisoformat(row["decision_date"])
        orders.setdefault(decision, {})[row["ticker"]] = int(row["target"]) if row["target"] else None
    study.write_table(folder / "signals.csv", schema.HEADERS["signals.csv"], (r.values() for r in rows))
    if ticker == "TRIDENT":
        for name in schema.SCENARIOS.keys() - {"intraday_baseline"}:
            path = folder / name / "rejected.csv"
            with path.open(newline="") as stream:
                rejects = list(csv.reader(stream))
            rejects.remove([day, ticker, "5", "non-EQ"])
            study.write_table(path, schema.STRATEGY["rejected"], rejects[1:])
            info[name]["rejected"] -= 1
    else:
        for name, settings in (("intraday", {}), ("double_fee", dict(fee=".002")),
                               ("no_fee", dict(fee="0")), ("slippage_5bps", dict(slip=5))):
            info[name] = false_orders(folder, market, orders, sorted(market.universe), name, **settings)
        study.chart(folder)
    (folder / "summary.json").write_text(json.dumps(info, default=str))
    with pytest.raises(ValueError, match="Incorrect signal.*" + ticker):
        verify.verify(folder)


def holding_through_changes(market):
    """Repeat the seven review windows against the published action catalogue."""
    sessions = market.sessions(study.EVALUATION, study.END)
    cases = set()
    for ex, terms in study.catalogue().items():
        if ex not in sessions:
            continue
        for ticker, kind, ratio, _ in terms:
            if kind not in ("split", "bonus"):
                continue
            i = sessions.index(ex)
            window = sessions[i-2:i+6]
            seen = {}
            def observe(row):
                seen[row.day] = row
                return {}

            result = simulate(market, [ticker], window[0], window[-1], observe,
                              initial_targets={ticker: 5}, cash=100000)
            assert result.paused_closes == (ex,)
            assert tuple(seen) == window[:2] + window[3:-1]
            assert len(result.trades) == 1
            opening = Decimal(str(market.history(ticker, window[0], as_of=window[0])[0]["open"]))
            basis = 5 * opening * Decimal("1.001")
            for day, row in zip(window, result.days, strict=True):
                expected = 5 if day < ex else 5 * ratio
                close = Decimal(str(market.history(ticker, day, as_of=day)[0]["close"]))
                assert row.day == day and row.positions[ticker].shares == expected
                assert row.positions[ticker].cost == basis
                assert row.equity == 100000 - basis + int(expected) * close
                if day in seen:
                    assert seen[day].positions == row.positions and seen[day].equity == row.equity
            cases.add((ticker, kind))
    assert cases == {(s, "split") for s in ("JUBLFOOD", "MAZDOCK", "NAUKRI", "COFORGE")} | {
        (s, "bonus") for s in ("BPCL", "RELIANCE", "METROPOLIS")}
    print("Reconciled all seven held splits and bonuses through confirmation", flush=True)


def run(source):
    market = study.load()
    for ticker, start, end, expected in [
        ("JUBLFOOD", "2022-04-12", "2022-04-19", "99797.425"),
        ("RELIANCE", "2024-10-23", "2024-10-28", "99951.02225"),
    ]:
        last = simulate(market, [ticker], date.fromisoformat(start), date.fromisoformat(end),
                        lambda _: {ticker: 0}, cash=100000, initial_targets={ticker: 5}).days[-1]
        assert not last.positions and last.cash == Decimal(expected)
    print("Historical exits matched", flush=True)
    with TemporaryDirectory(dir=source.resolve().parent) as tmp:
        folder = Path(tmp) / "reports"
        for attack in [("TRIDENT", "2022-01-21", "5", "0"), ("ADANIPORTS", "2026-12-18", "0", "5")]:
            shutil.copytree(source, folder, dirs_exist_ok=True)
            coordinated(folder, market, *attack)
            print("Rejected", attack, flush=True)
        shutil.copytree(source, folder, dirs_exist_ok=True)
        path = folder / "summary.json"
        info = schema.summary(path)
        missing_fields(path, info)
        holding_through_changes(market)
        days = list(map(str, market.sessions(study.EVALUATION, study.END)))
        dates = list(map(str, market.sessions(FIRST, study.END)))
        prices = {(r["date"], r["ticker"]): r for r in verify.read(dataset.OUTPUT)}
        entries, eligible = verify.check_signals(folder, prices, market, verify.signal_inputs(),
                                                 dates, dates.index(days[0]))
        terms = study.catalogue()

        def infy():
            verify.check_infy(folder / "overnight_infy", prices, market, days, entries,
                              eligible, terms, info["overnight_infy"])

        infy()
        for key in ("daily_sharpe_low95", "daily_sharpe_high95", "mean_weight_turnover"):
            original = info["overnight_infy"][key]
            info["overnight_infy"][key] = "0"
            with pytest.raises(ValueError, match=key):
                infy()
            info["overnight_infy"][key] = original
        info["overnight_infy"]["gross_final"] = "99999999"
        with pytest.raises(ValueError, match="gross_final"):
            infy()
        orders = study.decisions(market, ["INFY"], study.EVALUATION, study.END)
        first_buy = next(d for d, order in orders.items() if order["INFY"] == 5)
        orders[first_buy]["INFY"] = 0
        info["overnight_infy"] = false_orders(folder, market, orders, ["INFY"], "overnight_infy")
        path.write_text(json.dumps(info, default=str))
        with pytest.raises(ValueError, match="Incorrect INFY trade"):
            verify.verify(folder)
        print("Rejected missing fields, false headline and coordinated INFY ledgers", flush=True)
        shutil.copytree(source, folder, dirs_exist_ok=True)
        chart = folder / "equity.svg"
        chart.write_bytes(b"<svg/>")
        with pytest.raises(ValueError, match="Chart"):
            verify.verify(folder)
        assert chart.read_bytes() == b"<svg/>"
        print("Rejected damaged chart without writing", flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
