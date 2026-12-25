# Data pipeline edge cases

We checked three original NSE ZIPs and compared their EQ rows with the
unadjusted TejHQ files. The [comparison](README.md#exploratory-comparison-on-24-december-2026)
covers two legacy reports and one UDiFF report. Independent validation is pending.

The planned dataset covers 60 securities, 20 each from the large-, mid-
and small-cap groups. Evaluation starts on 19 December 2021, with earlier
observations for indicator warm-up. Calendar boundaries can fall on closed days.

The planned `prices.csv` columns are `date,ticker,open,high,low,close,volume`.
Use ISO dates, decimal prices, official closes, EQ observations and unique
date/ticker keys in deterministic order. Keep raw and adjusted values separate.
Store source identifiers, eligibility, adjustment factors and exceptions
outside this file. The adjusted-volume rounding rule still needs a decision.

## Report acquisition and recovery

The current behaviour below has developer tests. The last column lists
work that still needs implementation, original reports or independent checks.
See the [README](README.md) for commands and the cache layout.

| ID | Risk | Current handling | Remaining work |
| --- | --- | --- | --- |
| D04 | A closure or special session changes the expected dates. | The provisional pilot includes Muhurat trading. The TejHQ CLI checks the bundled calendar and reports uncovered dates separately. The TejHQ CLI and downloader planning accept closed-only ranges. A 404 leaves a gap. | Reconcile later notices, unexpected closures and special weekend sessions. |
| D06 | An incomplete transfer, HTML response, wrong date or corrupt ZIP could enter the dataset. | Check the expected member, CRC, required headers, dates throughout the report and EQ coverage. Retry transient failures within limits. Carry Retry-After across dates and suspend on ambiguous instructions. | Keep HTTP failures separate from calendar closures. The three sample ZIPs passed the provisional 1,000-symbol floor. Check it across more dates. |
| D07 | A format change could shift fields or units. | Detect legacy and UDiFF headers, including reordered fields, BOMs and trailing columns. Hold unexpected date and schema combinations for review after row checks. Stop on the first error. | Both formats matched TejHQ turnover in rupees on the sampled dates. Recheck units during normalization. |
| D20 | A later success could hide a historical gap. | Recheck the requested range, validate cached files and retry missing dates on import. Compare clean and recovered runs using original checksums. | Rebuild affected derived outputs and record dataset versions and parameters. |
| D22 | A final report may still be unpublished. | Record an evidenced delay before acceptance. Later notices raise a conflict and preserve the accepted checksum. Reject unexpected member names. | Verify finality and actual publication timing from exchange evidence. |
| D23 | A cached file changes or becomes unreadable. | Compare SHA-256 before reuse. Isolate damaged copies, preserve the old checksum and allow recovery. Unchanged bytes flagged by newer review rules stay in place. | Check recovery against original archives. A changed checksum alone cannot establish a revision. |
| D24 | An exchange correction could change prior results. | An explicit refresh keeps both valid versions. A pending correction stays visible when the accepted report needs review. Acceptance requires the pending checksum and evidence. | Review source notices manually. Rebuild normalized and adjusted history after confirmed changes. |
| D26 | Concurrent writes could leave inconsistent records. | One writer holds a file lock. Each transfer has a separate temporary file. Restart isolates abandoned parts. | Test separate processes, interrupted writers and publication of the final dataset. |

Tests cover [calendar rules](tests/test_calendar.py), [source routing](tests/test_sources.py),
[HTTP requests](tests/test_downloader.py), [archive checks](tests/test_validator.py),
[cache recovery](tests/test_manifest.py) and [end-to-end runs](tests/test_integration.py).

For TejHQ, [synthetic Parquet tests](tests/test_tejhq.py) cover pilot
gaps and unexpected dates (D04), damaged files and manifest mismatches
(D06), and required types, columns and file years (D07). A successful
read only covers available rows. The pinned files end on 30 October 2026.

## Security history and row quality

[Synthetic observation tests](tests/test_observations.py) cover the shared
checks in D03 and D08–D11. Independent validation is pending.

[Archive tests](tests/test_validator.py) cover the current daily checks.
Identity checks cover the 60-session snapshot window. Longer histories remain open.

| ID | Risk | Handling and limits |
| --- | --- | --- |
| D01 | A company lists after the window starts. | Planned. Use the official listing date or label the first observation as a proxy. Never create earlier prices. |
| D02 | A suspension, halt, delisting or long inactivity interrupts trading. | Planned. Record status and effective dates, preserve genuine history and keep the original cohort. Distinguish security events from missing files. |
| D03 | A security moves between EQ and BE or another series. | The snapshot audit counts EQ, BE, BZ and absent sessions separately and stops on an unknown constituent series. Dated series transitions and export eligibility remain open. |
| D05 | A security is missing from an otherwise valid report. | Planned. Check listing, suspension, delisting, series, trading activity and source coverage. Keep unexplained gaps open. Never invent or forward-fill prices or volumes. |
| D08 | Tickers change or get reused, and ISINs can change. | The snapshot audit keeps each spelling separate. The identity reader links the approved Angel rename and four splits after checking both sides. Unexplained gaps and unknown changes require review. Full date coverage alone cannot establish continuity. |
| D09 | Duplicates or overlapping inputs could double-count observations. | Shared checks reject repeated EQ tickers and shared EQ ISINs within each date and source. TejHQ rows are sorted by date before validation across batches. Cross-source matches are allowed. Comparison and conflict quarantine are planned. |
| D10 | Missing fields, invalid dates or malformed numbers distort prices and volume. | Shared checks reject missing or non-finite EQ values, non-positive prices, negative or fractional volume and negative turnover. Verify units and non-EQ field conventions with originals. |
| D11 | Inconsistent OHLC, zero volume or unusual moves can distort returns. | Partial. Open and close must lie within the daily range. Zero volume alone is allowed. Review zero volume and moves of ±20% or more against actions and gaps before drawing conclusions. Cross-day flags are planned. |
| D18 | A calendar year may contain fewer than 252 usable sessions. | Planned. Count eligible observations per security and indicator, report gaps and delay eligibility until the lookback is available. |
| D21 | Missing observations could imply an impossible simulated trade. | Planned. Expose eligibility and gap reasons separately. Define valuation and execution rules for unavailable or illiquid securities before backtesting. |

[Identity tests](tests/test_identity.py) cover gaps, overlapping tickers
and rename approval (D08). They also check the event dates against the
observed ISIN transitions for AFFLE, CESC, IRCTC and KPRMILL (D12).
CESC has a direct pairing notice. AFFLE, IRCTC and KPRMILL use [combined evidence](README.md#split-evidence).

[Liquidity tests](tests/test_liquidity.py) check that BE and BZ days stay
out of the median, observed EQ zeros count, missing sessions cannot become
zeros and a split leaves traded value unchanged (D03, D05, D12).

## Corporate actions and adjustments

[Action source tests](tests/test_action_sources.py) cover alias dates,
duplicate events, series conflicts and cached file integrity (D03, D08,
D09, D13). The inventory preserves possible aliases outside their observed
dates for review and never treats a purpose match as a verified factor.

All adjustment work is planned. The initial return series will cover
splits and bonuses and exclude cash dividends.

| ID | Risk | Planned handling |
| --- | --- | --- |
| D12 | Splits and bonuses create artificial price jumps. | Apply verified share factors cumulatively only before each ex-date. Divide OHLC and multiply volume. Document fractional volumes. Check a real split, bonus issues, multiple actions and ex-date boundaries. |
| D13 | Dividends, rights, mergers, demergers, spin-offs and buybacks can require different treatment. | Preserve source text, event type and effective dates. Review official terms and keep unresolved actions separate. Never guess factors. |
| D14 | Duplicate, corrected or cancelled events can apply the wrong factor. | Version events by identity, terms and date. Apply each once and rebuild affected history from raw prices after corrections. |
| D15 | An ambiguous description can lead to an incorrect adjustment. | Retain the original description and consult official notices. A price jump alone cannot establish an action. |
| D16 | Multiple adjustment conventions can lead to double adjustment. | Record the price and volume basis, inputs and factors. Compare equivalent series and keep the raw history reproducible. |

## Selection, comparison and publication

| ID | Risk | Handling and limits |
| --- | --- | --- |
| D17 | Using later information can introduce survivorship or look-ahead bias. | The fixed cohort assumes the 30 November 2021 snapshot was available before evaluation. Publication remains unverified. [Universe tests](tests/test_universe.py) check that the warning survives export. Never replace a member based on later performance or disappearance. |
| D19 | A second source may disagree with NSE. | [The comparison](README.md#read-an-nse-zip-and-compare-sources) checks both directions, separates identity conflicts and reports exact differences in six raw EQ fields. All 5,252 rows matched on three dates. Broader sampling and independent review remain open. |
| D25 | An interrupted build could leave inconsistent prices and metadata. | Each constituent audit writes a unique temporary CSV before replacing the previous file. Publishing prices and metadata together remains planned. |

[Selection tests](tests/test_selection.py) cover D03, D08 and D17.
The provisional preview checks the snapshot date, identity status and EQ
coverage before choosing stocks. Tests cover stale audits, tied ranks and
cases where the industry limit forces a lower-ranked pick or makes a group
impossible to fill. The preview stops before writing if no solution exists.

[Scenario tests](tests/test_selection_review.py) cover D03 and D08.
Hypothetical links leave the baseline unchanged. A checked EQ shortfall
excludes a candidate, while a missing measurement or conflicting cutoff
ISIN stops the comparison.

[Constituent tests](tests/test_constituents.py) cover D03, D08, D17 and D25,
including the observation cutoff and failed or overlapping writes.

[Reader tests](tests/test_reader.py) cover both NSE schemas, official close
and non-EQ handling (D03, D07). [Comparison tests](tests/test_compare.py)
cover duplicate and conflicting identities, missing rows, numerical
precision and unresolved cache decisions (D08, D09, D19, D24).

## Reviewing changes

Extend the relevant case when a new example appears. Record affected
dates and securities, evidence, impact, handling, limitations and tests.
Keep raw reports and exception logs local.

A teammate who did not implement the change tests the final commit and
records the environment, inputs, expected and observed results, failures,
fixes and retests in [VALIDATION.md](../VALIDATION.md). Changes after
review need a fresh check before merging into `main`.
