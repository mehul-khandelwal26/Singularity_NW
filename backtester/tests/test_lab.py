import pytest

from backtester.lab import PRACTICE, exercise


@pytest.fixture
def prices(tmp_path):
    path = tmp_path / "lab_prices.csv"
    path.write_bytes((PRACTICE / path.name).read_bytes())
    return path


def test_reference_and_zero_fees_a(prices):
    assert exercise(prices) == (PRACTICE / "expected.txt").read_text()
    assert exercise(prices, fee_rate=0).splitlines()[-1].split()[5] == "1040.00"


def test_constant_prices_b(prices):
    rows = prices.read_text().splitlines()
    prices.write_text(rows[0] + "\n" + "".join(row[:10] + ",100,100\n" for row in rows[1:]))
    assert exercise(prices).splitlines()[-1].split()[5] == "999.00"


def test_future_open_c(prices):
    original = exercise(prices).splitlines()
    prices.write_text(prices.read_text().replace("09,110,", "09,90,"))
    changed = exercise(prices).splitlines()
    assert original[:4] == changed[:4]
    assert changed[-1].split()[5] == "939.04"


def test_zero_close_d(prices):
    prices.write_text(prices.read_text().replace("109,99", "109,0"))
    with pytest.raises(ValueError, match="Bad price on 2026-01-07"):
        exercise(prices)


@pytest.mark.parametrize("indices", [(0,1,2,2,3,4,5), (0,1,3,2,4,5), (0,1,2,3,4)])
def test_invalid_dates_e(prices, indices):
    rows = prices.read_text().splitlines()
    prices.write_text("\n".join(rows[i] for i in indices))
    with pytest.raises(ValueError, match="dates|Dates"):
        exercise(prices)


def test_no_borrowing(prices):
    with pytest.raises(ValueError, match="Insufficient cash"):
        exercise(prices, cash=510)
