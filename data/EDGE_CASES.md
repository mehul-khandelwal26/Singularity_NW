# Data Pipeline — Edge Cases and Data Quality

This document records the data-related challenges identified during the development of the Singularity project and the approach we plan to take for each of them. We will update it as we explore the historical data, implement the pipeline and discover additional issues.

**Status:** The initial design dates from 20 December 2026. Section 6 records
which downloader checks we have tested. Independent validation is pending.

## 1. Dataset scope

| Item | Current decision |
| --- | --- |
| Exchange | NSE |
| Stock universe | 60 stocks: 20 large-cap, 20 mid-cap and 20 small-cap, diversified across sectors |
| Data period | 19 December 2020 to 18 December 2026 |
| Intended evaluation period | From 19 December 2021, with the earlier year available for indicator warm-up |
| Frequency | Daily OHLCV |
| Primary sources | NSE bhavcopies, corporate-action records and trading calendar |
| Eligible series | EQ |
| Initial adjustment convention | Split- and bonus-adjusted OHLCV, not a total-return series |

The precise list of companies and the historical constituent sources are yet to be finalized. The date boundaries describe the requested calendar period, not necessarily trading sessions.

The original data files will remain unchanged. Our normalized internal data will retain the symbol, ISIN, series, trading date and source information. Raw and adjusted data will be kept separately. The final daily dataset will follow the project's seven-column contract:

`date,ticker,open,high,low,close,volume`

Dates will use ISO format, prices will be decimal values and volume will be an integer. Additional identity, eligibility, adjustment and exception information will be available separately so the contract remains unchanged.

We will record source URLs, coverage, download dates, input checksums and adjustment conventions. Downloads will respect source usage terms and rate limits; bulk raw datasets will not be committed to the public repository.

## 2. Stock availability and trading history

| ID | Potential issue | Our planned approach |
| --- | --- | --- |
| D01 | A company is listed after the start of the dataset | A stock cannot have trading data before its listing. We will use the official listing date where available, or the first observed date as a clearly identified proxy if necessary. Its data will begin with genuine eligible observations; we will not create prices for earlier dates. |
| D02 | Delisting, suspension, trading halt or extended inactivity | We will retain the stock's genuine historical data and record the relevant status and effective dates where available. A stock disappearing from the market will not be confused with a failed download or removed retrospectively from the historical universe. |
| D03 | A stock moves from EQ to BE or another series, and possibly back to EQ | Series membership will be tracked by date alongside security identity. The final dataset will contain EQ observations only, while excluded periods will remain traceable in the raw data and exception records. Both directions of a series transition will be tested. |
| D04 | Weekends, holidays, special trading sessions, unexpected market closures or HTTP 404 on an expected trading day | We will use the official exchange trading calendar rather than assuming that every weekday is a trading day. A missing observation on a closed day is expected; a missing daily file for an open session is investigated. A 404 response alone will not establish a holiday. We will record the requested date, response and available closure or publication evidence, retry expected sessions with bounded delays, and retain unresolved dates as gaps. Tests will cover a confirmed holiday, a special weekend session and a 404 on a verified trading day. |
| D05 | A particular stock is missing from an otherwise valid bhavcopy | We will investigate whether the gap is due to listing status, delisting, a different series, suspension, no trading observation, a source issue or an unresolved cause. Missing prices and volumes will not be fabricated or forward-filled. |
| D18 | Insufficient history for an indicator or unequal coverage across stocks | Indicator eligibility will depend on the actual number of eligible observations available for its lookback period, not the number of calendar days. Per-stock and per-date coverage reports will identify gaps and stocks with insufficient history. |
| D21 | Missing observations affecting future backtesting | Eligibility and missing-data reasons will be available to the backtesting engine through separate metadata. The engine will need an explicit policy for valuation and execution during unavailable, illiquid or excluded sessions. An absent EQ observation does not imply that an order could have executed at the previous closing price. |

## 3. Downloading, identity and data quality

| ID | Potential issue | Our planned approach |
| --- | --- | --- |
| D06 | Missing, corrupt, incomplete or incorrect daily files | We will verify archive readability, CSV structure, trading date, source and basic coverage. The actual trading date in the report body must match the requested session throughout the file. A successful HTTP response may contain an HTML error page, an access challenge or invalid CSV; status codes and filenames alone will not establish validity. Downloads will be written to temporary files and moved into the cache only after completion and validation, preserving any previously verified file. Failed downloads will be retried with a reasonable delay and recorded in logs. Unresolved session gaps will not be mistaken for holidays. Tests will cover wrong-date and mixed-date reports, HTTP 200 with HTML or invalid CSV, truncated archives, interrupted transfers and successful retries. |
| D07 | Old and new bhavcopy formats, or later schema changes | Separate header-based mappings will normalize the historical and newer bhavcopy formats, including the 2024 transition. Tests will cover both formats, date parsing, BOM, trailing columns and reordered headers. Files with missing mandatory columns or unsupported structures will be flagged rather than interpreted by guesswork. |
| D08 | Ticker rename or reuse, ISIN change or inconsistent security identity, including ambiguous company-name matching | We will maintain a dated identity mapping based on official records. ISINs are useful identifiers but may themselves change. Historical records belonging to the same security should remain connected, while unrelated securities should not be combined merely because they share a ticker. Name similarity, spelling variations and incomplete identifiers will be used to identify candidates only. Conflicting or multiple matches will be isolated pending dated evidence from official records, with the candidates and resolution recorded. Tests will cover dates around known identity changes, similar company names, conflicting identifiers and unresolved matches. |
| D09 | Duplicate rows, conflicting observations or overlapping input files | Identical duplicate records may be removed with an audit trail; conflicting records will be flagged and isolated until resolved. The final dataset will have a unique ticker/date combination, and rerunning the pipeline will not introduce duplicates. |
| D10 | Empty fields, malformed values, invalid prices, volume or dates | Mandatory values must be present and parseable. Prices must be finite and positive, volume must be a non-negative integer, units must be consistent and dates must correspond to valid trading sessions. Invalid rows will be flagged or quarantined rather than silently corrected. |
| D11 | Inconsistent OHLC values, zero volume, illiquidity or unusual price movements | The daily low must not exceed the open or close, and the high must not fall below them; low must also be no greater than high. Zero volume and unusual price changes will be flagged for review. An initial review threshold of ±20% will help identify anomalies, taking corporate actions and trading gaps into account. Genuine large price movements will not be removed solely for exceeding the threshold. |
| D20 | Incremental updates and reproducibility, including historical gaps | Verified daily files can be reused instead of downloaded again. The pipeline will support logged reprocessing and deterministic ordering. Each rerun will reconcile the full requested trading-session range against the download and validation records, including older missing or failed sessions, even when later sessions have already been processed. Recovered sessions will trigger reprocessing of affected output. Output column order, types, uniqueness, session coverage and consistency across reruns will be checked. Dataset versions, input checksums and parameters will make the results reproducible. Tests will introduce a historical gap, recover it on a later run and compare the result with a complete clean run. |
| D22 | Final daily report has not yet been published | We will distinguish an expected trading session awaiting its final report from a confirmed closure or an unresolved download failure, using available exchange publication evidence. A preliminary report will not be accepted as final. The session will remain pending and be rechecked using bounded retries and later runs. Tests will simulate a report unavailable at first, an interim report and a later valid final report, checking that coverage becomes complete only after final validation. |
| D23 | Previously verified cached file becomes corrupt or its checksum no longer matches | We will record a checksum when accepting a raw file and verify it before reuse. Files with mismatched checksums or failed integrity checks will be isolated and investigated. We will attempt recovery from the source, verify the replacement and retain the previous checksum and failure evidence. A checksum mismatch alone will not establish that NSE has revised a report. Tests will alter a cached file, simulate failed recovery and confirm that corrupt data is never used to generate output. |
| D24 | Previously downloaded NSE reports are revised | We will reconcile available source revision evidence and recheck previously accepted reports during reruns under a documented policy. If an independently retrieved and validated report differs, we will record both checksums, retrieval dates, source evidence and affected sessions. Earlier raw versions will be retained and affected normalized and adjusted outputs will be rebuilt from the accepted revision with updated dataset metadata. Unexplained differences will be investigated before adoption. Tests will simulate a corrected report and confirm version tracking, reprocessing of affected rows and consistent results when rerun. |
| D25 | Interrupted processing leaves incomplete final outputs | We will build final datasets and their associated metadata in temporary locations, verify their schema, row counts, uniqueness, coverage and consistency, and publish them as a complete validated version. A failed or interrupted run will leave the last verified version available and will not mark partial output as complete. Tests will interrupt processing before and during publication and check that readers can access a consistent verified version and that restarting produces the expected complete result. |
| D26 | Concurrent pipeline executions cause conflicting writes | We will coordinate writes to shared cache files, processing state and final outputs using locks or equivalent exclusive publication controls. Temporary files will be unique to each run. Interrupted runs will be recoverable without removing another run's active protection, and the published dataset will correspond to a single consistent set of inputs. Tests will simulate overlapping runs targeting the same session and final dataset, including one failed run, and verify that valid files, checksums, logs and final outputs remain consistent. |

## 4. Corporate actions and price adjustments

| ID | Potential issue | Our planned approach |
| --- | --- | --- |
| D12 | Stock splits and bonus issues | The event terms and ex-date will be obtained from official records. Earlier eligible OHLC values will be divided by the share factor and earlier volumes multiplied by it. Raw values will remain unchanged. We plan to manually verify a real split and test bonus issues, cumulative actions and ex-date boundaries. Any required volume-rounding convention will be documented. |
| D13 | Dividends, special dividends, rights issues, mergers, demergers, spin-offs, buybacks and complex actions | Corporate actions will be classified by type. The initial adjustment convention covers splits and bonuses, rather than a total-return series. Dividend treatment and material unresolved actions will be documented. Complex actions will require verified official terms and effective dates before an adjustment is introduced; we will not use guessed factors. |
| D14 | Duplicate, corrected, cancelled or newly discovered corporate actions | Event identity, dates and official terms will be used to detect duplicates and conflicts. Corrections will be versioned, and affected historical data will be recalculated from the original files when necessary. An event will not be applied twice. |
| D15 | Ambiguous corporate-action descriptions | Original purpose text and event dates will be preserved. Unclear cases will be reviewed manually using official notices rather than inferring an adjustment solely from a price jump. |
| D16 | Different adjustment conventions or accidental double adjustment | Each dataset will identify its price and volume basis. Comparisons will use equivalent adjustment conventions. Retaining the raw inputs and applied factors will help reproduce adjusted rows and prevent an adjustment from being applied twice. |

## 5. Bias and independent verification

| ID | Potential issue | Our planned approach |
| --- | --- | --- |
| D17 | Survivorship bias, hindsight and look-ahead bias, including historical reports published after their snapshot date | We prefer the index constituents available at the beginning of the evaluation period. If historical membership cannot be obtained, we will document the alternative source, selection date and resulting limitations. Stocks will not be selected based on later performance, and historical removals will be preserved where feasible. The selected universe and its rules will be versioned. Future constituent information or corporate actions must not be treated as information that was known on an earlier decision date. We will record the historical constituent report's snapshot date separately from its evidenced publication or availability date. If publication before the evaluation start cannot be established, the report's eligibility will remain unresolved pending evidence and a team decision. Validation will cover a report published after its snapshot, a report unavailable at the evaluation start and a report with an unknown publication date. |
| D19 | Disagreement with a secondary data source | We plan to compare at least 20 reproducibly sampled observations with an independent source, matching the security, date and adjustment convention. The comparison will record expected and actual values, tolerances, explanations for discrepancies and unresolved differences. |

## 6. Maintaining this document

The table below covers the downloader only. Tests use synthetic inputs.
Cases outside this table are still planned. No case has independent sign-off.

| Cases | Status | Tests and remaining work |
| --- | --- | --- |
| D04 | Investigating | [CLI tests](tests/test_integration.py) reject operations with no sessions except planning. [Calendar](tests/test_calendar.py) and [HTTP](tests/test_downloader.py) cover special sessions and 404s. Check later notices. |
| D06, D07 | Implemented for synthetic inputs | [HTTP tests](tests/test_downloader.py) cover retry deadlines across dates. [Archive](tests/test_validator.py) and [cache](tests/test_manifest.py) tests flag date and schema conflicts for review and preserve evidence. Verify naming, exceptions and coverage with originals. |
| D03, D08–D11 | Partial | [Archive tests](tests/test_validator.py) exercise non-EQ retention, EQ check digits, same-day symbol and ISIN conflicts and numeric checks. Dated identity, transitions, duplicate resolution and anomaly reporting remain open. |
| D20 | Implemented for raw reports | [Integration tests](tests/test_integration.py) compare recovered and clean runs. Rebuilding derived outputs remains planned. |
| D22 | Investigating | [Integration tests](tests/test_integration.py) cover a delay before acceptance and conflicting notices after acceptance, including missing and damaged copies. Conflicts retain the notice and accepted checksum. Publication and finality still need source verification. |
| D23, D26 | Implemented for raw reports | [Cache tests](tests/test_manifest.py) cover corruption, recovery and overlapping lock attempts. Test separate processes and final output publication later. |
| D24 | Investigating | [Cache tests](tests/test_manifest.py) retain both versions and require evidence to accept a change. Checking revision notices is manual. |

A case can progress through the following statuses:

- **Planned** — identified, with a proposed approach.
- **Investigating** — being examined using actual data and source evidence.
- **Implemented** — handling is in place and has developer tests.
- **Independently validated** — a teammate has reviewed the implementation and reproduced the relevant results.
- **Known limitation** — the current pipeline does not fully handle the case; its impact and reason are documented.

As new issues arise, we will record their ID, affected stock and date where applicable, source evidence, impact, handling decision, current status and relevant tests. Test fixtures may be real observations or clearly labelled synthetic cases. The expected output, actual outcome and conditions for failure will be recorded as appropriate.

The pipeline will produce coverage and row-count reports, gap classifications, adjustment factors, data-quality flags and source metadata. Significant unresolved issues will be investigated before affected output is relied upon. Raw evidence and exception logs will be retained; rows will not be silently modified or deleted.

## 7. Validation and review

Development and meaningful commits will take place on the `data/pipeline` branch. We will add regression tests as individual parts of the pipeline are implemented and keep documentation current.

When the pipeline is ready for review, a teammate will independently validate it. The actual commands, commit or dataset version, expected and observed results, pass/fail status, limitations, reviewer identity and date will be recorded in the root `VALIDATION.md`. Any issues discovered during review will be fixed and rechecked before approval and merging into `main`.

The purpose of this document is to make our data-handling decisions transparent and reproducible, rather than to claim that every possible data problem has already been identified or resolved.
