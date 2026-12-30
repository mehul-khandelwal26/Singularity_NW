# Validation Log

This file records independent validation of the project's
components.

Each entry should include the component tested, commit hash,
validator's name, date, checks performed, results and any
unresolved issues.

## PR #1 · Historical NSE equity pipeline · 27 December 2026

**Passed.** All 556 tests passed after the CSV checksum fix. Two runs on the
updated branch and a separate clean rebuild produced identical stock lists,
prices and gap reports. [PR #1](https://github.com/mehul-khandelwal26/Singularity_NW/pull/1)
was approved and merged into `main` in `deef843`.

- Developer — Mehul Khandelwal
- Reviewer — Arush Agrawal (`arushag212-sketch`), with Codex assistance
- Initial review — `add146de53b88d16af87a2c1205cd974711a76ea`
- Final retest — `aacfc1098831679cd0e8d6cfe184db9411538dd4`
- Environment — Windows 11 build 26300, Python 3.13.5, fresh `.venv`,
  requests 2.34.2, filelock 3.32.7, pyarrow 27.0.0, tzdata 2026.6,
  pytest 9.2.0 and pdfplumber 0.11.11.

### Results

| Check | Expected | Observed |
| --- | ---: | ---: |
| Offline tests | 556 | 556 passed |
| Unique stocks | 60 | 60 with distinct cutoff ISINs |
| Stocks per index | 20 | 20 each |
| Trading sessions | 1,487 | 1,476 regular and 11 special |
| Raw EQ prices | 85,512 | 85,512 |
| Explained gaps | 3,445 | 3,445 |
| Unexplained gaps | 0 | 0 |
| Repeat runs on the fixed branch | 2 successful runs | 2 identical exports |
| Clean rebuild | Match both runs | Matched all three output files byte for byte |

### Reproduction and source checks

1. Installed with `python -m pip install -r data/requirements.txt`.
   `python -m pip check` found no broken requirements.
   `python -m pytest -q data/tests` passed all 555 original tests and the
   new checksum regression test in 38.60 seconds.
2. Obtained the missing local inputs following [the data guide](data/README.md).
   Verified all 15 TejHQ files at revision
   `376e581bdbc05aa7705e3724d6f83d112f3adce3` and all three November 2021
   constituent PDF hashes. The seven price files covered 1,453 sessions
   through 30 October 2026 with no missing or unexpected dates.
3. Checked the CRCs of 37 distinct NSE ZIPs. Three extra downloads were
   byte-identical duplicates. Imported 34/34 final sessions using
   `python -m data.download --import-dir data/raw/inbox --calendar data/nse_calendar.csv --start 2026-11-02 --end 2026-12-18`.
   The 4 and 30 November 2021 and 8 July 2024 comparison archives matched
   TejHQ on all 5,252 EQ rows and 31,512 numeric values with no identity conflicts.
4. Ran `python -m data.pipeline` twice at `aacfc10` and once in a clean copy
   with only the source files and raw inputs. All runs completed without
   local code changes. Verified that the market interface loaded all 60 stocks
   and returned the previous session's close for an opening query.

### Resolved corporate action CSV mismatch

Both initial rebuilds stopped because the NSE Equity CSV for 15 December 2023
through 19 December 2026 differed from the original 6,736-row export.
Mehul [compared both exports](data/FINDINGS.md#revised-nse-corporate-action-export)
and found one additional COASTCORP notice and four BOSCHLTD face-value
corrections. Neither symbol was among the 60 stocks or their six aliases.
The fix pins the reviewed 6,737-row export and retains the checksum check.

| CSV | SHA-256 |
| --- | --- |
| Original export | `0a6df44a133c92c09b3dd51623ffd130b7d7b232b5b2bd49ae92c5449fc95194` |
| Revised export verified at `aacfc10` | `e0dfc7f9002beae7c93404db6baf357832ffae07d7d6e9a2b27a724e43c38c57` |

All 248 overlapping events matched on ticker, ex-date, purpose, multiplicity
and record date. The nine later events covered the expected eight dividends
and ZEEL buyback. The audit produced 599 components. BHARTIARTL rights
exercise and call cash flows remain flagged for portfolio review.

### Verified output checksums

| Output | SHA-256 |
| --- | --- |
| Universe | `7ca1e1da006647c74b276a9eed76b18a8677c64de71a56b322c0274462ed8a3b` |
| Prices | `bfd63000036cae99217534e875307f395b02376eac5e0def8a868b602d76e497` |
| Missing observations | `7e05d6d74157592a8d520682e87f566b4404ca115a8e10b51d219b72d073d991` |

### Independent checks

- Recomputed the 60-session turnover medians and liquidity ranks. A separate
  minimum-cost flow calculation reproduced every selection. NIFTY 100, Midcap
  150 and Smallcap 250 had 98, 147 and 235 eligible stocks and selected rank
  sums of 80, 57 and 65 respectively. Each group supplied four stocks, with
  at most two per industry per index. AFFLE had 54 EQ and six BE sessions.
- Reconciled all 89,220 stock sessions using dated identities and restrictions
  separately from the CSV-dependent rebuild. Found 85,512 EQ rows, 263 BE
  rows and 3,445 gaps. Each gap had exactly one explanation. Merger exits
  accounted for 2,278, permission withdrawal for 904, pre-listing for 251
  and weekly restrictions for 12. All 34 final sessions had 56 EQ rows each.
  Rechecked every exported OHLC and volume value against source observations.
- Confirmed that a 2-for-1 split and a 1-for-1 bonus each adjusted 1,000 to
  500. Checked delayed disclosure, previous-close queries at the open and
  readiness resets on absent or BE rows. The November 2021 reports' public
  availability by 19 December 2021 remains unverified, leaving a possible
  look-ahead risk.

## PR #3 · Daily portfolio backtester · 28 December 2026

**The Horizon output issue is resolved.** The official evaluator passed
all 19 backtester cases and all eight strategy checks for [PR #3](https://github.com/mehul-khandelwal26/Singularity_NW/pull/3).

- Developer - Arush Agrawal
- Initial review and Horizon v1 correction - Mehul Khandelwal (`mehul-khandelwal26`)
- Initial review - [`a0f11ad6bd182e5948f26d091db51c49809aa08a`](https://github.com/mehul-khandelwal26/Singularity_NW/commit/a0f11ad6bd182e5948f26d091db51c49809aa08a)
- Retest - [`a73ddb6`](https://github.com/mehul-khandelwal26/Singularity_NW/commit/a73ddb6fbfc1f1ca41a0383f5567e036fb30fd46) on 28 December 2026
- Environment - Windows 11 build 26300, Python 3.14.3, pytest 9.2.0 and
  pyarrow 27.0.0 in the project `.venv`.
- Inputs - Synthetic test cases and the local NSE export for 60 stocks.
  The evaluation ran from 20 December 2021 through 18 December 2026.

### Official Horizon results on 30 December 2026

NexusWeave submitted `nexusweave-pr3-v1.zip` at 20:49:24 as shown on
the Event Horizon results page. The score rose from **3/6 to 4/6**
when the backtester passed. The exchange and bot are outside this PR.

| Component | Checks passed |
| --- | ---: |
| Project files | 2/2 |
| Docker image | 1/1 |
| Backtester | 19/19 |
| Strategy | 8/8 |
| **Total across these four components** | **30/30** |

All 127 files in the local submission archive matched the clean checkout
of [`ccd4eae`](https://github.com/mehul-khandelwal26/Singularity_NW/commit/ccd4eaeb554dcdd69aebc66719d07a37ab67aa5a)
byte for byte. The archive excluded the four tracked CSV files.
Its SHA-256 was `fca0c9d07d87088c32ebdc236d762cda20815dae6fa900c95c82388c533e3e47`.

The corrected command writes `date,equity` at the supplied path and
carries fractional holdings between rebalances. The [three-session retest](backtester/FINDINGS.md#rechecking-the-three-session-example)
ended at INR 10,997.1996 as calculated by hand. The original intraday
comparison still ends at INR 10,182.11.

Both GitHub Actions runs passed on `ccd4eae` —
[Backtester #7](https://github.com/mehul-khandelwal26/Singularity_NW/actions/runs/52778711547)
and [Submission smoke test #5](https://github.com/mehul-khandelwal26/Singularity_NW/actions/runs/52778711566).
The [local study retest](backtester/FINDINGS.md#horizon-v1-correction-on-30-december-2026)
also reconciled the 1,241 modeled overnight valuations after the missing
BSE inputs were restored. All 51 files matched across two runs.

### Review of [`b6d0ae6`](https://github.com/mehul-khandelwal26/Singularity_NW/commit/b6d0ae66333648f29f531631a39432843ff5b980) on 30 December 2026

#### Horizon writes the wrong equity file

The Submission Guide, section 3.1, page 5, specifies `date,equity` at
the path supplied to `--out`. With `--out result.csv`,
[the command at that revision](https://github.com/mehul-khandelwal26/Singularity_NW/blob/b6d0ae66333648f29f531631a39432843ff5b980/backtester/main.py) copied the full study ledger. Its first
two columns were `date,cash`, and equity was third. With `--out result`
it created a directory containing four files. A reader expecting two
fields or a file at the supplied path cannot rely on either output.

The [original submission test](https://github.com/mehul-khandelwal26/Singularity_NW/blob/b6d0ae66333648f29f531631a39432843ff5b980/backtester/tests/test_submission.py) compared the
two exports byte for byte. They agreed because both used the same writer.
It never checked the required header. The earlier 3/6 score predates this
command and gives no evidence about how the grader handles these outputs.

**Required change.** Write one CSV with exactly `date,equity` at the
supplied path, including paths without a suffix. Keep detailed reports
behind a separate local option. Check the exact header and both fields
on every row against a hand calculation.

#### Three-session replay

Use ticker A on 5–7 January 2026. Set high and low to the larger and
smaller of open and close. Start with INR 10,000 and charge 0.001 per side.

| Date | Open | Close | Volume | Closing target | Expected equity | Observed equity |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2026-01-05 | 100 | 100 | 500 | 0.20 | 10,000.00 | 10,000.00 |
| 2026-01-06 | 100 | 110 | 38 | 0.20 | 10,186.01 | 10,186.01 |
| 2026-01-07 | 150 | 150 | 500 | 0 | 10,182.11 | 10,182.11 |

The first INR 2,000 budget bought 19 shares after fees. The sale at
110 earned INR 190 gross and cost INR 3.99 across both fills. The next
13-share round trip lost INR 3.90 in fees despite a flat price.

**Execution assumption to confirm.** The engine sold all 19 shares at
110 despite the unchanged 20% target. It therefore missed the overnight
move to 150 and paid for a new round trip. That is consistent with the
local intraday model. Check position carry, weight coverage, whole-share
rounding and cost units against `docs/backtester_spec_v1.md` before
predicting the grader's equity curve. That specification was unavailable
for this review. The guide alone does not settle those questions.

#### Historical execution and accounting

The signal verifier checked 74,460 decisions against three preceding
sessions and dated notices. There were 35,457 buy signals, 35,539 flat
targets and 3,464 unavailable signals. Every decision date was the
session immediately before execution.

A separate calculation used the raw EQ export, signals and recorded
rejections. For each fill it applied adverse slippage to the raw open
or close, then charged the scenario fee on the absolute trade value.
Across 362,156 fills, cash stayed nonnegative and all intraday positions
closed. Daily cash, equity, cumulative fees, returns and drawdowns matched.

| Run | Fills | Fees (INR) | Ending equity (INR) |
| --- | ---: | ---: | ---: |
| Standard | 70,216 | 536,704.99 | 236,345.01 |
| Eligible-stock baseline | 99,134 | 635,263.63 | 73,015.42 |
| No fees | 70,906 | 0.00 | 776,277.80 |
| Double fees | 57,266 | 785,759.91 | 26,298.04 |
| Five basis points of slippage | 64,634 | 471,820.97 | 79,029.25 |

The standard run also matched a separate reconstruction of all 349
rejections using opening cash, the trading schedule and series status.
There were 345 cash shortfalls, two missing quotes, one non-EQ quote
and one restriction. Sale proceeds at the close never funded opening buys.
Even without fees the strategy lost INR 223,722.20. Changing fees also
changed which orders the account could afford.

#### Overnight holdings

- **Splits and bonuses.** The [seven windows](#holding-through-a-split-or-bonus-at-cdf12cb)
  passed across 56 session observations. Each account bought five shares
  once, skipped the ex-date callback and resumed at the next close.
  The adjusted quantities, unchanged acquisition cost and daily marks
  matched the published terms and raw closes.
- **INFY.** Rebuilding positions from the signals and applying dividends
  to the previous close's shares matched all 1,241 daily balances.
  Price equity ended at INR 993,545.63. The separate INR 407.50 accrual
  brought gross equity to INR 993,953.13 without increasing buying power.
- **60-stock basket.** The strict report left 1,072 daily values blank.
  The study stopped in `bse.prices()` before writing the final summary.
  The three pinned BSE files and `500285.csv` were absent. The modeled
  SpiceJet marks, full verifier and two-run file comparison remain
  unverified on this machine. See the [input instructions](backtester/SETTLEMENTS.md#local-inputs).

#### Reproduction

Run from the repository root in the project environment. The suite
passed all 1,002 tests. The historical command requires a fresh output
folder. The last two commands use the three-session inputs above.

```powershell
python -m pytest -q --tb=short
python -c "from backtester.tests.historical_audit import holding_through_changes as check; from backtester.study import load; check(load())"
python -m backtester.study --output build/pr3-b6d0ae6
python -S -m backtester.main --prices prices.csv --weights weights.csv --cash 10000 --cost 0.001 --out result.csv
python -S -m backtester.main --prices prices.csv --weights weights.csv --cash 10000 --cost 0.001 --out result
```

### Core retest on 30 December 2026

Tested [`cdf12cb`](https://github.com/mehul-khandelwal26/Singularity_NW/commit/cdf12cb98ee422ee6e940b489e0599eea0c920c0).
All 798 tests passed with `python -B -m pytest -p no:cacheprovider -q`.
A separate run of [the original cases](backtester/tests/test_review.py),
[extended cases](backtester/tests/test_extended_review.py) and
[weight tests](backtester/tests/test_weights.py) passed all 54 tests.

| Finding | Result on this revision |
| --- | --- |
| 1. Late split | On confirmation the strategy saw five shares and INR 999.25 in equity. A target of five caused no purchase and ended at INR 949.25. A target of zero sold all five at the next open and ended at INR 999.00. Earlier orders stayed unchanged. |
| 2. Cash rejections | The verifier rejected the false cash shortage and accepted a genuine shortfall after earlier purchases and slippage. |
| 3. Trading volume | A five-share round trip failed at volumes of 0, 1, 5 and 9 and filled at 10. |
| 4. Closed positions | Both historical runs finished with no shares. JUBLFOOD retained INR 99,797.425 through 19 April 2022 and RELIANCE retained INR 99,951.02225 through 28 October 2024. |
| 5. Same-day events | Both input orders credited INR 15 on five pre-split shares and ended with ten shares and INR 1,015. |
| 6. Overnight holdings | The verifier rejected a dividend that changed five shares to 500 even when the reported balances matched the inflated holding. |
| 7. Daily reports | The verifier rejected altered dates, realized and unrealized P&L, daily returns, drawdown and cash on a day without trades. |

**Local NSE replay.** Across 60 stocks and 1,241 sessions, the five intraday
runs reproduced 362,156 fills and the ending balances in the original
comparison below. The standard run ended at INR 236,345.01 with 349
rejections. INFY Rule B ended at INR 993,953.13 including INR 407.50 in
dividends. The [daily weight runner](backtester/WEIGHTS.md) produced
74,460 targets. All four ending balances matched the research note to
the paisa, including INR 22,756.22 for annual selection.

**Scope.** The strict 60-stock basket reproduced 398 events, ten claim
legs and 1,072 days without a complete valuation. The BSE files were
unavailable locally. The modeled daily balances and the two-run comparison
of 51 files remain developer results.

### Holding through a split or bonus at `cdf12cb`

For each of the seven splits and bonuses in the evaluation period, the
account started with INR 100,000 and bought five shares two sessions before
the ex-date. The strategy placed no further orders. The run ended five
sessions after the ex-date, by which time the factor was confirmed in
the data.

All seven calls to `simulate()` stopped on the ex-date with
`PendingAdjustment`. This affected JUBLFOOD, MAZDOCK, NAUKRI and COFORGE
splits and BPCL, RELIANCE and METROPOLIS bonuses. The separate retrospective
`hold()` calculation completed in all seven cases. Unlike finding 4, the
account still held shares at the boundary. This is a documented stop.
A strategy that needs to continue trading through these dates cannot
complete the run with the current callback engine.

### Additional accounting and timing checks

- Recomputed 3,500 daily balances across 500 synthetic two-stock runs
  with changing targets, 0.1% fees and 5 bps slippage. Cash and equity
  matched throughout (seed 491).
- Changed prices and volume in the final 30 of 120 synthetic sessions
  for 15 stocks. All 1,350 earlier targets and 360 earlier ledger rows
  stayed unchanged. Later targets changed as expected (seed 164).

### Extended review at [`4eb8de2`](https://github.com/mehul-khandelwal26/Singularity_NW/commit/4eb8de26f8fcd11fa65eec3a4695e90c5ad875b4) on 28 December 2026

All 627 tests passed with `python -B -m pytest -q -p no:cacheprovider`.
Five additional checks reproduced findings 1 and 4 to 7 on that revision. Finding 4 used
the local NSE export. The other four used synthetic inputs or deliberately
altered reports. The verifier tests show which errors can go undetected.
They do not establish that the published study figures were wrong.

### Retest at `a73ddb6`

All 627 tests passed, including 71 backtester tests and all 13 new
[regression cases](backtester/tests/test_review.py). The five intraday
runs reproduced all 362,156 fills and the ending balances below.
INFY Rule B again ended at INR 993,953.13 including dividends.

### Initial tests at `a0f11ad`

Ran `python -B -m pytest -p no:cacheprovider -q backtester/tests` and
then `python -B -m pytest -p no:cacheprovider -q` from the repository root.
Replayed the strategies in memory using the [study code](backtester/study.py)
and compared the results with the developer's figures.

| Check | Expected | Observed |
| --- | --- | --- |
| Backtester tests | 58 | 58 passed, including Guide 01 cases A–E |
| Full suite | 614 | 556 pipeline and 58 backtester tests passed |
| Trading sessions | 1,241 | 1,241 |
| Decisions across 60 stocks | 74,460 | 74,460, including 3,464 unavailable signals |
| Fills across five intraday runs | 362,156 | 362,156 |
| Standard run | 35,108 completed trades | 70,216 fills, one buy and one sale per trade |
| Rejected orders in the standard run | 349 | 345 for cash, two missing bars, one non-EQ and one restricted |
| Standard fees and maximum drawdown | INR 536,704.99 and 76.50% | INR 536,704.99 and 76.50% |

For the RELIANCE exercise, the exported opens were INR 1,285.50 on
14 December 2026 and INR 1,241.10 on 17 December. Ten shares lost
INR 444.00 before fees. Subtracting the loss and INR 25.266 in fees
from INR 100,000 gave INR 99,530.73, matching the reported final equity.

### Initial strategy results

Each run started with INR 1,000,000. The two INFY figures include gross
dividends. The intraday positions closed each day.

| Strategy | Developer's ending equity (INR) | Review run (INR) |
| --- | ---: | ---: |
| Three-close rule without fees | 776,277.80 | 776,277.80 |
| Standard fee of 0.1% per side | 236,345.01 | 236,345.01 |
| Double fee of 0.2% per side | 26,298.04 | 26,298.04 |
| Standard fee plus 5 bps slippage per side | 79,029.25 | 79,029.25 |
| Buy every eligible stock at standard fees | 73,015.42 | 73,015.42 |
| INFY Rule B | 993,953.13 | 993,953.13 |
| INFY buy and hold | 997,541.99 | 997,541.99 |

### Earlier findings and reproduction steps

Findings 1 to 3 cover the original review. Findings 4 to 7 came from the extended review.

#### 1. A late split notice left five shares unaccounted for

The test started with INR 1,000 and no fees. The strategy placed an order
to exit the entire position at the next open.

| Date | Event | Account balance |
| --- | --- | --- |
| 1 January 2024 | Bought five shares at INR 100 | INR 500 cash and five shares |
| 2 January | A 2-for-1 split took effect. The engine sold five shares at INR 50 | INR 750 cash and no shares |
| 3 January | Split notice dated that day | INR 750 |
| 5 January | The market interface confirmed the split | INR 750 |

**Expected.** The split doubled the holding to ten shares and halved the
price. Selling all ten at INR 50 would leave INR 1,000. If the sale could
not be reconciled, the report should flag the balance as unresolved.

**Observed.** The [engine](backtester/engine.py) checked the split while
the notice was still unavailable. Once the sale closed the position, it
never revisited the missing five shares. The account showed a 25% loss
even after confirmation. The review did not establish whether any
historical trade crossed a late split in this way.

**At `a73ddb6` (partial fix).** With fees disabled, the corrected report
showed INR 750 in cash and five shares worth INR 250. The original test
ended on 5 January, the day the split was confirmed. It never checked
what the strategy would do at the next open.

Extending the test through 9 January exposed the remaining error. With
the standard 0.1% fee, the market confirmed the split on 5 January, but
the strategy still saw zero shares. It set a target of five shares.
On 8 January the engine bought five more at INR 50 even though the account
already held five. The price fell to INR 40 on 9 January.

| After confirmation | Expected | Observed |
| --- | ---: | ---: |
| Shares visible to the strategy on 5 January | 5 | 0 |
| Shares bought on 8 January | 0 | 5 |
| Final holdings | 5 | 10 |
| Total fees (INR) | 0.75 | 1.00 |
| Final equity (INR) | 949.25 | 899.00 |

The extra purchase cost INR 50.25 in losses and fees. The [engine](backtester/engine.py)
reconciled holdings only after the last decision. The strategy needed the
corrected position at confirmation to place the next order.

**At `4eb8de2`.** Both targets reproduced the problem.
A target of five left ten shares. A target of zero triggered no sale
and left five shares in the reconciled account. The callback saw no
shares on 5 January even though the market had confirmed the split.

#### 2. The verifier accepted an incorrect insufficient-cash rejection

The test supplied the [verifier](backtester/verify.py) with a rejected
order for five shares at INR 100. Cash available was INR 1,000,000.
The order cost INR 500.50 including the 0.1% fee.

**Expected.** The verifier should flag the rejection because the account
had enough cash to buy all five shares.

**Observed.** The verifier accepted the rejection. It checked the order
date, ticker and quantity without comparing the cost with cash remaining
at that point in the order sequence. The standard run reproduced all 345
cash rejections without verifying their individual reasons.

**Retest — resolved.** The verifier flagged the false rejection and
checked all 349 rejections in execution order. Each of the 345 cash
rejections had a genuine shortfall after earlier orders and fees.
The smallest was INR 6.39835. Two missing bars, one non-EQ bar and
one trading restriction accounted for the other four.

#### 3. The engine filled more shares than traded in the entire session

The test set daily volume to one share and requested an intraday purchase
of five shares followed by a full exit at the close.

**Expected.** A session with one share traded cannot support a five-share
purchase and a five-share sale. The simulator should reject the order or
flag the fills as infeasible during reconciliation.

**Observed.** The [execution check](backtester/engine.py) accepted any
positive volume. It filled all five shares at the open and another five
at the close. Every EQ row in the evaluation period had volume of at
least ten shares, so this specific shortfall did not occur in the study.
Daily volume alone cannot confirm liquidity at the open or close.

**Retest — resolved.** The simulator rejected the five-share round trip
at daily volumes of 0, 1, 5 and 9 and accepted it at 10. A volume rejection
did not free up funds for another order at the same open. The lowest
daily EQ volume in the evaluation period was 3,147 shares.

#### 4. A later corporate action stopped a simulation after a full exit

Each run started with INR 100,000, bought five shares at the first open
and sold all five at the next open. There were no further orders.
Both runs finished with zero shares through the session before the
action. Extending only the end date to the ex-date raised `PendingAdjustment`.

| Stock | Bought | Sold | Last successful close | Cash after exit (INR) | First failing close |
| --- | --- | --- | --- | ---: | --- |
| JUBLFOOD | 12 Apr 2022 | 13 Apr 2022 | 18 Apr 2022 | 99,797.425 | 19 Apr 2022, split |
| RELIANCE | 23 Oct 2024 | 24 Oct 2024 | 25 Oct 2024 | 99,951.02225 | 28 Oct 2024, bonus |

The [engine](backtester/engine.py) requested adjusted history from the first
holding through the final close. Neither stock was held on the eve of
the action, so both accounts should have kept the cash shown above.

#### 5. Reordering same-day events changed dividend income

A synthetic basket held five shares at INR 100 before a 2-for-1 split
and a dividend of INR 3 per pre-split share. Starting equity was INR 1,000,
fees were zero and the post-split close was INR 50.

| Event order | Ending shares | Dividend (INR) | Ending equity (INR) |
| --- | ---: | ---: | ---: |
| Dividend then split | 10 | 15 | 1,015 |
| Split then dividend | 10 | 30 | 1,030 |

The [basket calculation](backtester/hold.py) used the share count left by
the previous row. Apply the documented entitlement basis regardless of input
order. If the basis is unclear, flag it for review. No dividend coincided
with a split or bonus for the same stock in the evaluation catalogue.

#### 6. The overnight verifier accepted a dividend that created shares

In a two-session test, five shares at INR 100 earned a cash dividend of
INR 15. The [verifier](backtester/verify.py) accepted the correct ending
equity of INR 1,014.50. It also accepted INR 50,514.50 after the dividend
row changed the share count from five to 500 and the marks and totals
were updated to match. The price inputs stayed the same.

Recompute share changes and income from the source terms before comparing
them with the event report. A cash dividend alone must leave units unchanged.

#### 7. Invalid dates and performance figures passed intraday verification

Starting from a valid five-session export, each test changed one field
on a day with no trades and restored the original before the next test.
The verifier accepted `2024-01-02x` in place of 3 January, realized P&L of
INR 123,456, a daily return of 9,900% and drawdown of 9,900%. It correctly
rejected an incorrect cash balance on the same row.

Compare the full date sequence with the trading calendar. Recalculate
P&L, daily returns and drawdown from fills and balances so each altered
report fails on the affected session.

### Overnight valuation and remaining checks

The 60-stock basket reproduced 385 dividend components, four splits,
three bonuses, three demergers, two mergers and one restructuring.
There were ten claim legs and 1,169 missing EQ prices. The strict
account left 1,072 daily values blank.

The ending value excluding SpiceJet came to INR 1,207,923.59. Adding
the developer's carried SpiceJet value of INR 40.05 gives the reported
INR 1,207,963.64. The three BSE Parquet files and `500285.csv` were
missing locally, so the review could not verify that price independently.

With the [BSE inputs](backtester/SETTLEMENTS.md#local-inputs) in place, run
`python -m backtester.study` and `python -m backtester.verify` twice
using separate output folders. Check all 1,241 daily valuations and
compare the 51 output files byte for byte. Record the tested commit,
reviewer's name and results here.
