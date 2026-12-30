# Backtester findings

Arush Agrawal developed the [backtester](README.md) for [PR #3](https://github.com/mehul-khandelwal26/Singularity_NW/pull/3).
The reviewer maintains the
[project validation log](../VALIDATION.md#pr-3--daily-portfolio-backtester--28-december-2026).

## Horizon v1 correction on 30 December 2026

Event Horizon passed **19/19 backtester cases** and **8/8 strategy
checks** on the corrected submission. The [validation log](../VALIDATION.md#official-horizon-results-on-30-december-2026)
records the archive, matching commit and GitHub Actions runs.

The [PR review](../VALIDATION.md#horizon-writes-the-wrong-equity-file)
identified a nine-column response and an intraday execution assumption.
The [v1 rules](https://github.com/GAURAVSVNIT/Singularity_Starter_Pack/blob/main/docs/backtester_spec_v1.md)
require a closing equity series and a portfolio that carries between
rebalances. The submission now runs [that replay](main.py). The original
[intraday comparison](intraday.py) remains available separately.

### Rechecking the three-session example

With INR 10,000, a 20% target and a 0.1% cost, 6 January opens at 100.
Buying 20 shares costs 2,000 plus 2 in fees. The close at 110 leaves
equity of 10,198. At the next open of 150 the account is worth 10,998.
The new 20% target is 2,199.60. Selling 800.40 of stock costs 0.8004.
With the close still at 150, final equity is **10,997.1996**.
The command returned all three expected values in a two-column file
at the extensionless path. The earlier 10,182.11 result belongs to the
whole-share comparison.

### Developer checks on the working tree based on `b3ae2a2`

- [Rule cases](tests/test_horizon.py) cover sparse and empty weights,
  decisions across a weekend, omitted holdings, fractional quantities,
  unavailable quotes, fee debits and the weight tolerance. The
  [command check](tests/test_submission.py) compares every output date
  and balance for paths with and without a file extension.
- A separate calculation using exact fractions mapped each decision
  to its next open and deducted fees on changes in traded value.
  Across 100 synthetic scenarios with missing quotes and 2,200 closing
  balances, the largest relative difference was below 1.2 × 10⁻⁵⁹.
- Windows denied a temporary directory rename in the lab test. With
  a fresh temporary directory under `build/`, all 1,013 tests passed.
  No lab code changed.
- The three pinned BSE files and the 33 additional closes matched the
  [input checks](SETTLEMENTS.md#local-inputs). With Python hash seeds
  31 and 137, both study runs reconciled 362,156 intraday fills, 1,241
  modeled overnight valuations and ten claim legs. All 51 output files
  matched byte for byte. The modeled basket ended at INR 1,207,963.64.
  This includes a carried SpiceJet mark, not a confirmed settlement.

## Earlier intraday replay and held share changes on 30 December 2026

Codex ran the developer checks on Windows and in a Linux container using
the working tree based on `6705596`. The [intraday command](README.md#local-intraday-comparison)
replays supplied weights without selecting a strategy. The tests use
the project's next-open entry, same-day close exit and a per-side cost
of 0.001. The organizer's exact output schema and hidden grader were
unavailable. These are local results.

| Check | Observed result |
| --- | --- |
| Repository and offline tests | 1,002 tests passed twice with UTF-8 mode enabled and disabled. A copy without licensed inputs passed all 446 backtester tests. |
| Week 1 Docker workflow | Both commands passed the synthetic test. The 30-stock strategy and replay took 9.8 seconds together with two CPUs, 4 GB of memory and networking disabled. |
| 60-stock strategy replay | 85,512 targets over 1,487 sessions produced 48,344 fills and 14,620 skips. Cash fell from INR 1,000,000 to INR 8,728.90, a loss of 99.13%. Total fees were INR 437,835.40. |
| Independent check | Integer calculations matched every daily balance, fee, fill and rejection on the 30- and 60-stock scenarios. Replaying the separate annual selection weights matched all 1,487 balances of the generic weight study. |
| Historical study | All 51 files matched the earlier study. The verifier reconciled 345 standard cash rejections, ten claim legs and 1,241 modeled overnight balances. |

The 60-stock scenario uses the raw price export as a generic input to test
the command. It includes warm-up dates and lacks the local market's separate
corporate-action feed. Its loss is specific to these inputs, weights, fees
and execution assumptions. The strategy itself was unchanged.

The [historical audit](tests/historical_audit.py) repeated the seven
[holding windows](../VALIDATION.md#holding-through-a-split-or-bonus-at-cdf12cb).
All four splits and three bonuses paused decisions at the ex-date close
and resumed at the next close. Holdings, acquisition cost and daily
equity reconciled for all eight sessions in each window. A simulation
ending with a pending entitlement still refuses to publish a final value.

## Earlier local acceptance check on 30 December 2026

Codex checked the working tree based on Mehul's Week 1 submission
[`e85d5eb`](https://github.com/mehul-khandelwal26/Singularity_NW/commit/e85d5ebaeb0462b5b59060966ec2284a5e8f5677) against the
[PR #3 acceptance criteria](README.md#acceptance-for-pr-3) on Windows
with Python 3.13.5. The local changes include the new allocation and quote
modules and six new regression modules. The base commit alone does not
contain these changes. This is a developer check. Independent approval
must cover the final commit.

### What changed since the base commit

- [Allocation](allocation.py) uses exact comparisons at weight rounding
  boundaries. Opposing signals cancel, and tiny valid changes survive.
- [Quote checks](quotes.py) cover session order, schedule flags, identity,
  price bounds, volume, series and adjustment dates. The engine checks
  custom share-change maps against the history visible at the time.
- The ledger validates complete order and dividend streams, including
  generators. Strategies can skip decisions on provisional exits.
  Malformed CSVs, duplicate orders and ambiguous security keys fail early.
- A clean Windows run found a test fixture writing a full-width digit using
  the default code page. Writing the fixture in UTF-8 lets the price parser
  reject the malformed input as intended.

### Follow-up checks on inputs

The [27 regression cases](tests/test_input_contracts.py) cover three ways
malformed inputs could change a result. Running 18 of these against the
saved pre-fix source produced 13 failures. The five cases for ordinary
replay already passed. All 27 cases pass on the updated code.

- A close of 120 above a high of 95 turned a flat signal into a purchase.
  The strategy, allocation, lab and overnight paths now check supplied
  price bounds before using adjusted quotes.
- The ledger could assign MINDTREE's merger to RELIANCE, or apply it on
  the wrong day. Both ledger and verifier check scheme terms before
  looking up the holding. The historical check matched all seven schemes.
- The baseline could turn even a negative or fractional target into a
  five-share purchase. It now checks the original target and distinguishes
  a valid zero from an unavailable signal.

The [20 source agreement tests](tests/test_source_agreement.py) cover
two further cases. On the saved source before these changes, 19 failed
and the valid merger passed. All 20 pass on the updated code.

- A raw close of 100 and an adjusted high and close of 101 could generate
  a five-share buy or a 20% weight without a share change. Signal windows
  now reconcile quotes with raw data and disclosed factors at that close.
  Tests include a genuine split whose adjusted price requires rounding.
- Changing the MINDTREE merger ratio from 73:100 to 2:1 while retaining
  its event ID turned a claim of 3.65 shares into 10. The ledger and
  verifier now require all scheme terms to match the reviewed catalogue.

### Evidence for review

| Check | Result |
| --- | --- |
| Windows tests | All 961 repository tests passed twice, with UTF-8 mode enabled and disabled. A clean source copy passed all 405 backtester tests without the market publication. |
| Week 1 submission | The strategy passed its Docker smoke test with networking disabled, two CPUs and 4 GB of memory. On the same 30-stock scenario, all 43,249 output rows matched the original submission byte for byte. Removing later dates preserved the first 21,795 rows. |
| Guide 01 | Practice and A–E passed. The future-price change preserved the first four lines. Zero prices and duplicate dates were rejected. The RELIANCE run ended at INR 99,530.73. |
| Reproducibility | Seeds 5371 and 3967 produced 51 byte-identical files, matching the archived runs for seeds 87, 992 and 4019. Both weight studies also matched their previous three-file outputs. |
| Market inputs | All 85,512 same-session adjusted EQ quotes matched the raw open, high, low, close, volume and ISIN. |
| Accounting | A separate calculation using the price export and order log matched 362,156 intraday fills across five scenarios, including the funding decisions behind 345 standard cash rejections. Standard final equity was INR 236,345.01. |
| Corporate actions | The verifier reconciled ten claim legs and 1,241 overnight valuations. A second calculation summed each day's components to the reported total. The final INR 1,207,963.64 is an economic estimate under the [settlement assumptions](SETTLEMENTS.md). |
| Targets | All 74,460 local targets and 89,220 generic targets met the allocation limits. Prior-year model choices, next-session quantities, fees and selected balances reconciled in both runs. |
| Timing and portability | A separate 30-stock CSV completed in 11.2 seconds. Reversing the input order and truncating at 20 December 2023 reproduced the corresponding prefix of the weights, ledger and model choices. |

This earlier run covered the strategy and local simulator before the
separate `backtester.main` command was implemented.

The [annual selection experiment](WEIGHTS.md) still lost 97.72%. Its
selected account ended at INR 22,756.22. Improving that strategy is a
separate research question. The organizer's hidden runner, actual broker
settlement and human validation remain outside these results.

## Retest of the eight findings on f1c1e9d

Codex ran these developer checks on Windows with Python 3.13.5 on
29 December 2026. Broader examples showed that five fixes in the earlier
review still had edge cases. [The new tests](tests/test_reaudit.py)
exercise all eight reproductions and related cases.

| Finding | Result |
| --- | --- |
| N1 | A distribution reset with insufficient date evidence stops valuation. Multiple ex-dates use their own prior holdings. |
| N2 | History-only feeds can carry each disclosed change with a pending adjustment. An ambiguous history stops the decision instead of reusing stale factors. |
| N3 | Forced edits to the callback's positions and equity leave the private journal, actual sales and entitlement checks intact. |
| N4 | Daily returns preserve tiny differences until aggregation. Weight changes subtract exact fractions before rounding. The verifier recomputes risk from balances. |
| N5 | Gross dividend and modeled basket balances preserve a credit of 10^-40 on a principal of 10^34. |
| N6 | Invalid successor dividend amounts are rejected before combining components or valuing a payment. |
| N7 | Basket entry prices are compared directly to source opens. A difference of 10^-28 in either direction fails. Equivalent trailing zeros pass. |
| N8 | A repeated dividend source is rejected even without exposure. Distinct payments still accrue on the prior closing quantity. |

### Checks and evidence

- 798 repository tests passed, including 242 backtester tests. The 41
  additions comprise 27 audit cases and [14 allocation cases](tests/test_weights.py).
  All 242 also passed from a separate source tree without local market data.
- All 16 earlier reproductions and 46 independent checks with the documented
  closed-session policy passed. All 18 altered reports were rejected.
- The independent accounting programs covered 11,000 randomized simulations,
  50,000 direct transactions and 8,929 changes of share units. Screening 69,235
  lab windows led to 672 exact replays including all 327 prior examples.
- Seeds 17, 251 and 2709 reproduced all 51 files byte for byte. Compared
  with the prior study, only summary.json, hold_all/modeled_equity.csv and
  overnight_infy/equity.csv changed. Numeric differences were below 10^-20.
  Independent reconstruction matched 74,460 signals, 362,156 fills, 345
  standard cash rejections, 1,241 overnight valuations and all ten claim legs.
  Standard equity ended at INR 236,345.01. The estimated 60-stock basket
  ended at INR 1,207,963.64. Actual settlement remains unverified.
- The [new weight comparison](WEIGHTS.md) is a separate experiment. Its
  selected account lost 97.72%. Recomputing each session from output targets
  and source quotes matched its fees, trades, skipped orders and equity in
  both the 30-stock sample and the 60-stock local run. The original five-share
  experiments remain available for comparison.

## Retest of the 12 findings on 5614951

Codex ran these developer checks on 29 December 2026 using Windows and
Python 3.13.5. The [regressions](tests/test_r5.py) cover all 12 findings.
The [historical checks](tests/historical_audit.py) use local market inputs.

| Finding | Change |
| --- | --- |
| H1 | A late demerger checks holdings immediately before its ex-date. Unresolved exposure stops the run on disclosure, including after an apparent exit. |
| H2 | After replay, pending changes are checked again before a strategy sees restored holdings or account equity. |
| M1 | The lab ranks exact balance changes from starting cash and breaks true ties by earliest session. |
| M2 | The lab stages all three files together and refuses to replace a nonempty directory. |
| M3 | Trade outcomes retain ledger precision. Returns use the balance difference first and CAGR retains extra precision. |
| M4 | Study format v2 adds daily Sharpe bounds and closing weight turnover. The verifier recomputes both from reconstructed balances and holdings. |
| L1 | Intraday mode requires a boolean. Targets must be whole shares within the position limit before funding. |
| L2 | Adjusted prices round in a separate decimal context. |
| L3 | The real lab rejects warm-up dates. |
| L4 | Snapshots expose detached, immutable positions. |
| L5 | Direct dividend inputs must be positive and finite in the ledger and verifier. |
| L6 | The documented order matches execution. Sell larger quantities first, buy smaller quantities first and break ties alphabetically. |

### Retest results

- All 757 repository tests passed, including 201 backtester tests and 42
  new cases. The separate 46-case suite passed with the documented rule
  rejecting a closed Saturday ex-date. The archived test expected a rollover.
- The randomized accounting comparison covered 3,000 simulations, 39,435
  fills and 8,661 partial exits. The historical lab screen covered 69,235
  windows. All 327 flagged observations matched exact changes on replay,
  including six date corrections and two direction corrections.
- Three fresh studies with hash seeds 91, 702 and 3091 passed verification.
  All 51 files matched byte for byte across runs. Relative to the v1 study,
  the summary, six equity files and two period files changed. Existing return
  differences were below 10^-25. Trades, rejections and balances matched.
- Independent calculations matched 74,460 signals, 362,156 intraday fills
  and all 345 standard cash rejections. The standard account ended at
  INR 236,345.01. The 60-stock overnight reconstruction matched 1,241
  sessions and ten claim legs, ending at a modeled INR 1,207,963.64.
  The [valuation assumptions](SETTLEMENTS.md) still apply.

### Daily research metrics

The [report definitions](README.md#reading-the-report) use 1,241 daily
returns and a normal approximation. All five intraday strategies finish
each session in cash, so closing stock weights hide their trading volume.
The gross turnover measure remains available separately.

| Strategy | Daily Sharpe | Approximate 95% interval | Mean daily weight turnover |
| --- | ---: | ---: | ---: |
| Standard | −0.28819 | −0.34497 to −0.23141 | 0 |
| All eligible | −0.26199 | −0.31858 to −0.20541 | 0 |
| Zero fees | −0.08752 | −0.14327 to −0.03178 | 0 |
| Double fees | −0.43666 | −0.49489 to −0.37843 | 0 |
| Five basis points slippage | −0.37182 | −0.42935 to −0.31429 | 0 |
| INFY overnight price | −0.06167 | −0.11736 to −0.00598 | 0.00140250 |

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
