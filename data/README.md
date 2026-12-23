# NSE cash-market data pipeline

We are collecting daily cash-market reports for 19 December 2020 through
18 December 2026. Our first target is the 60 sessions ending 30 November 2021.

## Setup

Use Python 3.11 or newer. Run these PowerShell commands from the repository
root. Calling the virtual environment's Python directly avoids activation.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r data/requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

Installation may require access to PyPI. The requirements include pytest
for testing, requests for HTTP downloads and filelock for
cache coordination. Windows also installs tzdata for the Asia/Kolkata
time zone. Other systems need an IANA time zone database or the tzdata package.

## Offline tests

```powershell
.\.venv\Scripts\python.exe -m pytest --collect-only -q data/tests
.\.venv\Scripts\python.exe -m pytest -q data/tests
```

The two tests in `data/tests/test_setup.py` check that Python
imports this checkout's `data.bhavcopy` package and can load the exchange
time zone. Neither test contacts NSE or requires market data. Add future
offline tests under `data/tests/` using filenames matching `test_*.py`.

Git ignores the local `.venv/`, Python and pytest caches, and `data/raw/`.
Reserve `data/raw/` for original reports and generated download records.
See [EDGE_CASES.md](EDGE_CASES.md) for planned data-quality checks.

## Report names

[NSE reports](https://www.nseindia.com/all-reports) lists 8 July 2024 as
the switch to CM-UDiFF Common Bhavcopy Final. We expect legacy names like
`cm30NOV2021bhav.csv.zip` before then and names like
`BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv.zip` afterwards.
The URL tests check naming only. Availability and archive contents still
need checking against permitted samples. [NSE terms](https://www.nseindia.com/nse-terms-of-use)
prohibit systematic or automated website collection.

## Which dates count?

The [2021 cash-market circular](https://nsearchives.nseindia.com/content/circulars/CMTR46623.pdf)
gives us a provisional window from 2 September to 30 November. We exclude
10 September, 15 October, 5 and 19 November and weekends. We include
4 November for Muhurat trading. That gives 60 expected sessions. Later
notices and actual reports still need reconciliation. A missing report
leaves a gap in those 60 dates.

For other periods supply a reviewed CSV with `date,session,source` for
every calendar day, including closures. Use ISO dates, regular, special
or closed, and the supporting exchange notice URL. Mark live weekend
trading special. Check revised notices and exclude mock sessions.
The loader checks completeness and duplicates. Review of sources is manual.

## Checking a report

We read the single expected CSV inside the ZIP to the end so Python checks
its CRC. Both files have a 32 MiB limit. All rows must match the requested
date. Headers determine the format. The required columns are in
`bhavcopy/validator.py`. Legacy dates use DD-MMM-YYYY and UDiFF uses ISO.
We use CLOSE or ClsPric, TOTTRDQTY or TtlTradgVol and TOTTRDVAL or
TtlTrfVal. Traded-value units still need confirmation before selection.

We count all rows and check EQ identities, duplicates, OHLC bounds,
volume and turnover. We retain other series in the original ZIP. A bad EQ
row holds the whole report for review. The provisional floor of 1,000
distinct EQ symbols catches small files but cannot establish completeness.
Calibrate it against permitted samples before relying on coverage.

For each EQ row we check the [ISO 6166 ISIN](https://committee.iso.org/sites/tc68/home/articles/content-left-area/articles/what-is-isin.html)
format and check digit. We allow any two uppercase ASCII letters as the
prefix. Passing this check does not establish that the identifier was issued.
An invalid ISIN or two EQ tickers sharing one ISIN triggers IDENTITY_REVIEW.
A repeated EQ ticker still gives ROW_ERROR. These checks start afresh each day.

If the headers point to a different format than the date suggests, we
record SCHEMA_REVIEW. A reissued report could explain the difference.
Inspect the event detail and the copy in `data/raw/quarantine/` against
official evidence. Neither review status counts towards coverage.
An unchanged file accepted under older rules stays in place. Use
`--refresh` to submit a corrected version for normal revision review.
There is no automatic exception for republications.

## Requests

Only use the HTTP transport with separate permission covering automated
retrieval from the archive. We wait at least two seconds between requests,
use 10-second connect and 30-second read timeouts and try at most three
times per date. We honour Retry-After or stop the run for waits over
30 seconds. Redirects, access challenges and rate limits stop retrieval.
A 404 stays unresolved. It cannot change the calendar or prove a delay
in publication. Tests use simulated responses.

The same downloader remembers the server deadline across dates, including
after the third attempt. The next wait is the longer of the usual delay
and the time remaining. A malformed Retry-After suspends retrieval.
The deadline lives only for this run. Check server instructions before restarting.

## Local records

We keep original ZIPs in `data/raw/bhavcopy/YYYY/MM/<sha256>/`. The SQLite
manifest records requests and outcomes in events, original files in
versions and the current and proposed checksums in accepted and pending.
A cache hit requires validation and a matching SHA-256. If that fails we
isolate the file and retain its checksum. A different valid download
stays pending until someone checks the evidence. Even a repacked ZIP
can change the hash. Review before calling Cache.accept_revision with
the date, pending digest and supporting evidence.

One process holds the cache lock. We move validated files into place
before updating SQLite. After a crash, the next run isolates leftover
parts and ignores unindexed files until reimport. Do not edit the cache
or publish raw reports. Logs may contain local paths.

## Run the downloader

Start at the repository root. The first command prints dates without
touching the cache. For the second command, put original final ZIPs
obtained with permission directly in the ignored folder `data/raw/inbox`.
Keep the original filenames. We never change the files in the inbox.

```powershell
.\.venv\Scripts\python.exe -m data.download --plan --end 2021-11-30 --sessions 60
.\.venv\Scripts\python.exe -m data.download --import-dir data/raw/inbox --end 2021-11-30 --sessions 60
.\.venv\Scripts\python.exe -m data.download --verify-only
```

Without dates we check the pilot window. Use `--date 2021-11-30` for
one day. For the full period, use `--start 2020-12-19 --end 2026-12-18`
with `--calendar PATH`. We have no reviewed six-year calendar yet.
For a custom session count give a start date that covers the lookback.
When a calendar file is supplied with a count but no start, coverage
must begin on 19 December 2020.

The summary counts verified sessions against expected sessions. Exit code
0 means the plan printed or all requested sessions passed. Code 1 means
coverage is incomplete. Code 2 indicates an input, lock or storage error.
Verification records results and isolates damaged files. To recover a gap,
add the missing original and repeat the import. Dates never shift to make
up for missing files.

Check exchange corrections before reusing the cache. Use `--refresh`
with an import to compare a replacement. Inspect the pending table and
both files. Use `--date YYYY-MM-DD --accept-revision SHA256 --evidence URL`
only after confirming the correction. For an official delay, record
`--date YYYY-MM-DD --pending-notice URL` and retry the import later.
The operator checks evidence and finality. The program cannot prove
publication from filenames or a date inside the CSV.

Only `--plan` accepts a range made up entirely of closed days. Other
operations return 2. Use `--evidence` only with `--accept-revision`.
Before the first acceptance a delay notice records PENDING_PUBLICATION
and returns 1. After acceptance it records NOTICE_CONFLICT and returns 2,
even if the local copy is now missing or damaged. Check the events table
for the notice, checksum and cache findings. The accepted version remains
on record.

The separate `--authorized-download` mode requires explicit NSE rights
for automated archive access. We have not established those rights.
Use offline imports for this project. No mode runs automatically.

## What we have checked

On Windows with Python 3.14.3, 65 offline tests passed. Our synthetic
pilot went from 59 to 60 verified files after we restored one October
report. The checksums then matched a clean import. We have verified
no actual NSE ZIPs yet. See [developer checks](../VALIDATION.md).
The downloader does not select stocks or produce prices.csv.
Git ignores data/raw/, data/prices.csv and data/universe.csv.
