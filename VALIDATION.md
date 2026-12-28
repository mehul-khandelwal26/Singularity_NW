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

**Changes needed.** Independent sign-off is pending.
All 614 tests passed and the five intraday runs
matched the [developer results](backtester/FINDINGS.md). Three additional
checks exposed problems with split accounting, order verification and
trading volume. All three remain open on [PR #3](https://github.com/mehul-khandelwal26/Singularity_NW/pull/3).

- Developer - Arush Agrawal
- Reviewer - Mehul Khandelwal (`mehul-khandelwal26`), with Codex assistance
- Initial review - [`a0f11ad6bd182e5948f26d091db51c49809aa08a`](https://github.com/mehul-khandelwal26/Singularity_NW/commit/a0f11ad6bd182e5948f26d091db51c49809aa08a)
- Environment - Windows 11 build 26300, Python 3.14.3, pytest 9.2.0 and
  pyarrow 27.0.0 in the project `.venv`.
- Inputs - Synthetic test cases and the local NSE export for 60 stocks.
  The evaluation ran from 20 December 2021 through 18 December 2026.

### Tests and reproduction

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

### Strategy results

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

### Open findings

The following cases used synthetic inputs. They show where the current
checks fail. Their impact on the historical runs is recorded separately below.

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

**Retest.** Repeat the exit with a late notice. Check that the strategy
cannot see the notice early and that the final report accounts for all
ten shares or flags the unresolved trade.

#### 2. The verifier accepted an incorrect insufficient-cash rejection

The test supplied the [verifier](backtester/verify.py) with a rejected
order for five shares at INR 100. Cash available was INR 1,000,000.
The order cost INR 500.50 including the 0.1% fee.

**Expected.** The verifier should flag the rejection because the account
had enough cash to buy all five shares.

**Observed.** The verifier accepted the rejection. It checked the order
date, ticker and quantity without comparing the cost with cash remaining
at that point in the order sequence. The standard run reproduced all 345
cash rejections, but their individual reasons still need checking.

**Retest.** Check one affordable order and one that earlier purchases
made unaffordable. Then replay the 345 rejections in execution order,
including fees and any applicable slippage.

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

**Retest.** Check zero volume, one share and ten shares against the same
round trip. Keep full-day volume out of the opening decision and check
the combined quantity of both fills when reviewing the session.

### Overnight valuation and remaining checks

The 60-stock basket reproduced 385 dividend components, four splits,
three bonuses, three demergers, two mergers and one restructuring.
There were ten claim legs and 1,169 missing EQ prices. The strict
account left 1,072 daily values blank.

The ending value excluding SpiceJet came to INR 1,207,923.59. Adding
the developer's carried SpiceJet value of INR 40.05 gives the reported
INR 1,207,963.64. The three BSE Parquet files and `500285.csv` were
missing locally, so the review could not verify that price independently.

Before approval, retest all three findings on the revised commit. With
the [BSE inputs](backtester/SETTLEMENTS.md#local-inputs) in place, run
`python -m backtester.study` and `python -m backtester.verify` twice
using separate output folders. Check all 1,241 daily valuations and
compare the 51 output files byte for byte. Record the tested commit,
reviewer's name and results here.
