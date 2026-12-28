# Backtester findings

Arush Agrawal developed the [backtester](README.md) for [PR #3](https://github.com/mehul-khandelwal26/Singularity_NW/pull/3).
Codex ran these checks on 28 December 2026 using Windows, Python 3.13.5
and local changes based on `ce15127`. The reviewer maintains the
[project validation log](../VALIDATION.md#pr-3--daily-portfolio-backtester--28-december-2026).

## Follow-up to the audit of 41a9e3c

See the [developer retest](DEVELOPER_REVIEW.md).
The nine findings affected verification, alternate feeds, exposed disputes,
numeric limits and lab configuration. No historical trading result changed.
The v1 verifier requires the complete study, including periods, INFY, both
small baskets, claim inventories, gap sources and the chart. New tests include
[offline cases](tests/test_audit.py) and [historical attacks](tests/historical_audit.py).
The previous runs below are retained for comparison.

## Extended review of PR #3

Both runs of `python -B -m pytest -p no:cacheprovider -q` passed all 654 tests,
including 98 backtester tests. The [original regression file](tests/test_review.py)
now covers the strategy's next orders. The [extended cases](tests/test_extended_review.py)
cover exposure, entitlement order and corrupted reports.

| Finding in the review log | Developer retest |
| --- | --- |
| 1. Late confirmation | On 5 January the strategy saw five shares. A target of five caused no purchase on 8 January. Equity on 9 January was INR 949.25 including INR 0.75 in fees. A target of zero sold five shares and ended at INR 999.00. |
| 4. Actions after exit | JUBLFOOD retained INR 99,797.425 through 19 April 2022. RELIANCE retained INR 99,951.02225 through 28 October 2024. Each position was empty before its ex-date. |
| 5. Same-day cash and split | Both input orders gave ten shares, INR 15 in dividends on the five original shares and INR 1,015 equity. Ambiguous raw terms require review. |
| 6. Overnight report | The verifier accepted INR 1,014.50. It rejected the altered INR 50,514.50 report even with matching totals, along with inflated income, an unknown source, an omitted row and a repeated row. |
| 7. Intraday report | On an idle session the verifier rejected an invalid date, duplicate date, incorrect realized or unrealized profit, 9,900% return, 9,900% drawdown and incorrect cash. |

For each of the seven historical splits and bonuses, the account bought
five shares three sessions before the ex-date and sold them the next morning.
Runs ending the session before the action, on the ex-date and on each of the
next two sessions preserved the sale proceeds in all 28 cases.

Two fresh runs of `python -m backtester.study` and `python -m backtester.verify`
used separate output folders (`build/extended-review-1` and
`build/extended-review-2`). Each verified 362,156 intraday fills, 1,241
overnight valuations and ten claim legs. All 51 files matched each other
and the previous study byte for byte. The historical strategy results below
are unchanged. The valuation assumptions in [SETTLEMENTS.md](SETTLEMENTS.md)
still apply.

## Original review cases

The [regression tests](tests/test_review.py) reproduce the three issues from
`a0f11ad`. Run `python -m pytest -q backtester/tests/test_review.py backtester/tests/test_extended_review.py`
for all 40 review cases.

1. **Late split.** The strategy sold five shares at INR 50. On confirmation,
   replaying the fills left INR 750 in cash and five unsold shares worth
   INR 250. Ending equity was INR 1,000 with no drawdown. The original
   callback snapshots and order quantities did not change. A run ending
   while confirmation was pending stopped. None of the seven historical
   split or bonus records had a later disclosure date in the pinned inputs.
2. **Rejected orders.** The verifier now flags the false rejection of an
   INR 500.50 order with INR 1,000,000 available. In the standard run all
   345 cash rejections were valid. The smallest shortfall was INR 6.39835.
   Two missing bars, one non-EQ bar and one schedule restriction accounted
   for the other four rejections. All five scenarios reconciled.
3. **Volume.** Five shares bought and five sold require at least ten shares
   traded. The simulator rejected volumes of 0, 1, 5 and 9, and accepted 10.
   Those outcomes did not change opening funds allocated to later orders.
   The minimum observed daily EQ volume during evaluation was 3,147 shares.

Independent overnight review requires the [local BSE inputs](SETTLEMENTS.md#local-inputs)
and the local 33-row SpiceJet extension.

## Week 1 portfolio exercise

Run `python -m pytest -q backtester/tests` from the repository root.
Tests use temporary copies of the practice data.

| Guide check | Observed result |
| --- | --- |
| Reference | All five rows matched expected.txt. Final equity was INR 1,038.94. |
| A. Zero fees | INR 1,040.00 |
| B. All prices at 100 | INR 999.00 |
| C. Last open at 90 | Days 1–4 unchanged. Final equity was INR 939.04. |
| D. Zero close | Rejected the bad price on 7 January 2026. |
| E. Duplicate day | Rejected duplicate dates. Also rejected unordered and short inputs. |

### RELIANCE, 14–18 December 2026

The [real-data command](README.md#week-1-guide-01) bought ten shares at
INR 1,285.50 on 14 December and sold at INR 1,241.10 on 17 December.
Starting from INR 100,000, the price loss was INR 444.00.
Fees were INR 25.266 before rounding. Final equity rounded to INR 99,530.73.

The largest close-to-close move was −2.44% on 16 December. The account
lost INR 310 that day because ten shares fell from INR 1,271 to INR 1,240.
The simulation assumes full fills at each open with zero slippage.

## Multi-year study

Run the [study and verification commands](README.md#reproduce-the-multi-year-study)
and repeat both with `--output build/study-repeat`.

- All 627 tests passed, including 556 pipeline and 71 backtester tests.
  Root discovery initially found old copies under `data/processed`. `pytest.ini`
  now excludes that generated directory. A missing adjustment factor in
  the synthetic dividend fixture was corrected before the final run.
- The two final reports matched byte for byte across 51 files. Both
  contained 74,460 stock-session decisions over 1,241 trading sessions,
  including 3,464 unavailable signals. The separate verifier reconciled
  362,156 fills against `data/prices.csv` per run across five intraday cases.

### Intraday results

The standard case traded all 60 names. Of 349 rejected orders, 345
lacked funds, two lacked a bar, one was non-EQ and one was restricted.
The account paid INR 536,704.99 in fees and had a 76.50% maximum drawdown.
Win rate was 39.09% over 35,108 completed trades.

| Intraday case | Final INR from 1,000,000 | Return |
| --- | ---: | ---: |
| Cash | 1,000,000.00 | 0.00% |
| Three-close rule without fees | 776,277.80 | −22.37% |
| Three-close rule at 0.1% per side | 236,345.01 | −76.37% |
| Same rule plus 5 bps slippage per side | 79,029.25 | −92.10% |
| Same rule at 0.2% per side | 26,298.04 | −97.37% |
| Buy every eligible name at standard fees | 73,015.42 | −92.70% |

The signal lost money even without fees. Turnover made costs particularly
large. The standard case returned −26.62% through 2023, −27.24% during
2024 and −55.73% from January 2025 through 18 December 2026.

### Overnight and corporate-action checks

Guide Rule B on INFY ended at INR 993,545.63 before dividend income and
INR 993,953.13 with gross accrued dividends. Holding five INFY shares from
the first open ended at INR 997,541.99 including dividends. Both retained
most capital in cash. The six-name share-change exercise had no missing
marks and ended at INR 1,047,470.82.

The fixed 60-name basket recorded 385 dividend components, four splits,
three bonuses, three demergers, two mergers and one restructuring.
The strict account record leaves 1,072 daily values blank when delivery or
EQ prices are missing. The [economic valuation](SETTLEMENTS.md) covers all
1,241 sessions and ten claim legs separately. The verifier recomputed the
holdings, entitlement ratios, dividend totals and daily balances. It checked
that a prelisting bundle never overlaps a separately priced leg.

The model ended at INR 1,207,963.64, up 20.80% with a 12.05% maximum drawdown.
Omitting fractional proceeds and stale closing marks gives INR 1,204,393.73
at the end. Both include gross dividends. These totals assume entitlement
to whole shares. No broker receipts were available.
