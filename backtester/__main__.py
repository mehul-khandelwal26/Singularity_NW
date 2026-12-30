"""Run a five-session accounting example on local NSE data."""
import argparse
from datetime import date
from pathlib import Path

from data.market import load
from .engine import simulate
from .report import export, summarize


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticker", default="RELIANCE")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 12, 14))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 18))
    parser.add_argument("--cash", default="100000")
    parser.add_argument("--shares", type=int, default=5)
    parser.add_argument("--fee-rate", default="0.001")
    parser.add_argument("--slippage-bps", default="0")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    market = load()
    sessions = market.sessions(args.start, args.end)
    if len(sessions) < 3 or args.shares <= 0:
        parser.error("Choose at least three sessions and a positive share count")

    def decide(snapshot):
        return {args.ticker: 0 if snapshot.day == sessions[-2] else args.shares}

    def run(initial_targets=None):
        return simulate(market, [args.ticker], args.start, args.end, decide,
                        cash=args.cash, fee_rate=args.fee_rate,
                        slippage_bps=args.slippage_bps, initial_targets=initial_targets)

    result = run()
    print(f"{args.ticker}   Date        Shares       Cash     Equity    Daily return")
    for row in result.days:
        position = row.positions.get(args.ticker)
        shares = position.shares if position else 0
        print(f"  {row.day} {shares:14} {row.cash:12.2f} {row.equity:10.2f} {row.daily_return:12.2%}")
    last = result.days[-1]
    print(f"Net P&L INR {last.equity - result.initial_cash:.2f} | Fees INR {last.fees:.2f} | "
          f"Return {result.total_return:.2%} | Max drawdown {result.max_drawdown:.2%}")
    stats = summarize(result)
    for key in ("daily_volatility", "daily_sharpe", "daily_sharpe_low95", "daily_sharpe_high95",
                "mean_weight_turnover", "turnover", "closed_trades", "win_rate", "cagr"):
        value = stats[key]
        fmt = "d" if key == "closed_trades" else ".4f" if key.startswith("daily_sharpe") else ".2%"
        print(key, "N/A" if value is None else format(value, fmt))
    print(f"Cash benchmark INR {result.initial_cash:.2f}")
    try:
        early = run({args.ticker: args.shares})
    except ValueError as exc:
        print(f"First-open benchmark unavailable ({exc})")
    else:
        print(f"First-open benchmark (one extra session) INR {early.days[-1].equity:.2f}")
    if args.output:
        export(result, args.output)


if __name__ == "__main__":
    main()
