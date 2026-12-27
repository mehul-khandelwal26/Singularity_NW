# Data pipeline edge cases

This register separates current checks from planned work. The
[findings](FINDINGS.md) explain the evidence behind the decisions.
See the [data contracts](README.md#common-raw-observations) for the raw
fields and [final export](README.md#price-contract). Developer tests are listed under each section.
Independent validation is pending.

## Report acquisition and recovery

The current behaviour below has developer tests. The last column lists
remaining work and limitations.
See the [README](README.md) for commands and the cache layout.

| ID | Risk | Current handling | Remaining work |
| --- | --- | --- | --- |
| D04 | A closure or special session changes the expected dates. | The provisional pilot includes Muhurat trading. The TejHQ CLI checks the bundled calendar and reports uncovered dates separately. The TejHQ CLI and downloader planning accept closed-only ranges. A 404 leaves a gap. | Reconcile later notices, unexpected closures and special weekend sessions. |
| D06 | An incomplete transfer, HTML response, wrong date or corrupt ZIP could enter the dataset. | Check the expected member, CRC, required headers, dates throughout the report and EQ coverage. Retry transient failures within limits. Carry Retry-After across dates and suspend on ambiguous instructions. | Keep HTTP failures separate from calendar closures. The three sample ZIPs passed the provisional 1,000-symbol floor. Check it across more dates. |
| D07 | A format change could shift fields or units. | Detect legacy and UDiFF headers, including reordered fields, BOMs and trailing columns. Hold unexpected date and schema combinations for review after row checks. Stop on the first error. | Both formats matched TejHQ turnover in rupees on the sampled dates. Recheck units during normalization. |
| D20 | A later success could hide a historical gap. | Recheck the requested range, validate cached files and retry missing dates on import. The offline rebuild reconciles dates and records the cleaning version and export hashes. | Compare recovered history against the prior snapshot after corrections. |
| D22 | A final report may still be unpublished. | Record an evidenced delay before acceptance. Later notices raise a conflict and preserve the accepted checksum. Reject unexpected member names. | Verify finality and actual publication timing from exchange evidence. |
| D23 | A cached file changes or becomes unreadable. | Compare SHA-256 before reuse. Isolate damaged copies, preserve the old checksum and allow recovery. Unchanged bytes flagged by newer review rules stay in place. | Check recovery against original archives. A changed checksum alone cannot establish a revision. |
| D24 | An exchange correction could change prior results. | An explicit refresh keeps both valid versions. A pending correction stays visible when the accepted report needs review. Acceptance requires the pending checksum and evidence. | Review source notices manually. Rebuild normalized and adjusted history after confirmed changes. |
| D26 | Concurrent writes could leave inconsistent records. | File locks serialize rebuilds and final publication. Each transfer has a separate temporary file. Restart isolates abandoned parts. | Stress-test separate processes and interrupted writers. |

Tests cover [calendar rules](tests/test_calendar.py), [source routing](tests/test_sources.py),
[HTTP requests](tests/test_downloader.py), [archive checks](tests/test_validator.py),
[cache recovery](tests/test_manifest.py) and [end-to-end runs](tests/test_integration.py).

For TejHQ, [synthetic Parquet tests](tests/test_tejhq.py) cover pilot
gaps and unexpected dates (D04), damaged files and manifest mismatches
(D06), and required types, columns and file years (D07). A successful
read only covers available rows. The pinned files end on 30 October 2026.

[Hybrid reader tests](tests/test_hybrid.py) cover D04, D05, D09 and D23.
They check the source boundary, special sessions, missing cache decisions,
duplicate non-EQ rows, replacement of accepted ZIP bytes and concurrent
revisions. The rebuild excludes cache writers until publication finishes.
[Action tests](tests/test_actions.py) replace the CSV after the initial
read to check that a later version cannot change the verified notices.
They also cover D24 for the [revised NSE CSV](FINDINGS.md#revised-nse-corporate-action-export).
Even changes outside the selected securities require a reviewed checksum.
The extension requires the reviewed symbol and ISIN on each archive date. An unverified identity or unsupported corporate action
requires investigation before publication.

## Security history and row quality

[Synthetic observation tests](tests/test_observations.py) cover the shared
checks in D03 and D08–D11.

[Archive tests](tests/test_validator.py) cover the current daily checks.
The selection reader covers 60 sessions. The retrospective map checks all available sessions, including series changes and missing rows.

| ID | Risk | Handling and limits |
| --- | --- | --- |
| D01 | A company lists after the window starts. | Confirm admission against the dated identity. Matching provider history alone supports inference only. Flag trades before admission and keep later missing sessions separate. |
| D02 | A suspension, halt, withdrawal or long inactivity interrupts trading. | Distinguish scheme suspensions, discontinuations and withdrawal of trading permission. Record readmission separately. A disappearing price alone leaves the cause unresolved. |
| D03 | A security moves between EQ and BE or another series. | Keep all series and record changes between observed sessions. A non-EQ session breaks EQ warm-up. Execution policy remains open. |
| D05 | A security is missing from an otherwise valid report. | Keep the security-session in coverage without creating a bar. Retrospective classifications carry confidence and evidence. |
| D08 | Tickers change or get reused, and ISINs can change. | The snapshot audit keeps each spelling separate. The identity reader links the approved Angel rename and four splits after checking both sides. Unexplained gaps and unknown changes require review. Full date coverage alone cannot establish continuity. |
| D09 | Duplicates or overlapping inputs could double-count observations. | Shared checks reject repeated EQ tickers and shared EQ ISINs within each date and source. TejHQ rows are sorted by date before validation across batches. Cross-source matches are allowed. The comparison reports conflicts. Quarantine of conflicting observations remains planned. |
| D10 | Missing fields, invalid dates or malformed numbers distort prices and volume. | Shared checks reject missing or non-finite EQ values, non-positive prices, negative or fractional volume and negative turnover. Verify units and non-EQ field conventions with originals. |
| D11 | Inconsistent OHLC, zero volume or unusual moves can distort returns. | Check open and close against the daily range. Flag zero volume or turnover and absolute close movements of 20% or more alongside actions and skipped sessions. Keep valid values. |
| D18 | A calendar year may contain fewer than 252 usable sessions. | Count consecutive EQ closes for each requested window. Restart after gaps, ineligible series or disclosed demergers. Hold windows crossing unconfirmed share changes. |
| D21 | Missing observations could imply an impossible simulated trade. | Check dated schedule permissions separately from observed and indicator flags. Weekly restrictions use the first exchange session even in a partial week. Execution and valuation rules remain open. |

[Cleaning tests](tests/test_cleaning.py) cover D01–D03, D05, D08–D12, D17,
D18 and D21. They check late disclosures, successive events on one ISIN,
the full financial schema and unchanged source bars.
[Restriction tests](tests/test_restrictions.py) also cover D01, D02, D05,
D08 and D21 with holiday weeks, special sessions, identity changes and
conflicting evidence.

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

[Action tests](tests/test_actions.py) cover dated aliases, ticker reuse, gaps,
series changes, exact terms, conflicts and interrupted publication (D03,
D05, D08, D12-D16, D25). See [the workflow](README.md#corporate-actions-and-dated-identities).
[Adjustment tests](tests/test_adjustments.py) cover D12–D17 and D26,
including historical cutoffs, missing bars, damaged inputs and failed
publication. [Real comparisons](FINDINGS.md#share-unit-checks) cover
ordinary splits and bonuses. [Portfolio tests](tests/test_portfolio_events.py)
cover D13–D17 and D26, including optional rights, delayed credit, conflicting
terms, replay under renamed labels, swapped ISINs, dated aliases, future
catalogue errors, late disclosures and interrupted publication.
Portfolio accounting remains open.

| ID | Risk | Handling and limits |
| --- | --- | --- |
| D12 | Splits and bonuses create artificial price jumps. | Verified factors divide OHLC and multiply volume strictly before the ex-date. Products and fractional volumes are exact. Reverse splits and sequential actions have synthetic coverage. |
| D13 | A distribution or conversion can change holdings without a price factor. | [Portfolio events](README.md#portfolio-events) retain original and resulting identities, exact claims and fractions. Rights and buybacks are optional. Dividend cash is excluded. Require evidence of credit and trading admission. A price for the surviving company cannot establish delivery. Settlement, valuation and execution remain open. |
| D14 | Duplicate, corrected or cancelled events can apply the wrong factor. | Exclude exact duplicates. Scope clear cancellations to their event family and hold ambiguous notices for review. [Action tests](tests/test_actions.py) cover a withdrawn dividend alongside a share change. Rebuild from raw prices after corrections. Historical notice versions remain unavailable. |
| D15 | An ambiguous description can lead to an incorrect adjustment. | Keep the subject and parse its components. Hold simultaneous share changes across notices for review. An independent cash dividend can coexist. A price jump alone cannot establish an action. |
| D16 | Multiple adjustment conventions can lead to double adjustment. | Start from verified raw bars, reject adjusted inputs and stale audit snapshots, and check the serialized results against source terms and prices. |

## Selection, comparison and publication

| ID | Risk | Handling and limits |
| --- | --- | --- |
| D17 | Using later information can introduce survivorship or look-ahead bias. | The [as-of interface](README.md#simulation-inputs) blocks lookbacks crossing unconfirmed share changes. [Adjustment tests](tests/test_adjustments.py) vary next-session evidence and announcement dates. Notice publication times and availability of the November snapshot before evaluation remain unverified. [Universe tests](tests/test_universe.py) check the snapshot warning. Never replace a member based on later performance or disappearance. |
| D19 | A second source may disagree with NSE. | [The comparison](README.md#read-an-nse-zip-and-compare-sources) checks both directions, separates identity conflicts and reports exact differences in six raw EQ fields. See the [three original reports](FINDINGS.md#comparing-the-two-formats). Broader sampling and independent review remain open. |
| D25 | An interrupted build could leave inconsistent prices and metadata. | Publish the verified prices and manifest in one directory rename. Install the local CSV only from a complete snapshot. Reject conflicts and mismatched versions on load. Rerun to recover a missing copy. |

[Dataset tests](tests/test_dataset.py) cover D01–D03, D05, D08–D10,
D12, D16–D18, D20, D21 and D25. Opening queries use the previous
session's close. The engine must still check today's schedule and decide
how to handle positions, trade execution and unavailable valuations.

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
fixes and retests in [VALIDATION.md](../VALIDATION.md). One teammate approval is required. Changes after
review need a fresh check before merging into `main`.
