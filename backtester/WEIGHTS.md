# Daily target weights and walk-forward comparison

This design and research note records the implementation on 29 December 2026.
The comparison asks whether recent relative gains predict the following
open-to-close return after trading costs. All four local accounts lost money.
The experiment provides a reproducible submission format and a cost check.
It gives no evidence of a profitable trading rule.

## Run from the repository root

Use the environment in the [backtester instructions](README.md).
Each command needs a destination that does not already exist.

```powershell
$local = "build/weights-" + [guid]::NewGuid()
.\.venv\Scripts\python.exe -m backtester.weights --local --output $local

$scenario = "build/scenario-" + [guid]::NewGuid()
.\.venv\Scripts\python.exe -m backtester.weights --prices prices.csv --output $scenario
```

- `--local` uses the verified 60-stock publication. Earlier sessions
  supply history. Targets begin on the first evaluation close. Only EQ
  securities with a permitted schedule, positive current volume and ten
  consecutive usable closes can score. Historical prices use adjustments
  available by that decision close. A pending change blocks the lookback.
- `--prices` takes any fixed-universe CSV with the exact header
  `date,ticker,open,high,low,close,volume`, ISO dates, positive comparable
  prices and nonnegative integer volume. Rows can be unordered. Duplicate
  keys and impossible price ranges are errors. The date and ticker sets
  define the supplied calendar and roster. A missing row is unavailable.
  A completely absent session cannot be inferred from this format. The
  caller supplies comparable prices and tradable rows. This file alone
  cannot establish action terms, listing history or exchange restrictions.

## Files and timing

| File | Contents |
| --- | --- |
| `weights.csv` | `date,ticker,weight`, one row per decision date and ticker in ascending order, including zeros |
| `ledger.csv` | Initial and closing equity, fees, completed round trips and skipped positive targets for each model and session |
| `walk_forward.csv` | First decision of each year, last training date, chosen model and three training balances |

Only `weights.csv` contains submission targets. The Finance Basics guide
specifies a daily weight per stock. We use the decision date and the long
layout above because a more specific organizer output schema was unavailable.
A weight for day t first applies at the next session's open. The first
session starts in cash. The final target has no execution inside the file.
All rows are validated before publication. Keep generated files local.

## Decisions and alternatives

The experiment registers three candidate signals and one selection rule.
The short and long candidates compare today's close with the first close
in windows of three and ten sessions. Both use the same eligible names.
We standardize each return across stocks using sample standard deviation.
Uniform scores give zero. The blend averages both standardized scores,
so one horizon cannot dominate simply because it has a larger scale.
For orders, each horizon clears rational denominators and centers returns
as integers. The common positive scale cancels during normalization.
The blend uses bounds on both square roots and an exact comparison for
ambiguous rounding boundaries. Risk scaling uses exact account returns.
This keeps ticker names and display rounding out of whole-share sizing.

Following Maths Primer §10, divide each positive score by their sum,
cap each result at 20% and leave the excess in cash. Redistributing the
excess would increase exposure to lower-ranked stocks. Negative scores
and unavailable names receive zero. No positive scores means all cash.
Each account scales its own targets by the smaller of one and 15% divided
by its trailing 20-session annualized sample volatility through that close.
The 15% target is a design choice. Use 252 sessions per year and scale
one until 20 returns exist or if volatility is zero. Round weights down
to 12 decimal places. Never borrow or short.

All candidates start at INR 1,000,000. The selected account starts with
the blend. At the first close of each subsequent calendar year it selects
the candidate with the highest accumulated closing equity through the
previous year. Ties favor blend, then short, then long. The first open of
the new year still uses the prior close's targets. The selected account
keeps its own cash, costs and risk history. It never inherits a candidate's
past profit. The annual comparison uses expanding historical windows.
These years were previously examined, so this is a retrospective test.

## Execution model and limitations

The local comparison budgets each position from preceding cash times the
target. At the open, divide that budget by the open price including a 0.1%
fee and round down to whole shares. Each entry has a preset same-day close
exit at another 0.1%. Reject a pair if the bar is unavailable, the budget
buys zero shares or daily volume cannot cover both fills. No released budget
funds another order. Full-day volume only checks feasibility after sizing.
No taxes, slippage, interest, partial fills or overnight exposure enter
this comparison. Daily bars cannot prove executable liquidity at either price.
The organizers' reference engine may hold or rebalance differently.
Each account keeps its exact balance across dates, including fractional
fees below the external price scale. Monetary text uses ASCII decimal
notation with an optional exponent. Separators and whitespace are rejected.

## Results on the frozen 60-stock universe

From 20 December 2021 to 18 December 2026, with 1,241 daily observations,
the uninvested benchmark stayed at INR 1,000,000. The following daily
Sharpe estimates use the [same normal approximation](README.md#reading-the-report)
as the five-share study.

| Model | Ending INR | Fees INR | Round trips | Daily Sharpe | Approximate 95% interval |
| --- | ---: | ---: | ---: | ---: | ---: |
| Three closes | 19,886.26 | 459,982.77 | 23,863 | −0.29319 | −0.35001 to −0.23637 |
| Ten closes | 25,820.65 | 467,750.25 | 24,601 | −0.28070 | −0.33742 to −0.22398 |
| Equal blend | 20,118.43 | 451,412.19 | 23,733 | −0.29432 | −0.35115 to −0.23749 |
| Annual selection | 22,756.22 | 446,107.85 | 24,020 | −0.29251 | −0.34932 to −0.23569 |

The selected portfolio lost 97.72%. Fees consumed INR 446,107.85.
On the same executed trades the remaining loss before fees was
INR 531,135.93. A separate zero-fee rerun could change position sizes.
Selection used the blend in 2021, the long window in 2022, the short
window in 2023 and the long window in 2024–26. The chosen horizons,
risk target, dependence in returns and repeated use of the data limit
inference. See [the other experiments](FINDINGS.md) for earlier variants.

A local timing check used all 1,487 sessions for the first 30 frozen names
in alphabetical order. It tested the seven-column interface and completed
in 13.3 seconds including process startup. The local data mode took 57.8
seconds. Both runs reproduced all three output files on repetition.
The original hidden inputs, reference grader, assigned team alphas and
live paper-trading records were unavailable. These results cannot certify
hidden scores or paper execution.
