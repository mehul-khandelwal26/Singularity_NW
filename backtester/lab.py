"""Guide 01 five-session exercise. Run python -m backtester.lab."""
import argparse
import csv
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory

from data.cleaning import EVALUATION
from .portfolio import Portfolio, amount, precision
from .quotes import adjusted_closes, check_bar, checked_sessions, permitted

PRACTICE = Path(__file__).with_name("practice")


def read_prices(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != ["date", "open", "close"]:
            raise ValueError("Expected date,open,close")
        rows = []
        for stamp, opening, close in reader:
            day = date.fromisoformat(stamp)
            if stamp != day.isoformat() or (rows and rows[-1][0] >= day):
                raise ValueError("Dates must be distinct and strictly increasing in YYYY-MM-DD format")
            try:
                rows.append((day, amount(opening), amount(close)))
            except (InvalidOperation, ValueError) as exc:
                raise ValueError(f"Bad price on {day}") from exc
    if len(rows) != 5:
        raise ValueError("Expected exactly five dates")
    return rows


@precision()
def exercise(path, *, cash=1000, shares=5, buy=2, sell=5, fee_rate="0.001"):
    return _calculate(path, cash, shares, buy, sell, fee_rate)[0]


@precision(128)
def _calculate(path, cash, shares, buy, sell, fee_rate):
    if (any(type(n) is not int for n in (buy, sell, shares))
            or not 1 <= buy < sell <= 5 or shares <= 0):
        raise ValueError("Expected positive shares and 1 <= buy < sell <= 5")
    account = Portfolio(cash, fee_rate)
    prices = read_prices(path)
    lines = []
    balances = [account.cash]
    previous = None
    for i, (day, opening, close) in enumerate(prices, 1):
        delta = shares if i == buy else -shares if i == sell else 0
        fee = account.trade("LAB", delta, opening) if delta else Decimal(0)
        equity = account.equity({"LAB": close})
        balances.append(equity)
        change = "NA NA"
        if previous is not None:
            ratio = close / previous
            change = f"{(ratio - 1)*100:.2f} {ratio.ln()*100:.2f}"
        lines.append(f"{day} {delta} {account.quantity('LAB')} {fee:.2f} "
                     f"{account.cash:.2f} {equity:.2f} {change}")
        previous = close
    return "\n".join(lines) + "\n", balances


@precision(128)
def real_lab(market, ticker, start, end, folder):
    if start < EVALUATION:
        raise ValueError("Warm-up dates cannot be traded")
    dates = checked_sessions(market, start, end)
    if len(dates) != 5:
        raise ValueError("Select five consecutive trading sessions")
    prices = tuple(market.history(ticker, start, as_of=end))
    for row in prices:
        check_bar(market, ticker, row["date"], row)
    adjusted = tuple(market.history(ticker, start, as_of=end, adjusted=True))
    if (tuple(b["date"] for b in prices) != tuple(dates)
            or tuple(b["date"] for b in adjusted) != tuple(dates)
            or any(b["factor"] != 1 for b in adjusted)
            or any(b["series"] != "EQ" or b["volume"] <= 0
                   or (b["date"] in (dates[0], dates[3]) and b["volume"] < 10)
                   or not permitted(market, ticker, b["date"])
                   or market.status(ticker, b["date"])["pending_adjustment"]
                   or market.status(ticker, b["date"])["distribution_reset"]
                   for b in prices)):
        raise ValueError("Choose five tradable EQ sessions without a share change")
    adjusted_closes(market, ticker, dates, adjusted, prices=prices)
    # Stage all three files on the destination volume. Never reuse a
    # previous hand-in or publish a partial result on a failed calculation.
    folder = Path(folder)
    folder.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder.parent) as tmp:
        staged = Path(tmp) / "result"
        staged.mkdir()
        output = _publish_lab(staged, prices, ticker, dates)
        if folder.exists():
            if folder.is_symlink() or not folder.is_dir() or any(folder.iterdir()):
                raise ValueError("Use a fresh lab output directory")
            folder.rmdir()
        staged.rename(folder)
    return output


def _publish_lab(folder, prices, ticker, dates):
    path = folder / "lab_prices.csv"
    with path.open("w", newline="", encoding="utf8") as file:
        writer = csv.writer(file)
        writer.writerow(["date", "open", "close"])
        writer.writerows((b["date"], b["open"], b["close"]) for b in prices)
    output, balances = _calculate(path, 100000, 10, 1, 4, "0.001")
    b, s = amount(prices[0]["open"]), amount(prices[3]["open"])
    fees = Decimal("0.01") * (b+s)
    expected = 100000 + 10*(s-b) - fees
    if output.splitlines()[-1].split()[5] != f"{expected:.2f}":
        raise ArithmeticError("Final equity mismatch")
    (folder / "actual.txt").write_text(output, encoding="utf8")
    values = read_prices(path)
    changes = [(values[i][2]/values[i-1][2]-1, dates[i]) for i in range(1, 5)]
    move, day = max(changes, key=lambda pair: abs(pair[0]))
    # Keep the earliest session in an exact tie. Round only for display.
    diff, i = max(((value - balances[i], i) for i, value in enumerate(balances[1:])),
                  key=lambda x: abs(x[0]))
    reason = {0: "bought ten shares at the open and paid the buy fee",
              3: "sold ten shares at the open and paid the sale fee"}.get(
                  i, "held ten shares as the close moved")
    (folder / "observations.txt").write_text(
        f"{ticker} largest close-to-close move on {day} was {move:+.2%}.\n"
        f"Largest daily account change on {dates[i]} was INR {diff:+.2f} because we {reason}.\n"
        f"Fees from {dates[0]} to {dates[3]} totalled INR {fees:.2f}. Final equity was INR {expected:.2f}.\n",
        encoding="utf8")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--real", metavar="TICKER")
    parser.add_argument("--output", type=Path, default=Path("build/lab"))
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 12, 14))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 18))
    args = parser.parse_args()
    if args.real:
        from data.market import load
        print(real_lab(load(), args.real, args.start, args.end, args.output), end="")
    else:
        print(exercise(PRACTICE / "lab_prices.csv"), end="")
