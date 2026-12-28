"""Close-to-close account statistics and reproducible local ledgers."""
import csv
from decimal import Decimal
from statistics import mean, stdev

from .portfolio import precision


@precision()
def summarize(result):
    days = result.days
    returns = [row.daily_return for row in days]
    volatility = stdev(returns) if len(days) > 1 else None
    elapsed = (days[-1].day - days[0].day).days
    # A closed trade spans the first purchase through the final sale per ticker.
    positions = {row.day: row.positions for row in days}
    flows = {}
    profits = []
    turnover = Decimal(0)
    for fill in result.trades:
        symbol = fill.ticker
        value = fill.price * fill.shares
        turnover += abs(value)
        flows[symbol] = flows.get(symbol, 0) - value - fill.fee
        if fill.shares < 0 and symbol not in positions[fill.day]:
            profits.append(flows.pop(symbol))
    return {
        "total_return": result.total_return,
        "max_drawdown": result.max_drawdown,
        "fees": days[-1].fees,
        "daily_volatility": volatility,
        "daily_sharpe": mean(returns) / volatility if volatility else None,
        "turnover": turnover / mean(row.equity for row in days),
        "closed_trades": len(profits),
        "win_rate": Decimal(sum(p > 0 for p in profits)) / len(profits) if profits else None,
        "cagr": ((1 + result.total_return) ** (Decimal("365.25") / elapsed) - 1
                 if elapsed >= 730 else None),
    }


def export(result, folder):
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "equity.csv").open("w", newline="", encoding="utf8") as file:
        writer = csv.writer(file)
        writer.writerow(["date", "cash", "equity", "realized", "unrealized",
                         "fees", "daily_return", "drawdown"])
        for row in result.days:
            writer.writerow([row.day, row.cash, row.equity, row.realized, row.unrealized,
                             row.fees, row.daily_return, row.drawdown])
    with (folder / "trades.csv").open("w", newline="", encoding="utf8") as file:
        writer = csv.writer(file)
        writer.writerow(["date", "ticker", "signed_shares", "price", "fee", "session"])
        for fill in result.trades:
            writer.writerow([fill.day, fill.ticker, fill.shares, fill.price, fill.fee, fill.session])
    with (folder / "rejected.csv").open("w", newline="", encoding="utf8") as file:
        writer = csv.writer(file)
        writer.writerow(["date", "ticker", "signed_shares", "reason"])
        for order in result.rejected:
            writer.writerow([order.day, order.ticker, order.shares, order.reason])


def chart_text(series):
    """Draw comparable, daily account values from an audited study."""
    lines = [
        ("no_fee", "No fees", "#00776c"),
        ("intraday", "Standard fees", "#224fa8"),
        ("slippage_5bps", "Fees + 5 bps", "#ac4922"),
        ("intraday_baseline", "All eligible", "#7751a3"),
        ("double_fee", "Double fees", "#6a7281"),
    ]
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 540">',
           '<rect width="100%" height="100%" fill="white"/>',
           '<g font-family="Segoe UI, sans-serif" font-size="14" fill="#203249">',
           '<text x="80" y="38" font-size="24" font-weight="bold">Intraday equity in INR</text>',
           '<text x="80" y="64">Five shares per entry · 60 NSE stocks · cash earns no interest</text>']
    for i in range(6):
        y = 455 - i * 66
        svg.append(f'<path d="M90 {y}H955" stroke="#d6dce5"/>')
        svg.append(f'<text x="80" y="{y+5}" text-anchor="end">{i*200000:,}</text>')
    for index, (name, label, color) in enumerate(lines):
        rows = series[name]
        points = []
        for i, row in enumerate(rows):
            x = 90 + 865 * i / (len(rows)-1)
            y = 455 - 330 * float(row["equity"]) / 1000000
            points.append(f"{x:.2f},{y:.2f}")
            if index == 0 and i and row["date"][:4] != rows[i-1]["date"][:4]:
                svg.append(f'<text x="{x}" y="482">{row["date"][:4]}</text>')
        svg.append(f'<polyline points="{" ".join(points)}" stroke="{color}" '
                   'fill="none" stroke-width="1.7"/>')
        svg.append(f'<text x="{90+index*173}" y="515" fill="{color}" '
                   f'font-weight="bold">{label}</text>')
    svg.append('</g></svg>')
    return "\n".join(svg)


def chart(folder):
    series = {}
    for name in ("no_fee", "intraday", "slippage_5bps", "intraday_baseline", "double_fee"):
        with (folder / name / "equity.csv").open(encoding="utf8") as stream:
            series[name] = list(csv.DictReader(stream))
    (folder / "equity.svg").write_text(chart_text(series), encoding="utf8")
