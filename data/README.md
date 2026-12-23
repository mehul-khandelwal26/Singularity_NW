# NSE cash-market Bhavcopies

The downloader keeps original daily ZIPs and tracks which trading sessions
have a usable report. The default window covers 60 expected sessions ending
30 November 2021. Stock selection, price adjustments and the final
`prices.csv` are separate, planned steps.

## Setup and offline tests

Use Python 3.11 or later. Run these PowerShell commands from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r data/requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest --collect-only -q data/tests
.\.venv\Scripts\python.exe -m pytest -q data/tests
```

Installation may require PyPI access. The tests use synthetic ZIPs, temporary
caches and simulated HTTP responses. Windows installs tzdata for Asia/Kolkata.
Other systems need the IANA time zone database or tzdata.

## Plan, import and verify

```powershell
.\.venv\Scripts\python.exe -m data.download --plan --end 2021-11-30 --sessions 60
.\.venv\Scripts\python.exe -m data.download --import-dir data/raw/inbox --end 2021-11-30 --sessions 60
.\.venv\Scripts\python.exe -m data.download --verify-only
```

1. Check the plan. It lists calendar dates and counts expected sessions without opening the cache.
2. Put permitted final ZIPs directly in `data/raw/inbox/` under their original names. Import copies them into the cache after validation. Repeat the import to fill gaps. A missing report never shifts the window.
3. Verify the cache. This records events and can move damaged copies to quarantine. Use `--date 2021-11-30` with a mode to check one date.

The summary compares usable reports with expected sessions. Exit code 0 means
the plan printed or all requested sessions passed. Code 1 means incomplete
coverage. Code 2 indicates an invalid request, notice conflict, lock or
storage error. Only `--plan` accepts a range with no trading sessions.

## Calendar

The [2021 NSE cash-market circular](https://nsearchives.nseindia.com/content/circulars/CMTR46623.pdf)
gives a provisional window from 2 September through 30 November 2021.
We exclude weekends, 10 September, 15 October, 5 November and 19 November.
Muhurat trading on 4 November counts as a session. Later notices and
actual reports still need reconciliation.

Outside the pilot, supply a reviewed CSV with columns `date,session,source`.
Include every calendar day in the requested range, using ISO dates,
`regular`, `special` or `closed`, and the supporting exchange notice.
Mark live weekend sessions as special and exclude mock trading. The loader
checks gaps and duplicates. Review the evidence separately.

For the full project window use `--start 2020-12-19 --end 2026-12-18` with
`--calendar PATH`. The six-year calendar is not bundled. With a custom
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
symbols catches small files but cannot prove completeness. We still need
permitted originals to confirm filenames, columns, coverage, traded-value
units, zero-volume observations, non-EQ blanks and historical exceptions.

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
After confirming the
correction, use `--date YYYY-MM-DD --accept-revision SHA256 --evidence URL`.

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

Codex assisted with the downloader, automated tests and documentation.
