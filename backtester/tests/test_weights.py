"""Contract 1 data, position limits, timing and expanding selection."""
import csv
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from backtester import weights as w


def table(folder, name):
    with (folder / name).open(newline="") as f:
        return list(csv.DictReader(f))


def test_primer_caps_leave_residual_in_cash():
    scores = dict(A=D("1.2"), B=D(".4"), C=-1)
    assert w.allocate(scores) == dict(A=D(".2"), B=D(".2"), C=0)
    assert w.allocate({"A": 0, "B": -1}) == dict(A=0, B=0)
    equal = w.allocate(dict.fromkeys("ABCDEFGHI", 1))
    assert D(".99999999999") < sum(equal.values()) <= 1
    scaled = w.allocate(scores, [D(".03"), D("-.03")]*10)
    assert 0 < scaled["A"] == scaled["B"] < D(".2")
    assert w.allocate(scores, [D(0)]*20) == w.allocate(scores)


def test_fee_budget_and_no_volume_recycling():
    weights = dict(A=D(".2"), B=D(".2"))
    prices = dict(A=(D(10), D(9), 37), B=(D(10), D(11), 38))
    # 20 shares cost more than 200 with fees. A cannot complete 19 both ways.
    final, fees, count, skipped = w.execute(1000, weights, prices)
    assert (final, fees, count, skipped) == (D("1018.601"), D(".399"), 1, 1)
    with pytest.raises(ValueError, match="limits"):
        w.execute(1000, dict.fromkeys("ABCDEF", D(".2")), {})


def quotes(n=31):
    return {date(2024, 12, 15) + timedelta(days=i): {
        s: (D(100), D(100 + k*i), 10**6) for k, s in enumerate("ABC", -1)}
        for i in range(n)}


def test_targets_use_only_information_at_the_decision_close(tmp_path):
    bars = quotes()
    days = list(bars)
    w.evaluate(bars, tmp_path)
    weights = table(tmp_path, "weights.csv")
    assert all(D(r["weight"]) == 0 for r in weights[:27])
    assert D(weights[29]["weight"]) == D(".2")
    trades = [r for r in table(tmp_path, "ledger.csv") if r["model"] == "selected"]
    assert all(int(r["round_trips"]) == 0 for r in trades[:10])
    # A's percentage loss exceeds C's gain over the shorter window.
    # The flat B therefore has a positive standardized score too.
    assert 0 < D(weights[28]["weight"]) < D(".2")
    assert trades[10]["round_trips"] == "2"
    folds = table(tmp_path, "walk_forward.csv")
    assert len(folds) == 2 and folds[1]["training_end"] == "2024-12-31"
    assert folds[1]["selected"] == max(w.MODELS, key=lambda m: D(folds[1][m]))
    bars[days[10]]["C"] = (D(99), D(10), 0)
    w.evaluate(bars, tmp_path)
    assert table(tmp_path, "weights.csv")[:30] == weights[:30]
    assert table(tmp_path, "weights.csv")[32]["weight"] == "0"


def test_generic_runner_sorts_rows_preserves_holes_and_refuses_overwrite(tmp_path):
    source = tmp_path / "scenario.csv"
    bars = quotes()
    del bars[list(bars)[5]]["C"]
    with source.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(w.FIELDS)
        for d in reversed(bars):
            for s, (op, cl, v) in bars[d].items():
                writer.writerow((d, s, op, max(op, cl), min(op, cl), cl, v))
    out = tmp_path / "result"
    w.run(out, prices=source)
    records = table(out, "weights.csv")
    assert len(records) == 93
    assert all(D(row["weight"]) == 0 for row in records[2:45:3])
    with pytest.raises(ValueError, match="fresh"):
        w.run(out, prices=source)


@pytest.mark.parametrize("bad", ["2024-01-02,A,1,2,1,1,-1", "2024-01-02,A,1,1,1,2,1",
                                 "2024-01-02,A,NaN,2,1,1,1", "2024-01-02,A,1,2,1,1,1"])
def test_bad_scenario_input(tmp_path, bad):
    prices = tmp_path / "prices.csv"
    prices.write_text(",".join(w.FIELDS)+"\n2024-01-02,A,1,2,1,1,1\n"+bad+"\n")
    with pytest.raises(ValueError):
        w.run(tmp_path / "out", prices=prices)
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("fault", ["missing", "extra", "-.1", ".200000000001", "NaN", "leverage"])
def test_reject_bad_submission(tmp_path, fault):
    path = tmp_path / "weights.csv"
    rows = [["2024-01-02", s, ".2"] for s in "ABCDEF"]
    if fault == "missing":
        rows.pop(0)
    elif fault == "extra":
        rows[-1][-1] = "0"
        rows.append(rows[0])
    elif fault != "leverage":
        rows[-1][-1] = fault
    w.write_table(path, "date ticker weight", rows)
    with pytest.raises(ValueError):
        w.validate_weights(path, [date(2024, 1, 2)], "ABCDEF")
