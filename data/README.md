# Historical NSE equity data

We need 60 trading sessions to measure liquidity before choosing our 60
stocks. Those are separate counts. The selection window runs from
2 September through 30 November 2021. We have two original ZIPs in that
window. TejHQ has EQ records for all 60 dates in our current plan.

## Why we changed sources

We started with one official Bhavcopy per trading day. That gave us the
original prices, quantities, traded values and security identifiers. We
could validate files locally, but we couldn't reliably retrieve them
from Python. The 30 November 2021 report made the difference easy to test.

| Where we tried it | What happened |
| --- | --- |
| Our Windows laptop, using the browser | The [original ZIP](https://nsearchives.nseindia.com/content/historical/EQUITIES/2021/NOV/cm30NOV2021bhav.csv.zip) downloaded immediately. |
| Same laptop, Python Requests | DNS, TCP and TLS checks passed. HEAD timed out at 15 and 30 seconds. GET timed out after 30 seconds waiting for the HTTP status line. |
| Codex cloud, Python GET | The Envoy gateway returned HTTP 503 with a connection reset before upstream headers. |

The local timeout gave us no HTTP status. The cloud 503 came from the
gateway. Neither result establishes that NSE blocked us. In a separate
local server test we returned a 503 followed by the original ZIP. The
downloader retried, verified the bytes and reused the cached copy.

We chose the [TejHQ yearly NSE files](https://huggingface.co/datasets/tejhq/indian-markets/tree/main/nse)
for the historical series. Each file contains unadjusted prices, volume
and turnover for EQ, BE and BZ. Some other series in the original ZIPs
are absent. We only select EQ observations, so a missing row alone
cannot tell us why a security stopped appearing.

## Exploratory comparison on 24 December 2026

We checked the original ZIPs downloaded in our browser against the
2021 and 2024 TejHQ files retrieved for this comparison. The figures below
come from the initial exploratory analysis, before we added `data.compare`.

| Session | NSE format | All NSE rows | NSE EQ | TejHQ EQ | Unmatched EQ rows | Different values |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 4 Nov 2021, Muhurat | Legacy | 2,017 | 1,668 | 1,668 | 0 | 0 |
| 30 Nov 2021, selection cutoff | Legacy | 2,140 | 1,675 | 1,675 | 0 | 0 |
| 8 Jul 2024, format change | UDiFF | 2,815 | 1,909 | 1,909 | 0 | 0 |

All 31,512 values across 5,252 matched rows agreed exactly. The exploratory
analysis also checked that turnover divided by volume fell between the day's
low and high. That extra check is outside the six-field comparison below.

TejHQ derives these prices from exchange reports. This comparison checks
that the sampled data survived conversion. The remaining 58 selection
dates have yet to be compared with originals. The 2024 sample tests the
format change and falls outside the selection window.

## Coverage and remaining work

The 2021 file contained 97,043 EQ observations across the 60 planned
sessions. Across the seven yearly files retrieved on 24 December 2026,
we counted 2,796,382 EQ observations on 1,453 distinct dates within the
project window. We found no duplicate symbol or ISIN within an EQ session.
The earliest observation was 21 December 2020 and the latest was
30 October 2026. The pinned revision below covers the same dates. Provider files can change. We did not
record a pinned provider revision for this comparison.

Later that day we downloaded the seven unadjusted NSE files for 2020–2026
from [TejHQ revision `376e581bdbc05aa7705e3724d6f83d112f3adce3`](https://huggingface.co/datasets/tejhq/indian-markets/tree/376e581bdbc05aa7705e3724d6f83d112f3adce3/nse).
All seven matched the published sizes and SHA-256 checksums. Read-only
inspection reproduced the selection and project window counts above.
The 2026 file still ends on 30 October.

We keep the files in `data/raw/tejhq/` and their URLs, revision, retrieval
times, coverage and checksums in `source_manifest.json` there. This lets
us repeat processing without downloading or changing the inputs.
Only an original ZIP can count toward verified coverage in SQLite.

See [data usage](../DATA_LICENSE.md) before obtaining or sharing data.

## Common raw observations

[`Observation`](observations.py) is an immutable named tuple. We can read
one row at a time and keep decimal values from CSV and doubles from Parquet
at their original precision. The fields are ordered as follows.

| Fields | Meaning |
|---|---|
| `date` | Actual trading day as a Python date |
| `ticker`, `series`, `isin` | Exchange symbol, trading series and security identifier as reported that day |
| `open`, `high`, `low`, `close` | Unadjusted prices in INR, using the official close |
| `volume` | Whole units traded |
| `turnover` | Total traded value in INR |
| `source` | `NSE` or `TejHQ` |

Pass rows to `validate_observations` in trading date order within each
source. Include all batches for a day in the same call. The validator
keeps one day of identities per source and stops at the first error.
It rejects dates going backwards because the earlier day's duplicate
checks have already been cleared.

The stream and ZIP reader check ticker and series and flag unexpected
EQ capitalization. For EQ they check ISIN structure and check digit,
unique tickers and one ticker per ISIN per source and day. The same
observation from both sources remains available for comparison. All six
financial values must be present and finite. Prices must be positive,
with open and close inside the inclusive low–high range. Volume must be
whole and nonnegative. Turnover must be nonnegative. Zero volume is allowed.

Both the TejHQ and NSE readers produce these observations. The planned
`prices.csv` contains only eligible EQ rows with
`date,ticker,open,high,low,close,volume`. We keep identity, turnover and
source for selection and audit outside that export.

## Setup and offline tests

Use Python 3.11 or later. Run these PowerShell commands from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r data/requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest --collect-only -q data/tests
.\.venv\Scripts\python.exe -m pytest -q data/tests
```

Installation may require PyPI access. Tests use synthetic ZIP and Parquet
files, temporary caches and simulated HTTP responses. Windows installs tzdata for Asia/Kolkata.
Other systems need the IANA time zone database or tzdata.

## Read local TejHQ Parquet files

The requirements command above installs PyArrow 27. Use the unadjusted
files from the pinned revision. Keep the acquisition manifest alongside
them, with one file for each year the requested dates touch.

```text
data/raw/tejhq/
    source_manifest.json
    nse_2020.parquet
    nse_2021.parquet
    ...
    nse_2026.parquet
```

Run the selection window first, then check the project range. Both
endpoints are inclusive.

```powershell
.\.venv\Scripts\python.exe -m data.tejhq --start 2021-09-02 --end 2021-11-30
.\.venv\Scripts\python.exe -m data.tejhq --start 2020-12-19 --end 2026-12-18
```

For each requested year the reader checks the filename, provider, dataset,
revision, byte count and SHA-256 against the local acquisition record.
It checks the required column types and that all trading dates belong
to the file year. It reads only the ten source columns in the common
schema, maps `symbol` to `ticker`, uses `close` for the official close
and adds `source="TejHQ"`. It leaves the raw files and both manifests alone.

Dates restart within each file. We sort the selected rows for one year
in Arrow before passing batches of up to 8,192 rows through the shared
checks. A duplicate can span batches. In Python, iterate over
`data.tejhq.read_observations(start, end)` with two `datetime.date`
values. Pass `eq_only=True` to receive EQ rows after validation.
Consume the whole iterator before accepting a result. A later row or
file can still fail. Row numbers refer to the date-sorted selection
within the file.

The CLI stops at the first import or validation failure with exit code 1.
Exit code 0 means the available rows passed, even for an empty interval.
The CLI compares each requested date with [the NSE calendar](nse_calendar.csv).
A session needs at least one EQ row to count as matched. A BE-only or BZ-only
session appears under missing EQ. Any series on a closed day is unexpected.
Dates after the pinned revision’s 30 October 2026 cutoff appear separately
when no rows are available. Update the cutoff when changing revisions.
Calendar errors stop the import. Date discrepancies appear in the summary
and leave the exit code unchanged. This check cannot detect a missing
individual stock on a day when other EQ stocks traded.

On the pinned files, the pilot matched all 60 planned dates with
97,043 EQ, 11,171 BE and 2,015 BZ rows. The project range returned
3,144,272 rows across 1,453 dates, including 2,796,382 EQ rows.
All 1,453 sessions through 30 October 2026 matched. No rows fell on
closed days. The remaining 34 sessions run from 2 November through
18 December, including Muhurat trading on Sunday 8 November.

## Read an NSE ZIP and compare sources

For one original report, pass its path and expected trading day to the
[NSE reader](bhavcopy/reader.py). It checks the whole ZIP before returning
the report and the day's rows. No CSV is extracted to disk.

```python
from datetime import date
from pathlib import Path
from data.bhavcopy.reader import read_observations

path = Path("data/raw/inbox/cm30NOV2021bhav.csv.zip")
report, equities = read_observations(path, date(2021, 11, 30), eq_only=True)
```

Omit `eq_only=True` to include other series. Their financial fields are
outside the EQ checks. Blank or unparseable amounts and non-integral
quantities become `None` in those rows. The original ZIP stays intact.

Run [the comparison](compare.py) for one day or repeat `--date`. Each
requested TejHQ year is verified and read once. Only the selected dates
go through financial validation.

```powershell
.\.venv\Scripts\python.exe -m data.compare --date 2021-11-04 --date 2021-11-30 --date 2024-07-08
.\.venv\Scripts\python.exe -m data.compare --date 2024-07-08 --archive data/raw/inbox/BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv.zip
```

The command reads SQLite in read-only mode and verifies the accepted
archive against its recorded SHA-256. A pending revision, unresolved
review or damaged accepted copy blocks comparison for that date. Without
an accepted version, it validates the matching inbox ZIP or a single
explicit `--archive`. Direct checks neither publish a cache entry nor
require a calendar. The downloader's calendar rules still apply to imports.

Each side must have unique EQ tickers and ISINs for the requested date.
We match on date, historical ticker, series and ISIN. A pair sharing
only the ticker or only the ISIN is an identity conflict. We count each
such pair once and exclude its rows from the NSE-only and TejHQ-only
counts. Those two counts cover rows with no counterpart on the other side.

For exact matches we compare open, high, low, official close, volume and
turnover in INR. Volume uses integer equality. We compare NSE decimals
with `Decimal(str(value))` for TejHQ doubles, using the shortest decimal
text that round-trips to the stored double. We apply no rounding or
tolerance. Differences show both values and NSE minus TejHQ. The command
never chooses a replacement.

Exit code 0 means every requested date matched. Code 1 means a discrepancy
or no matches. Code 2 means an input was unavailable, invalid or under
review. Counts from completed dates can still appear after an input failure.

The command reproduced the exploratory table using the two accepted
November ZIPs and the July inbox ZIP against the pinned files. It checked
10,008, 10,050 and 11,454 values respectively. All 5,252 EQ identities
matched with zero missing rows, identity conflicts or financial differences.
These results cover just the three samples.

## Plan, import and verify NSE ZIPs

```powershell
.\.venv\Scripts\python.exe -m data.download --plan --end 2021-11-30 --sessions 60
.\.venv\Scripts\python.exe -m data.download --import-dir data/raw/inbox --end 2021-11-30 --sessions 60
.\.venv\Scripts\python.exe -m data.download --verify-only
```

1. Check the plan. It lists calendar dates and counts expected sessions without opening the cache.
2. Put permitted final ZIPs directly in `data/raw/inbox/` under their original names. Import copies them into the cache after validation. Repeat the import to fill gaps. A missing report never shifts the window.
3. Verify the cache. This records events and can move damaged copies to quarantine. Use `--date 2021-11-30` with a mode to check one date.

With just the two November ZIPs in an empty pilot cache, expect 2/60 verified
and 58 missing. A second run reports two cache hits. This is expected even
when the separate Parquet analysis covers all 60 dates.

The summary compares usable reports with expected sessions. Exit code 0 means
the plan printed or all requested sessions passed. Code 1 means incomplete
coverage. Code 2 indicates an invalid request, notice conflict, lock or
storage error. Only `--plan` accepts a range with no trading sessions.

## Calendar

The [2021 NSE cash-market circular](https://nsearchives.nseindia.com/content/circulars/CMTR46623.pdf)
gives a provisional window from 2 September through 30 November 2021.
We exclude weekends, 10 September, 15 October, 5 November and 19 November.
Muhurat trading on 4 November counts as a session. All 60 sessions appear in the pinned files.

For downloader plans outside the pilot, supply a CSV with columns `date,session,source`.
Include every calendar day in the requested range, using ISO dates,
`regular`, `special` or `closed`, and the supporting exchange notice.
Mark live weekend sessions as special and exclude mock trading. The loader
checks gaps and duplicates. Review the evidence separately.

For the full project window use `--start 2020-12-19 --end 2026-12-18` with
`--calendar data/nse_calendar.csv`. The TejHQ CLI uses this file by default. With a custom
calendar and `--sessions`, give a start date that covers the lookback.
Without one the loader requires coverage from 19 December 2020.

## Report checks

[NSE reports](https://www.nseindia.com/all-reports) lists 8 July 2024 as
the switch to CM-UDiFF Common Bhavcopy Final. We expect one CSV named
after the ZIP without its final `.zip` suffix. Each file has a 32 MiB limit.

| Format | Example ZIP | Date | Close, volume and traded value |
| --- | --- | --- | --- |
| Legacy | `cm30NOV2021bhav.csv.zip` | DD-MMM-YYYY | `CLOSE`, `TOTTRDQTY`, `TOTTRDVAL` |
| UDiFF | `BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv.zip` | YYYY-MM-DD | `ClsPric`, `TtlTradgVol`, `TtlTrfVal` |

Headers determine the format. See [validator.py](bhavcopy/validator.py)
for required fields. We check the trading date, symbol and series on each
data row. For EQ rows we check OHLC bounds, volume, turnover, unique symbols
and [ISIN structure and check digits](https://committee.iso.org/sites/tc68/home/articles/content-left-area/articles/what-is-isin.html).
A valid check digit cannot establish issuance or historical identity.
Other series stay in the original ZIP. Reading the entire CSV checks its CRC.

Validation stops at the first failure. A row error can therefore surface
before a format mismatch. The provisional floor of 1,000 distinct EQ
symbols catches small files but cannot prove completeness. The three originals
passed these checks. Historical exceptions, including zero-volume rows
and blank fields outside EQ, still need investigation if encountered.

## Cache and review

One writer holds the cache lock. We move validated ZIPs into
`data/raw/bhavcopy/YYYY/MM/<sha256>/` before updating `data/raw/manifest.sqlite3`.
On Windows the cache uses extended paths for long filenames. After a crash
the next run isolates leftover parts and ignores unindexed files until reimport.

In SQLite, `events` records attempts and findings, `versions` lists stored
files, `accepted` points to the current checksum and `pending` identifies
a proposed replacement. Reuse requires fresh validation and a SHA-256 match.
Check event details and `data/raw/quarantine/` when investigating a failure.
An unchanged archive flagged by a newer rule stays in place.

| Status | What to check |
| --- | --- |
| `SCHEMA_REVIEW` | The headers disagree with the expected format for that date. Check for an official republication. |
| `SERIES_REVIEW` | An EQ label has unexpected capitalization. Check the original series before using the report. |
| `IDENTITY_REVIEW` | An EQ ISIN is missing, malformed or shared by two tickers on the same day. Repeated EQ symbols give `ROW_ERROR`. |
| `REVISION_PENDING` | Compare both archives and the exchange correction. A repacked ZIP can also change the hash. |

These statuses leave the session out of verified coverage. Check exchange
corrections manually. Add `--refresh` to an import to submit a replacement.
If the old report needs review or is damaged, verification shows the pending
correction and keeps the original finding in the event history. Reimporting
the original can restore damaged bytes without approving the correction.
After confirming the correction, use `--date YYYY-MM-DD --accept-revision SHA256 --evidence URL`.

For a documented publication delay use `--date YYYY-MM-DD --pending-notice URL`.
Before first acceptance this records `PENDING_PUBLICATION` and returns 1.
After acceptance it records `NOTICE_CONFLICT` and returns 2, even if the
copy is missing or damaged. The operator checks publication and revision
evidence. Retry the import when the final report is available.

## Source access

[NSE terms](https://www.nseindia.com/nse-terms-of-use) prohibit systematic
or automated website collection. Use permitted offline imports. The
`--authorized-download` mode requires separate NSE rights for automated
archive access. We have not established those rights.

HTTP requests use 10-second connect and 30-second read timeouts and at
most three attempts per date. The next request waits for the longer of
the usual delay (at least two seconds) and the remaining Retry-After time,
even across dates. Malformed or combined values, waits over 30 seconds,
redirects, access challenges and rate limits suspend retrieval. Deadlines
last for one run. Check server instructions before restarting. A 404
alone cannot establish closure or a publication delay.

Git ignores `data/raw/`, `data/prices.csv` and `data/universe.csv`.
Keep original reports and local paths private. See [edge cases](EDGE_CASES.md)
for remaining work and [the validation log](../VALIDATION.md) for independent checks.

Codex assisted with the downloader, readers, validation, comparison, tests and documentation.

## November 2021 index snapshot

Keep the original monthly ZIP under `data/raw/`. From the repository root,
install the updated requirements and run the audit.

```powershell
.\.venv\Scripts\python.exe -m pip install -r data/requirements.txt
.\.venv\Scripts\python.exe -m data.constituents data/raw/indices_dataNov2021.zip
```

The reader checks the three PDF hashes, page headings and member counts
before comparing the 500 historical tickers with TejHQ. The column positions
are specific to these November reports. A replacement needs a layout review.

Open `data/processed/constituents_20211130.csv` locally. The close and
index cap come from the PDF. The cutoff ISIN comes from the matching
30 November ticker in TejHQ. All 500 closing prices matched. A price
match alone cannot establish continuity across a rename or split.

The EQ, BE, BZ and absent counts add up to 60 for each snapshot ticker.
An absent day means no row under that spelling. An unexpected series for
a constituent stops the audit before it replaces the previous CSV.

`full_eq` means the ticker traded in EQ on all 60 sessions. Of the 479
tickers with full EQ coverage, CESC, IRCTC and KPRMILL each had two ISINs.
The other 476 have no detected identity flags. These are coverage counts,
not an eligibility decision.

`identity_review` flags multiple ISINs, an ISIN shared with another ticker
or a missing cutoff observation. The `review` column also records price
mismatches. AFFLE had two ISINs and six BE sessions. ANGELONE appeared on
13 dates and shared an ISIN with ANGELBRKG on the other 47. Those 47
dates stay absent for ANGELONE.

`identity_periods` contains a JSON list of observed ticker and ISIN pairs.
Each entry gives the first and last dates and session count for a run of
consecutive planned sessions. A gap starts a new run. Dates under another
ticker are evidence for review and never contribute to coverage.

The snapshot date is 30 November. The PDFs record creation on 1 December.
We have no publication timestamp proving availability before evaluation.
The fixed cohort assumes the snapshot was available before evaluation.

## Check identity changes in the November snapshot

Run the identity check from the repository root with the same ZIP and
verified 2021 TejHQ file used for the constituent audit.

```powershell
.\.venv\Scripts\python.exe -m data.identity data/raw/indices_dataNov2021.zip
```

The original audit still counts exact tickers. The separate report at
`data/processed/identity_20211130.csv` compares those counts with linked
histories. NSE circular CML/50211 changed ANGELBRKG to ANGELONE on
11 November 2021. Both tickers carry INE732I01013. The first 47 sessions
and the last 13 therefore belong to one history. The original observations
keep their date, ticker, series, ISIN and amounts.

The [identity reader](identity.py) uses the same change records to find
predecessor tickers and check approval. A rename needs explicit approval,
the same ISIN, matching effective and observed dates, and no other alias
or audit issue. Overlaps, gaps in a configured transition or a different
identity on either side stop the run.

For AFFLE, CESC, IRCTC and KPRMILL the split took effect one trading
session before TejHQ first showed the new ISIN. The source links document
the events. The raw rows establish the observed identity dates. The
[CESC exchange notice](https://www.msei.in/SX-Content/Circulars/2021/September/Circular-10876.pdf)
pairs INE486A01013 and INE486A01021. It specifies 20 September for the
change and says the new ISIN applies to trades from the 17 September
ex-date. TejHQ still shows the old ISIN on 17 September. The linked
history preserves that row and uses the new ISIN from 20 September.
The team accepted the three other links using [combined evidence](#split-evidence).
The next-session check uses trading days and applies only to these four
events. The KPRMILL ex-date still uses a secondary source.

`raw_absent` counts gaps under the exact snapshot ticker. `linked_absent`
and `missing_sessions` show gaps after checking the configured candidate
rows. An unexplained gap puts the ticker under review. We don't guess a
predecessor when both ticker and ISIN differ.

`history_complete` means every planned date has a row in EQ, BE or BZ.
Check `status` separately. The pinned data has 495 unchanged histories,
one verified rename and four accepted splits. A zero series count means
a resolved history had no rows in that series.

This check covers only 2 September through 30 November 2021. It makes
no price adjustments or eligibility decisions. The report does not
establish when the index snapshot was published.

## Median daily traded value

From the repository root, run the following after verifying the 2021 file.

```powershell
.\.venv\Scripts\python.exe -m data.liquidity data/raw/indices_dataNov2021.zip
```

The command repeats the identity checks in memory. It writes one row per
snapshot ticker to `data/processed/liquidity_20211130.csv`. The median uses
unadjusted daily EQ turnover in rupees from 2 September through 30 November.
For an even count we average the middle two values. An observed zero counts.
BE and BZ days do not contribute. We never fill a missing day with zero.

Review cases have blank counts and medians. A resolved ticker with no EQ
days has a count of zero and a blank median. The calculation rejects
duplicate, missing or unexpected dates in a resolved history.

The pinned snapshot yielded 499 medians across 500 resolved histories.
JSWENERGY had 60 BE days. The counts with at least 60, 57 and 54 EQ
sessions were 480, 480 and 485 respectively. These are comparisons only.
This step does not rank stocks or freeze the universe.

## Preview the 60 stocks

Run this from the project root with the November archive and pinned 2021 Parquet file.

```powershell
.\.venv\Scripts\python.exe -m data.selection data/raw/indices_dataNov2021.zip
```

The command repeats the identity and liquidity checks. Open
`data/processed/selection_preview_20211130.csv` and filter on `selected=True`.
The file keeps all 500 candidates so a decision can be traced back to the
snapshot, industry, coverage and ranks. It does not update `data/universe.csv`.

Rank each index by descending weight before checking eligibility. Split
the ranking into five equal groups. Each group has 20, 30 or 50 members
depending on the index. Require a resolved identity and EQ rows on all
60 sessions. Rank eligible members within each group by descending median
daily traded value. Both rankings break ties by higher historical index
market cap, then alphabetically by ticker.

Pick four stocks per group with at most two per industry across the whole
index. Minimise the sum of liquidity ranks so each group has the same
influence regardless of turnover scale. For equal totals, compare the
two lists sorted by descending market cap then ascending ticker. Prefer
the first better entry. The algorithm considers zero, one or two picks
from each industry and keeps the best partial selection for each combination
of group counts. It stops if the constraints cannot be met. A failed run
leaves the previous preview intact.

The preview rejects a different snapshot date or conflicting identity
and liquidity checks. In the pinned run, 480 of 500 candidates qualified.
The 20 picks per index had liquidity rank sums of 80 (NIFTY 100),
57 (Midcap 150) and 65 (Smallcap 250). These results are provisional.
The industry cap can leave gaps in the selected ranks within a group.

## Fixed universe

From the repository root run the following with the pinned TejHQ file available.

```powershell
.\.venv\Scripts\python.exe -m data.universe data/raw/indices_dataNov2021.zip
```

This recalculates the selection from the inputs and writes the 60 selected
rows to the Git-ignored `data/universe.csv`. A rerun accepts an identical
file and refuses to overwrite a different cohort. Refresh older audit
CSVs separately with the identity, liquidity and selection commands.
Keep this cohort fixed even if a stock later disappears. It excludes later
listings and stocks without full EQ history during selection.

The November reports were created on 1 December 2021. We assume they were
available by 19 December 2021, when evaluation begins. We could not verify
publication by then. This creates possible look-ahead bias. The rows retain
`publication=unverified` even though the membership is fixed.

## Split evidence

The team accepted AFFLE, IRCTC and KPRMILL using the issuer filings,
split announcements, two original November reports and six transition
archives from [Papyrus Library](https://www.papyruslibrary.org/nsedata/zips/).
The mirror copies matched TejHQ across 9,557 EQ rows on 24 and 27 September,
7 and 8 October, and 28 and 29 October 2021. Their origin was not directly
authenticated with NSE. They stay outside the accepted exchange cache.
This decision links histories only. Prices and volumes are still unadjusted.

Run the comparison with the same index ZIP, the pinned 2021 Parquet file
and the original 4 and 30 November 2021 NSE reports in the cache or inbox.

```powershell
.\.venv\Scripts\python.exe -m data.selection_review data/raw/indices_dataNov2021.zip
```

The earlier ISINs appear in these issuer records.

| Ticker | Earlier ISIN | November NSE ISIN | Earlier record |
| --- | --- | --- | --- |
| AFFLE | INE00WC01019 | INE00WC01027 | [Annual report 2019–20](https://affle.com/hubfs/annual-reports-agm-information/2019-20/Affle-Annual-Report-2019-20.pdf?hsLang=en#page=69) |
| IRCTC | INE335Y01012 | INE335Y01020 | [September 2021 governance filing](https://www.irctc.com/assets/images/CG%2030.09.2021.pdf) |
| KPRMILL | INE930H01023 | INE930H01031 | [Annual report 2020–21](https://kprmilllimited.com/file/wp-content/uploads/2021/08/Annual-Report-2021.pdf#page=40) |

The issuer records were checked manually. NSE Clearing notices identify
the old ISIN and the ex-date for [AFFLE](https://www.steelcitynettrade.com/Circulars/Early%20Pay-in%20of%20Securities%20for%20AFFLE.pdf)
and [IRCTC](https://www.steelcitynettrade.com/Circulars/Early%20Pay-in%20of%20Securities%20for%20Indian%20Railway%20Catering%20And%20Tourism%20Corporation.pdf).
For KPRMILL the [exchange record](https://www.msei.in/corporates/corporate-securities-information/corporate-update/default?symbol=KPRMILL&type=4&vmode=vm)
shows the 24 September ex-date and the [issuer results](https://bkend.kprmilllimited.com/media/documents/Q2-Financials.pdf#page=2)
confirm the 27 September record date.

The command checks the later IDs against both November NSE reports and
the observed transition dates against the pinned TejHQ rows. Both NSE
reports postdate all three splits. They cannot establish the first trading
date for each new identifier. We still lack a notice explicitly pairing
the identifiers for each split. The comparison replays the earlier decision to hold all three out.

Open `data/processed/selection_review_20211130.csv` for the differences
from the provisional selection under all eight combinations. Each scenario
keeps the original weight groups, 60 EQ session minimum and industry limit.
The comparison cannot approve a link or publish the final universe.

Each row compares its picks with the original pre-approval selection. All
eight scenarios share 58 securities. AFFLE has only 54 EQ sessions and
KPRMILL would rank 20th in its group. Only the IRCTC assumption changes
the result. IRCTC and TATACHEM enter, while INDHOTEL and SRF leave.
The fixed cohort uses the result with all three links accepted.

## Corporate action inventory

Start with the frozen local universe. Copy the NSE corporate action export
into `data/raw/` and run from the repository root.

```powershell
.\.venv\Scripts\python.exe -m data.action_sources --download --nse-csv data/raw/CF-CA-equities-15-12-2023-to-19-12-2026.csv
```

The command fetches seven yearly NSE action files and the NSE symbol history
from the same TejHQ revision as the prices. It checks sizes and SHA-256
before saving files under `data/raw/corporate_actions/`. Rerun without
`--download` for offline use. A missing CSV argument skips the comparison.
The manifest leaves retrieval time blank for existing files of unknown origin.

Inspect `data/processed/action_candidates.csv`. The inventory covers 19 December
2020 through 30 October 2026. It retains the provider's labels and original
text. A ticker match or possible alias only identifies a candidate. An ISIN
difference can reflect a corporate action or a stale identifier. Check the
security traded on the event date before applying any factor.

The CSV comparison counts duplicates and compares ticker, ex-date and
trimmed, case-insensitive purpose from 15 December 2023 through the cutoff.
It does not verify amounts, record dates, historical ownership or factors.
The two sources can share upstream data. A stock with no matching rows
still needs a coverage check. No prices or volumes change in this step.

The pinned run found 483 snapshot-ticker rows and 29 possible alias rows.
Of these 512 candidates, 147 differ from the November 2021 ISIN. The
`outside_alias_period` flag marks 19 alias events outside the symbol's
recorded dates. Keep those events for review. A false flag alone does
not establish ownership. JUSTDIAL, SWSOLAR and TV18BRDCST had no candidates.

All 248 overlapping rows matched. The comparison stops on non-EQ series
for a candidate symbol in the overlap. Nine more NSE rows for these
symbols fall after the provider cutoff and need separate review.
