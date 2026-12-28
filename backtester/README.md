# Daily portfolio simulator

Run from the repository root after [building the local dataset](../data/README.md).

```powershell
.\.venv\Scripts\python.exe -m backtester
.\.venv\Scripts\python.exe -m backtester --slippage-bps 5 --output build/backtest
.\.venv\Scripts\python.exe -m backtester --ticker INFY --start 2026-12-14 --end 2026-12-18 --shares 5 --cash 100000 --fee-rate 0.001
.\.venv\Scripts\python.exe -m pytest -q backtester/tests
```

The example starts in cash, buys at the second session's open and sells at
the final session's open. It needs at least three sessions. The default
RELIANCE example uses INR 100,000 and five shares over 14–18 December 2026.
The tests use synthetic prices and need no market downloads.

## Writing a rule

```python
from datetime import date
from data.market import load
from backtester.engine import simulate

def decide(snapshot):
    # Buy up to a target of five shares. Repeating the target adds no shares.
    return {"RELIANCE": 5}

result = simulate(load(), ["RELIANCE"], date(2026, 12, 14),
                  date(2026, 12, 18), decide, cash=100000)
print(result.days[-1].equity, result.total_return, result.max_drawdown)
```

The callback receives a read-only end-of-day snapshot with raw EQ closes,
positions, cash, equity, cumulative fees and profit or loss. It returns
whole-share targets for the next session. Omit a ticker to hold it and
set its target to zero to sell. The final close has no callback. Remaining
positions are valued at that close without an automatic sale.

## Accounting and limits

- No borrowing or short sales. Sales fund purchases at the same open.
  Market orders fill in full at the raw open plus adverse slippage (default
  zero, in basis points). Buys pay more and sells receive less. Fees apply to
  the fill value on both sides (default 0.1%). No taxes or settlement delay.
  The engine allocates opening cash before checking full-day volume.
  A five-share intraday round trip needs at least ten shares of volume.
  If the volume check fails, both fills are rejected and the reservation
  expires without funding another opening order. The volume total cannot
  establish the liquidity available at either individual price.
- Decimal INR accounting uses average cost. Buy fees enter cost and sale fees
  reduce proceeds. Display rounding is separate from the ledger. Returns and
  peak-to-close drawdown are fractions of equity, starting with initial cash.
- Use frozen universe tickers. Trading starts on or after 19 December 2021.
  In overnight mode, a blocked schedule, missing execution bar, non-EQ
  fill, insufficient volume or insufficient funds stops the simulation.
  Missing equity marks, visible pending share changes and distribution
  resets also stop an overnight position.
- The callback engine measures price returns. Its overnight mode stops at
  unresolved changes. Only the separate retrospective reports below use
  the full action catalogue. They cannot fund trades or affect signals.

### Late share changes

At each close, `Market.share_changes` reports disclosed ex-dates and
withholds the multiplier until confirmation. The engine checks the holding
immediately before each ex-date, even if a later sale appeared to close it.
An exit before the ex-date leaves no entitlement. A sale at the ex-date
open can leave residual shares.

On confirmation, the engine replays recorded fills with the change effective
on its ex-date. The strategy sees the corrected holding at that close and
can trade it at the next open. Earlier decisions, including that morning's
fills, remain fixed. The returned report restates historical balances.
Pending changes that affect a holding prevent a final valuation. Pending
changes during a period with no exposure do not block the report.

## Reading the report

The cash comparison earns zero interest. The first-open comparison buys
the same quantity one session earlier and sells at the same final open.
Its extra exposure can help or hurt. Use `initial_targets` only for orders
fixed before observing any prices in the simulation.

Daily volatility is the sample standard deviation of account returns,
including day one against starting cash. Daily Sharpe divides the mean
by that deviation with a zero risk-free rate. Undefined ratios show N/A.
CAGR requires at least 730 elapsed days. Turnover divides gross traded
value by mean closing equity. A trade counts from first buy to full exit
per ticker. Win rate counts profitable closed trades after fees.
The optional output directory receives equity.csv, trades.csv and rejected.csv.

## Reproduce the multi-year study

Run from the repository root with the verified local pipeline export.
For a fresh setup, first prepare the [BSE valuation inputs](SETTLEMENTS.md#local-inputs).

```powershell
.\.venv\Scripts\python.exe -m backtester.study
.\.venv\Scripts\python.exe -m backtester.verify
.\.venv\Scripts\python.exe -m pytest -q
```

Open `build/study/summary.json` for the numbers and `build/study/equity.svg`
for the comparison chart. Both commands accept `--output build/study-repeat`
to keep a second copy. The verifier replays equal-size intraday orders in
alphabetical order using exported signals, raw EQ prices, dated schedules
and session status. It checks every rejection against opening buying power
after previous reservations, slippage, fees and the round-trip volume limit.
It checks each session against the trading calendar, including idle sessions,
and recomputes daily profit, returns, drawdown and summary statistics.
For the overnight basket it derives units and dividend income from the source
catalogue, checks the event journal, and reconciles prices and claim amounts
against the local inputs. Unit tests check signal calculations separately.

### Decisions and execution

The evaluation covers 20 December 2021 through 18 December 2026. The
first order uses the last three sessions of warm-up. Each evening compare
the latest adjusted EQ close with the mean of the last three, including it.
Use five shares above the mean and zero otherwise. Only data available at
that close enters the comparison. Missing history, a distribution reset
without three fresh closes, unconfirmed adjustments across the window,
a blocked schedule or zero current volume can leave a blank target.

- **Guide Rule B** runs overnight on INFY. A blank leaves holdings unchanged.
  The price ledger stays separate from the income report. The latter adds
  gross dividends on shares held before each ex-date. Compare its gross
  ending value with hold_infy. Most of the INR 1,000,000 stays in cash.
- **Intraday variant** applies the signal to all 60 frozen names. Each
  entry has a preset same-day exit at the official close. A blank or zero
  means no entry. The all-eligible baseline enters on every nonblank signal.
  Both assume executable opening and closing prices. Daily bars cannot
  establish actual liquidity, trade sequence or full fills.
- Each scenario starts with INR 1,000,000. The engine processes sells before
  buys, then smaller orders first with alphabetical ties. Intraday orders
  expire if blocked, unavailable or unaffordable. There is no same-day reuse
  of closing proceeds at the open. Different costs can change which orders
  fit. The default fee is 0.1% per side. Stress runs use zero fees, 0.2%
  per side or standard fees with five basis points of adverse slippage.
- Period reports carry the portfolio across 2021–23, 2024 and 2025–26 in
  order. These are descriptive historical comparisons. The team has already
  examined the data. No untouched test sample or prediction is claimed.
  The November 2021 constituent publication date is still unverified.

### Corporate-action accounting

The hold reports buy five shares per name at the first open and make no
further trades. Splits and bonuses change units while preserving total
cost. Normalized dividend amounts are per share held before the ex-date.
The basket accrues them before any same-day change in units, regardless of
input order. Raw notices with overlapping cash and share changes require
review of the dividend basis. Multiple same-day changes to one holding
also require review. Gross accruals stay outside cash because payment
dates are unverified. The audit ignores voluntary buybacks and
assumes no rights subscription. No frozen rights offer occurs in evaluation.
Taxes and settlement costs are excluded.

The audit uses the checked historical catalogue to reconstruct economic
claims at the boundary. Record-date eligibility assumes continuous ownership.
Merger and restructuring predecessors leave the marked basket. Demerger
parents continue. Each resulting leg keeps its own ISIN and exact fraction
in claims.csv. The audit assumes no delivery, trading or fractional proceeds.
Missing EQ marks and unsettled claims leave the strict equity.csv blank.
For the 60-name basket, use `hold_all/modeled_equity.csv` and the
`overnight_all` section of summary.json for daily economic values.
The [valuation policy](SETTLEMENTS.md) explains price sources, assumptions
and the handling of all ten claims. The six-name share_changes example was
selected retrospectively to exercise accounting and carries selection bias.

## Week 1 Guide 01

Arush Agrawal wrote the exercise with Codex assistance. See the
[practice results](FINDINGS.md#week-1-portfolio-exercise) and the
[PR #3 review](../VALIDATION.md#pr-3--daily-portfolio-backtester--28-december-2026).

```powershell
.\.venv\Scripts\python.exe -m backtester.lab
.\.venv\Scripts\python.exe -m backtester.lab --real RELIANCE --start 2026-12-14 --end 2026-12-18
```

The first command reproduces the five synthetic rows in practice/expected.txt.
The second reads raw NSE EQ opens and closes from the local pipeline and
writes lab_prices.csv, actual.txt and observations.txt under build/lab/.
Keep those files local under the [data licence](../DATA_LICENSE.md).
This separate exercise starts with INR 100,000, buys ten shares at the
first open and sells at the fourth open. Both orders are set in advance.
Five days check accounting only. They cannot establish predictive value.
