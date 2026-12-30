# Daily portfolio simulator

For daily target weights, see the [Contract 1 runner and research note](WEIGHTS.md).
The [offline workflow](../.github/workflows/backtester.yml) runs the backtester
tests on pull requests that affect the backtester or its data dependencies.
The historical commands below require the licensed local inputs.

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

## Horizon backtest

The [30 December submission](../VALIDATION.md#official-horizon-results-on-30-december-2026)
passed all 19 backtester cases and all eight strategy checks on Event Horizon.

The [configured command](../horizon.yaml) runs the
[Starter Pack v1 rules](https://github.com/GAURAVSVNIT/Singularity_Starter_Pack/blob/main/docs/backtester_spec_v1.md)
with Python's standard library. It needs only the two supplied files.
Run from the repository root.

```powershell
python -m strategy.main --data prices.csv --out build/targets.csv
python -m backtester.main --prices prices.csv --weights build/targets.csv --cash 1000000 --cost 0.001 --out build/equity.csv
```

- Supply `date,ticker,open,high,low,close,volume` and `date,ticker,weight`
  in ISO date format. The files can be unordered, with a UTF-8 BOM or
  Windows line endings. A header-only weights file leaves cash unchanged.
- Each decision replaces the whole portfolio at the next supplied open.
  An omitted tradable holding goes to zero. Without a new decision the
  account holds its shares. If several dates map to one open, only the
  latest decision executes. This includes decisions before the first
  session. Decisions on or after the last session expire.
- Size fractional shares using opening cash plus the opening value of
  quoted holdings. Trade the difference from current shares. Charge
  `--cost` times the absolute traded value on each side. Full investment
  can leave a fee debit. The engine does not shrink orders to cover it.
- An unquoted holding keeps its shares and its last close. Its value cannot
  fund orders. A skipped target lapses. If frozen holdings leave only a fee
  debit, the account has zero buying power. The replay never opens a short.
- The strategy caps individual weights at 20%. The backtester accepts
  supplied portfolios with any nonnegative weights totaling at most one
  per date, with the v1 tolerance of 1e-9. It applies no volume cutoff.
- `--out` is a file even without an extension. It contains exactly
  `date,equity` with one closing mark per price date. An invalid replay
  leaves an existing result intact.

The linked spec labels the treatment of overlapping decision dates and
missing quotes as draft clarifications. We follow those rules here.
See [the rule checks](tests/test_horizon.py) and
[the command test](tests/test_submission.py).

### Local intraday comparison

Use `python -m backtester.intraday` with the same flags and a new
`--out build/intraday` directory for the original research reports.
This model requires a complete target grid, budgets for buy fees,
buys whole shares and exits at the same session's close. Volume must
cover both fills. It produces the detailed equity ledger, trades,
rejections and summary. A path ending in `.csv` selects the detailed
ledger alone. See [the study assumptions](WEIGHTS.md).

## Checking the core fixes

Run the split, order, reporting and weight tests without market downloads.

```powershell
.\.venv\Scripts\python.exe -m pytest -q backtester/tests/test_review.py backtester/tests/test_extended_review.py backtester/tests/test_weights.py
```

The [latest NSE replay](../VALIDATION.md#historical-execution-and-accounting)
also checks [held splits and bonuses](../VALIDATION.md#overnight-holdings).
Reproducing the modeled
overnight basket also requires the [BSE inputs](SETTLEMENTS.md#local-inputs).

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

The callback receives a separate read-only end-of-day snapshot with raw EQ closes,
positions, cash, equity, cumulative fees and profit or loss. It returns
whole-share targets from 0 through 10^18 for the next session. The engine
checks the limit before funding and requires a boolean for `intraday`.
Return a mapping or an iterable of distinct ticker and quantity pairs.
The engine consumes the entire order stream before updating the ledger.
Omit a ticker to hold it and set its target to zero to sell.
The final close has no callback. Remaining
positions are valued at that close without an automatic sale.

In the three-close study, `None` marks an unavailable signal and zero is a
valid flat target. The baseline skips unavailable signals and buys five
shares for each eligible ticker. Both modes validate the original quantity
before converting it into an order.

Raw and adjusted prices must be positive. The open and close must respect
each supplied high or low. Adjusted feeds may supply just the close, and
earlier volume can be fractional after a share adjustment. The current
session must use a factor of one and whole-share volume when supplied.
For each strategy window, the simulator compares the adjusted prices and
volume with the raw history at the decision close. Prices divide by the
share factor and volume multiplies by it. When the provider exposes its
share-change history, the factors must match those disclosed by that close.
The daily weight runner also compares the raw quotes with its execution data.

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
  Missing equity marks and unresolved corporate actions affecting an
  overnight position also stop the simulation.
- The callback engine measures price returns. Only the separate retrospective
  reports below use the full action catalogue. They cannot fund trades or
  affect signals.

### Holding through a split or bonus

When the provider identifies a pending split or bonus at the ex-date
close, `simulate()` preserves fills already made and suspends new decisions
across the account. It checks raw marks each day without guessing a ratio.
No orders are repeated while decisions are paused. On confirmation the
engine restates share counts and balances from the ex-date and resumes
at that close if another session remains. `result.paused_closes` lists
the skipped decisions. No callback receives the temporary account values.

The same pause applies to a late notice on a continuously held position
from its disclosure close. Earlier decisions stay fixed. Buying at the
ex-date open does not confer an entitlement. Selling then still leaves a
claim on the preceding holding. The historical audit exercises all seven
[previously blocked cases](../VALIDATION.md#holding-through-a-split-or-bonus-at-cdf12cb).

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
After a replay the engine rechecks restored holdings against other pending
changes before calling the strategy, including when it has already re-entered.

If a sale appears to close a position before a split is confirmed, the
balance may be provisional. By default the callback receives the affected
`(ticker, ex_date)` pairs in `snapshot.pending_adjustments`. Set
`pause_on_pending=True` to skip the entire decision on those closes.
An ambiguous re-entry or retrospectively restored exposure to another
unconfirmed action, a disputed entitlement or an unresolved final
valuation still stops the run. The strategy receives copies of the snapshot
and its positions. The journal stays private for later replay.

An older adjusted-history provider must supply every disclosed boundary on
an ambiguous lookback via `PendingAdjustment.changes` with `complete=True`.
If the provider cannot supply that evidence or the histories disagree, the
engine stops before the next decision. A provider that omits a session or
action consistently from every source needs an independent calendar or
catalogue to detect the omission.

A disclosed demerger resets the signal window when it becomes known and
effective. The coverage field `distribution_ex_dates` identifies the actual
entitlement dates at that close. For older local exports the loader recovers
these dates from the matching portfolio catalogue. A holding at the close
before the ex-date stops the price-only simulation on disclosure, even if
sold at the ex-open. Buying at the ex-open creates no such claim. Later
replays also check earlier disclosures for newly restored exposure.
Missing, empty, future or invalid reset dates stop valuation when the
account has an ownership history. The disclosure date cannot stand in for
an unknown ex-date.

## Reading the report

The cash comparison earns zero interest. The first-open comparison buys
the same quantity one session earlier and sells at the same final open.
Its extra exposure can help or hurt. Use `initial_targets` only for orders
fixed before observing any prices in the simulation.

Daily volatility is the sample standard deviation of account returns,
including day one against starting cash. Daily Sharpe divides the mean
by that deviation with a zero risk-free rate. Undefined ratios show N/A.
The daily 95% interval uses the Maths Primer §7 normal approximation
`SR ± 1.96 × sqrt((1 + SR²/2) / n)` for n daily observations. The bounds
`daily_sharpe_low95` and `daily_sharpe_high95` are unannualized and undefined
with fewer than two observations or zero volatility. Serial dependence,
changing conditions and strategy selection limit the independent-return
assumption. CAGR requires at least 730 elapsed days.

Each equity row reports `weight_turnover`, half the sum of absolute changes
in individual closing stock weights since the previous close. Start with
zero stock weights, divide each holding's market value by total equity,
and exclude cash from the sum. This captures price drift as well as trades.
`mean_weight_turnover` averages all sessions, including the first. A flat
intraday book has zero closing weight change even when trading heavily.
`turnover` separately divides gross traded value by mean closing equity.
A trade counts from first buy to full exit
per ticker. Win rate counts profitable closed trades after fees.
The optional output directory receives equity.csv, trades.csv and rejected.csv.

## Reproduce the multi-year study

Run from the repository root with the verified local pipeline export.
For a fresh setup, first prepare the [BSE valuation inputs](SETTLEMENTS.md#local-inputs).

```powershell
$out = "build/study-" + [guid]::NewGuid()
.\.venv\Scripts\python.exe -m backtester.study --output $out
.\.venv\Scripts\python.exe -m backtester.verify --output $out
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m backtester.tests.historical_audit $out
```

Use a fresh output directory. Generation refuses a nonempty directory.
The last command requires the full local publication. It changes temporary
copies to test coordinated errors and leaves the original study alone.

### Acceptance for PR #3

Use the same revision for the checks below and independent review. Keep
the raw files, generated reports and local audit archives out of Git.

| Check | Evidence required before review |
| --- | --- |
| Guide 01 §§7–8 | Practice output matches, A–E behave as documented, and the five real sessions reconcile with the stated rule and fees. |
| Engine and reports | The complete tests, historical checks and verifier pass. The same inputs reproduce the same files. Trades conserve cash and holdings, fees reconcile, and unexplained position or entitlement changes stop valuation. |
| Decisions | Only information available by the decision close enters targets. Appending later dates for a fixed roster preserves earlier decisions. |
| [Daily targets](WEIGHTS.md) | Each date and ticker has one target between zero and 20%. Daily totals stay at or below 100%. A 30-stock scenario runs under five minutes on the local test machine. |
| Review package | The proposed change includes every required source and test file. The offline tests run from a clean copy without licensed inputs. |

Reopen implementation work for a reproducible failure within the supported
inputs or a missed organizer requirement. Evaluate new strategy ideas and
execution models separately. A losing strategy can pass the accounting
checks. Record its actual performance and assumptions.

Before merging, a teammate who did not write the change must check the
final commit, record the outcome in the root validation log and approve
that revision. The local benchmark cannot certify the hidden grader.

### Study format v2

[The inventory](schema.py) requires nine directories and 51 files. The root
contains signals.csv, summary.json with integer schema version 2, and
equity.svg. The study draws the SVG. Verification reads the files and compares
the chart with the validated balances. A failed check writes no replacement.
Regenerate older studies before verification. The v2 columns remain the
same, but higher precision changes some reported ratios and modeled totals.
Standalone unversioned basket checks retain the older 28-digit ratio format.

Each of five intraday scenarios and overnight_infy includes trades, rejections,
equity and periods. INFY also includes income. Each of three baskets includes
entries, marks, events, claims, gaps and strict equity. The full basket adds
modeled equity, daily and final claim marks, successor income and gap marks.
Even a zero-row ledger needs its header. Extra paths and fields fail validation.
JSON counts are integers. Monetary results and ratios use decimal strings,
with explicit null for undefined results.

The [verifier](verify.py) compares every raw EQ export row with the cleaned
publication. It reconstructs prior-close targets from the exchange calendar,
raw prices, schedule, disclosures, confirmation windows and distributions.
It compares rational prices on the published 18-place basis and uses the
result for both the rule and the all-eligible baseline. It reconstructs the
opening budget, volume limits, fills, income and daily ledgers before checking
metrics and continuous period balances. The INFY rule has only two position
sizes, zero and five. Entry cost includes fees and is released on full exit.
The basket checks derive holdings and claims from prior units and source terms.
Before checking holdings, the ledger and verifier match each scheme's ticker,
category, source ID and date to its terms. Each scheme must match the full
[reviewed catalogue entry](../data/portfolio_terms.py), including entitlement
ratios, recipients and settlement terms. The date follows the data pipeline's
order of precedence, using the ex-date first, then suspension, then record date.
The [developer report](DEVELOPER_REVIEW.md) describes shared inputs and limitations.

### Precision and dates

Ledger operations use a local 128-digit Decimal context. A rounded cash,
fee or equity operation that loses value raises an error. Average-cost
allocation can recur. It uses 128 digits and releases the remaining basis on
full exit. Inputs allow at most 40 decimal places and an adjusted exponent
through 40. Trades and positions are limited to 10^18 shares. Intermediate
values must also fit. Closed-trade cash flows retain 128 digits. Return
calculations divide the balance difference by the starting value. CAGR uses
160 digits before rounding. Daily returns retain 272 digits internally
before statistics are computed. The strategy CSV rounds daily returns to
28 digits. Weight differences use exact fractions. Overnight gross totals
and modeled ratios use 128 digits. Adjusted prices round independently to
18 places. Display rounding never changes buying power.

The exchange calendar determines valid sessions, including special weekends.
An in-range trading ex-date or normalized portfolio boundary on a closed
day is a data error. Legal effective dates, record dates and announcements
are separate evidence. A date-only announcement is usable after its date.
A split also needs confirmation. An unresolved exposed dispute stops replay
before the ex-date fills. An exit at an earlier session removes the entitlement.
A later correction can restore exposure, so disputes remain under review
when recorded fills are replayed.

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
- Each scenario starts with INR 1,000,000. Signed share changes sort in
  ascending order. Larger sales go first, followed by smaller sales, then
  smaller buys and larger buys. Equal sizes sort alphabetically. Intraday orders
  expire if blocked, unavailable or unaffordable. There is no same-day reuse
  of closing proceeds at the open. Different costs can change which orders
  fit. The default fee is 0.1% per side. Stress runs use zero fees, 0.2%
  per side or standard fees with five basis points of adverse slippage.
  Stress prices can fall outside the daily range. They model costs without
  using the day's eventual high or low to constrain opening decisions.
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
$lab = "build/lab-" + [guid]::NewGuid()
.\.venv\Scripts\python.exe -m backtester.lab --real RELIANCE --start 2026-12-14 --end 2026-12-18 --output $lab
```

The first command reproduces the five synthetic rows in practice/expected.txt.
The second reads raw NSE EQ opens and closes from the local pipeline and
writes lab_prices.csv, actual.txt and observations.txt together in a fresh
directory (default build/lab/). Existing nonempty directories are refused.
Real sessions must be in the evaluation period. The largest account move
uses unrounded balances starting with initial cash, with the earliest date
winning an exact tie. Only the displayed amount rounds to paise.
Keep those files local under the [data licence](../DATA_LICENSE.md).
This separate exercise starts with INR 100,000, buys ten shares at the
first open and sells at the fourth open. Both orders are set in advance.
Five days check accounting only. They cannot establish predictive value.
