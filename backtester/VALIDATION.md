# Week 1 portfolio exercise

Codex ran these development checks on 28 December 2026 on Windows,
using the project virtual environment and local changes based on `e190100`.
The independent validator should record their name, date, tested commit
and results here after reviewing the implementation.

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

## RELIANCE, 14–18 December 2026

The [real-data command](README.md#week-1-guide-01) bought ten shares at
INR 1,285.50 on 14 December and sold at INR 1,241.10 on 17 December.
Starting from INR 100,000, the price loss was INR 444.00.
Fees were INR 25.266 before rounding. Final equity rounded to INR 99,530.73.

The largest close-to-close move was −2.44% on 16 December. The account
lost INR 310 that day because ten shares fell from INR 1,271 to INR 1,240.
The simulation assumes full fills at each open with zero slippage.

## Multi-year checks on 28 December 2026

Codex ran Python 3.13.5 in the Windows project environment on
`backtester/portfolio` with local changes based on `e190100`.
Run the [study and verification commands](README.md#reproduce-the-multi-year-study)
and repeat both with `--output build/study-repeat`.

- All 614 tests passed, including 556 pipeline and 58 backtester tests.
  Root discovery initially found old copies under data/processed. pytest.ini
  now excludes that generated directory. A missing adjustment factor in
  the synthetic dividend fixture was corrected before the final run.
- The two final reports matched byte for byte across 51 files. Both
  contained 74,460 stock-session decisions over 1,241 trading sessions,
  including 3,464 unavailable signals. The separate verifier reconciled
  362,156 fills against data/prices.csv per run across five intraday cases.
- The standard case traded all 60 names. Of 349 rejected orders, 345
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

These are developer checks. A teammate must independently rerun the tests
and confirm the exercise against the submission commit.
