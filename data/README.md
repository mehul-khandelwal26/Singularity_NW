# Historical NSE equity data

The pipeline reads unadjusted daily NSE cash-market data, builds a fixed
60-stock universe and adjusts for verified splits and bonuses. Start with
the selection window (2 September to 30 November 2021 inclusive). The
project spans 19 December 2020 to 18 December 2026. TejHQ covers the first 1,453 sessions.
The last 34 use verified NSE cash-market Bhavcopies.

See [findings and evidence](FINDINGS.md) for source comparisons and
selection decisions, [edge cases](EDGE_CASES.md) for test coverage and
[data usage](../DATA_LICENSE.md) before acquiring or sharing files.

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

## Local inputs

Keep source files in `data/raw/` and generated audits in `data/processed/`.
Both directories and the universe and price exports are ignored by Git.
The offline tests need no market data.

| Input relative to `data/raw/` | Used for |
| --- | --- |
| `tejhq/nse_YYYY.parquet` and `tejhq/source_manifest.json` | One unadjusted file per requested year. The stock selection needs 2021. |
| `indices_dataNov2021.zip` | Original NIFTY 100, Midcap 150 and Smallcap 250 constituent PDFs. |
| Accepted NSE cache | All 34 original ZIPs from 2 November to 18 December 2026. Import as shown below. |
| `inbox/` | Original NSE ZIPs for 4 and 30 November 2021 and 8 July 2024, unless already in the accepted cache. |
| `CF-CA-equities-15-12-2023-to-19-12-2026.csv` | Required for the full rebuild. Optional for the standalone inventory. |
| `corporate_actions/` | Seven `actions/nse_YYYY.parquet` files, `symbol_history/nse.parquet` and `manifest.json` from [action acquisition](#corporate-action-inventory). |

Use [TejHQ revision `376e581bdbc05aa7705e3724d6f83d112f3adce3`](https://huggingface.co/datasets/tejhq/indian-markets/tree/376e581bdbc05aa7705e3724d6f83d112f3adce3/nse).
Copy `nse/year=YYYY/nse_YYYY.parquet` unchanged. The price reader expects
a local JSON object with a `files` array. Each entry needs a unique
`filename`, `provider` (`TejHQ`), `dataset_repository` (`tejhq/indian-markets`),
`revision`, integer `size_bytes` and `sha256`. Verify the size and hash
against the repository metadata at acquisition. Record the source URL,
retrieval time in UTC, date range and verification result alongside them.
The reader checks the local manifest offline.

## Rebuild the dataset

On a fresh checkout obtain the permitted inputs above. Use the original
names `cm04NOV2021bhav.csv.zip`, `cm30NOV2021bhav.csv.zip` and
`BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv.zip` in the inbox. The accepted
cache takes priority when present. No SQLite database is required for
direct inbox reads. If acquiring the action files separately, first
[freeze the universe](#fixed-universe), then run the acquisition command
once. The calendar, restriction evidence and portfolio terms ship with
the code.

Import the 34 original UDiFF ZIPs from the folder containing your
permitted downloads. Keep the exchange filenames. This creates the local
SQLite manifest and caches the original bytes under `data/raw/bhavcopy/`.
Use the reviewed calendar so the Sunday Muhurat session is included.

```powershell
.\.venv\Scripts\python.exe -m data.download --import-dir "$HOME/Downloads" --calendar data/nse_calendar.csv --start 2026-11-02 --end 2026-12-18
```

With all inputs available, run from the repository root.

```powershell
.\.venv\Scripts\python.exe -m data.pipeline
```

The [offline workflow](pipeline.py) recomputes the November selection,
checks the whole calendar and compares three NSE samples in both directions.
It verifies the action inventory, then publishes the action audit, share
adjustments, portfolio catalogue, cleaning reports and final prices in
order. It never requests a download or changes raw inputs. The separate
selection commands below are useful for inspecting intermediate rankings.

Each versioned stage under `data/processed/` has a `current.json` pointer.
The final [exporter](dataset.py) checks linked versions and file hashes,
accounts for every observation and gap, and reads the entire CSV back.
It publishes `prices.csv` and `manifest.json` together under
`data/exports/<cleaning-version>/`, then installs the same prices at
`data/prices.csv`. The manifest links the price and universe hashes to
the cleaning publication. Keep the version directories. A failed later
stage can leave newer upstream pointers. Loading refuses mixed versions.
Rerun after fixing the cause. The exporter may extend an archived raw CSV
only if the universe matches and every previous byte is preserved.
Archive conflicting local files after review before regenerating. Never replace the cohort.

### Price contract

`data/prices.csv` has one row per observed eligible EQ security-session,
including warm-up. The header is exactly
`date,ticker,open,high,low,close,volume`. Dates are ISO, tickers are the
fixed keys in `data/universe.csv`, and rows sort by date then ticker.
The four original prices are rupees per share, including official close.
Volume counts actual shares. Decimal text round-trips the provider's
floating-point values without rounding to paise. A ticker is a join key,
not proof of its historical trading name.

Join the universe's `cutoff_isin` to `security_id` and use the session date
in the [cleaning tables](#cleaning-and-warm-up). The cleaned Parquet keeps
observed symbols, ISINs, series, turnover in rupees, verified factors,
references and full-cutoff adjusted values. BE stays there. Coverage
includes days without prices. Price anomalies and gap explanations are
retrospective. Do not feed full-cutoff adjustments or audit labels into
historical decisions.

### Query a session

Load the [market interface](market.py) once per run. It verifies the local
export, dependencies and coverage. Use frozen tickers as lookup keys.
Historical bars expose the then-traded ticker and ISIN.

```python
from datetime import date
from data.market import load

market = load()
tickers = market.universe
day = date(2024, 10, 30)
start = date(2024, 9, 2)
sessions = market.sessions(start, day)
schedule = market.schedule("RELIANCE", day)
previous = market.status("RELIANCE", day, opening=True)
ready = market.ready("RELIANCE", day, 20, opening=True)
raw = market.history("RELIANCE", start, as_of=day, opening=True)
adjusted = market.history("RELIANCE", start, as_of=day, adjusted=True, opening=True)
events = market.events("RELIANCE", as_of=day, opening=True)
```

Session ranges include both endpoints. Queries default to a completed
close. For an opening decision, `opening=True` moves the information
cutoff to the preceding exchange close even after a holiday. The returned
status describes that close. Check today's `schedule` separately. Never
interpret a previous trading candidate as permission to execute today.
The first session has no preceding close. Unknown tickers, non-session
queries, unsupported lookbacks and dates outside coverage raise errors.

Use `status()["observed"]` for availability. Missing sessions produce no
bar, while broken coverage or a failed checksum stops loading. Raw history
includes every observed series. Adjusted history rebuilds EQ windows from
the original prices and can raise [PendingAdjustment](#simulation-inputs).
Check readiness before consuming a window. A gap or BE session can make
the last N returned EQ rows unsuitable for an indicator.

`events` returns cumulative confirmed share changes and disclosed
record-holder terms for that origin. Deduplicate by event ID. Consult
[portfolio events](#portfolio-events) for separate supporting securities
and calls. The research catalogue also contains cash and voluntary notices.
The fixed membership is for evaluation from 19 December 2021. Earlier
rows are warm-up only. The [publication assumption](#fixed-universe)
still applies.

### Extending coverage

The project end stays 18 December 2026. The [hybrid reader](hybrid.py)
can inspect a range independently of the published dataset. It reads
TejHQ through 30 October 2026 and accepted original NSE archives after
that date. For example, once the 18 December ZIP has been imported into
the cache, check that session with

```powershell
.\.venv\Scripts\python.exe -m data.hybrid --start 2026-12-18 --end 2026-12-18
```

In Python, consume `data.hybrid.read_observations(start, end)` fully.
It yields [raw observations](#common-raw-observations) with a source tag.
NSE amounts retain decimal precision. All series are included unless
`eq_only=True`. The reader checks the calendar and requires a cache
decision for every requested NSE session before yielding rows. It verifies
each archive and accepted checksum as it reads. Inbox files alone do
not qualify. A failed read invalidates the requested range.

The pipeline and Market use the full period. After the TejHQ cutoff,
each selected line must match the expected historical symbol and ISIN.
The rebuild holds the NSE cache writer lock through publication. Finish
imports before starting it. The action audit checks that the accepted
ZIPs still match the versions it read and records their checksums by
session. It verifies and parses the same bytes of the pinned NSE action
CSV for the remaining notices. The CSV omits ISINs, so the audit records
the trading ISIN from the ex-date archive separately. This extension
supports verified dividends and buybacks. Changed exports or other
event types need review.

If migrating these sessions to a newer TejHQ revision,
archive the current inputs and local price copy. Review the replacement
revision, recheck historical overlap and retain original acquisition
metadata. Update `REVISION` and `COVERAGE_END` in [tejhq.py](tejhq.py),
and `REVISION`, `END` and pinned file sizes and hashes in
[action_sources.py](action_sources.py) together. Regenerate both manifests
from verified inputs. Both yearly loops already cover 2026.

Recheck the calendar, action overlap, late notices, open restrictions,
identity changes and portfolio evidence. Rerun the full workflow and
compare the prior range, new sessions and changed adjustment bases.
Any change to the frozen selection needs investigation. The TejHQ CLI
reports sessions beyond provider coverage and can still exit successfully.
Use the hybrid reader to check the full period.

## Read local TejHQ Parquet files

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

The reader sorts each year's selected rows in Arrow and validates
batches of up to 8,192 rows. Row
numbers refer to the sorted selection. A duplicate can cross batches.
In Python, call `data.tejhq.read_observations(start, end)` with two
`datetime.date` values. Set `eq_only=True` to filter after validation.
Consume the iterator fully so errors in later rows or files surface.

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

See the [price contract](#price-contract) for the EQ projection.

## Reproduce the selection

Run the commands in order to inspect each decision. Each command reads
the source inputs again. The intermediate CSVs are audit outputs.

```powershell
.\.venv\Scripts\python.exe -m data.constituents data/raw/indices_dataNov2021.zip
.\.venv\Scripts\python.exe -m data.identity data/raw/indices_dataNov2021.zip
.\.venv\Scripts\python.exe -m data.liquidity data/raw/indices_dataNov2021.zip
.\.venv\Scripts\python.exe -m data.selection data/raw/indices_dataNov2021.zip
```

| Audit in `data/processed/` | Interpretation |
| --- | --- |
| `constituents_20211130.csv` | Exact snapshot spelling. PDF close, weight, industry and index cap are historical. The cutoff ISIN comes from TejHQ. |
| `identity_20211130.csv` | Compare raw and linked counts. `history_complete` includes EQ, BE and BZ. Check `status` separately. |
| `liquidity_20211130.csv` | EQ session count, observed zero-turnover days and median daily traded value (MDTV) in INR. |
| `selection_preview_20211130.csv` | All 500 candidates, ranks and reasons. Filter on `selected=True` to inspect the proposed cohort. |

### Snapshot and identity checks

The reader pins the three PDF hashes and checks page headings, member
counts and duplicate tickers. A new layout needs review. Each snapshot
ticker has counts for EQ, BE, BZ and absent sessions. An unexpected
series stops the audit. `full_eq` measures exact-ticker coverage.
`identity_review` flags multiple or shared ISINs and missing cutoff rows.
`review` also records price mismatches. `identity_periods` lists consecutive
runs by ticker and ISIN. Other spellings provide evidence only at this step.

The [identity reader](identity.py) links approved histories without editing
the observations. A rename needs the same ISIN, matching effective and
observed dates and no competing alias. For the four configured splits the
first new ISIN must appear one trading session after the ex-date. Overlaps,
gaps or conflicting identifiers in a configured transition stop the run.
`raw_absent` counts exact-ticker gaps. `linked_absent` and `missing_sessions`
describe gaps after checking possible links. Unexplained gaps require review.
Unresolved linked counts stay blank. A zero means a resolved history had
no observations in that series.

### Liquidity and ranking

Use unadjusted EQ turnover in rupees over the same 60 planned sessions.
Average the two middle values for an even sample. Include genuine zeros.
Exclude BE and BZ without filling missing days. A resolved history must
have one row per session. A history without EQ rows has a zero count and blank median.
Unresolved histories have blank counts and medians.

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

The preview rejects stale snapshot dates and conflicting identity or
coverage checks. An industry cap can leave gaps in selected ranks.
Report infeasible constraints to the team before changing them.

## Split evidence

The [approved split evidence](FINDINGS.md#split-evidence) supports identity
continuity only. To replay the original eight scenarios, supply the
4 and 30 November 2021 NSE reports in the accepted cache or inbox.

```powershell
.\.venv\Scripts\python.exe -m data.selection_review data/raw/indices_dataNov2021.zip
```

The command checks the later ISINs for AFFLE, IRCTC and KPRMILL against both reports
and checks transitions against TejHQ. It writes differences from the
pre-approval baseline to `data/processed/selection_review_20211130.csv`.
It leaves approvals and the fixed universe unchanged.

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

## Corporate action inventory

Start with the frozen local universe. The full rebuild uses the NSE
Equities corporate action CSV for 15 December 2023 through 19 December
2026. The [reviewed export](FINDINGS.md#revised-nse-corporate-action-export)
downloaded on 27 December 2026 contains 6,737 data rows. The pipeline
still ends on 18 December 2026.

Use an authorised archived copy or download the CSV from the NSE
Corporate Actions page with Equities and the dates above selected.
Save the original bytes under the filename below. The website counter
and filename alone cannot identify a particular revision.

Before rebuilding, check the file from the repository root.

```powershell
$csv = "data/raw/CF-CA-equities-15-12-2023-to-19-12-2026.csv"
Get-FileHash -Algorithm SHA256 -LiteralPath $csv
Select-String -Path data/actions.py -Pattern '^NSE_SHA256 ='
```

If the hashes differ, keep both copies separate. Compare every field
and duplicate count, then check affected symbols and historical aliases
against the frozen universe. The inventory below checks only the overlap
with TejHQ. Review later notices separately before updating the pin.
Compare the universe, prices and missing observations across two clean
rebuilds and against the previous export.

With the CSV under `data/raw/`, run the following to acquire the TejHQ
action files.

```powershell
.\.venv\Scripts\python.exe -m data.action_sources --download --nse-csv data/raw/CF-CA-equities-15-12-2023-to-19-12-2026.csv
```

The command fetches seven yearly NSE action files and the NSE symbol history
from the same TejHQ revision as the prices. It checks sizes and SHA-256
before saving files under `data/raw/corporate_actions/`. Rerun without
`--download` for offline use. A missing CSV argument skips the comparison.
The acquisition manifest (`manifest.json`) records the URL, revision, size,
SHA-256 and UTC retrieval time. For existing files with no acquisition
record, retrieval time stays blank.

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

A non-EQ candidate in the overlap or a comparison discrepancy stops
publication. Review `isin_differs` against the snapshot and
`outside_alias_period` against the recorded dates for a possible alias.
A false flag alone cannot establish historical ownership.

## Corporate actions and dated identities

With the Stage 6A inventory in place, run from the repository root.

```powershell
.\.venv\Scripts\python.exe -m data.actions
```

This offline command needs the frozen universe, calendar, seven unadjusted
price files, both TejHQ manifests, action and symbol files and the pinned
NSE action CSV. In addition to the three [comparison ZIPs](#read-an-nse-zip-and-compare-sources),
[import all 34 NSE ZIPs](#rebuild-the-dataset) for 2 November through
18 December 2026 into the accepted cache before running the audit.
It verifies the pinned files and checks the inventory against the raw actions.
The NSE export corroborates overlapping events by symbol, date and purpose
including multiplicity. Missing counterparts stop publication. Differing
reported record dates go to review.

Read `data/processed/actions/current.json` once. Its `version` names the
sibling directory containing these reports. Verify each file against the
pointer's SHA-256 values. The writer publishes the pointer atomically under
a lock after closing and checking the files. Old snapshots remain readable.

| File | Contents |
| --- | --- |
| `historical_identity_map.csv` | Inclusive runs of reviewed sessions by frozen ISIN, actual symbol, identifier, series and status. Gaps have their own rows. |
| `corporate_actions_normalized.csv` | One row per component. Key by provider file, one-based source row and component. The original subject and provider fields repeat across components. NSE reference numbers include the header. |
| `corporate_actions_review.csv` | Open issues including portfolio decisions. |
| `scheme_relationships.csv` | Supplemental merger evidence and terms. Never append successor prices to a predecessor. |
| `nse_extension.csv` | Original NSE-only action rows after the TejHQ cutoff. |
| `corporate_actions_summary.json` | Input identifiers, coverage and separate counts for candidates, components and trading days by security. |

The frozen ISIN is an internal key. The [history module](security_history.py)
checks for ticker and identifier reuse. Each confirmed session needs
one unambiguous trading row with the expected dated symbol and ISIN.
Through 30 October 2026, exactly one TejHQ symbol-history interval must
also match. For later sessions the original NSE Bhavcopy supplies the
trading identity. A missing provider interval is allowed, but conflicting
or overlapping intervals still require review. A gap stays empty.

[Ownership checks](action_verification.py) use the trading line,
historical identifiers and issuer evidence. Later spellings
are retrospective labels. Do not expose the frozen list before evaluation,
use these reports as announcement signals or trade on later confirmations.
The phase column splits warm-up at the start and end of selection.

[Parsing](action_terms.py) separates meetings, dividend subtypes and other
actions before checking provider labels, cash totals, ratios and face values.
Amounts are INR per share. For splits the factor is old face value divided
by new face value. For bonuses it is one plus new shares per existing share.
Only rows with `eligible=True` can supply a share factor.
Require an open ex-date, resolved identity, consistent terms and adjacent
EQ evidence. A factor times ex-close divided by previous close outside
0.75 to 1.25 triggers review. This tolerance is a diagnostic choice.
Dates never shift. Blank dates mean unknown or inapplicable.

For identical split or bonus notices, the earliest dated copy takes
priority. Source ID breaks ties. An undated copy cannot move a known
announcement earlier. The next-session confirmation is still required.
Conflicting same-day terms, revisions and cancellations require review.
An identifiable cancellation affects its own event family. A withdrawn
dividend leaves a separate bonus intact. An unclear cancellation holds
the day's events for review.
Exact repeated terms are retained and excluded from repeat application.
Cash dividends, meetings and buybacks produce no price factor. Rights
and distributions require portfolio decisions. See [material events](FINDINGS.md#portfolio-events).

## Share adjustments

Run offline with the same inputs and environment as the action audit.

```powershell
.\.venv\Scripts\python.exe -m data.actions
.\.venv\Scripts\python.exe -m data.adjustments --cutoff 2026-12-18
```

The inclusive cutoff defaults to the last covered date. Earlier dates
must include at least one session. Later dates require new verified source
coverage. The command rebuilds the audit in isolation and compares the
version and all report hashes with the published copy. A mismatch stops
publication. Investigate the inputs before regenerating the audit.

For observation date D and basis B, multiply each verified share factor
whose ex-date E satisfies `D < E <= B`. An empty product is one. Divide
raw OHLC by that product and multiply raw volume by it. Turnover stays in
rupees. A consolidation can have a factor below one. Two changes to share
count on the same day require review even across separate notices.

[ShareBasis](share_basis.py) uses exact fractions and cumulative products.
It converts prices from the source float's decimal text, uses 60 digits
of working precision and rounds once to 18 decimal places, ties to even.
Volumes and factors are fractions, stored as integer or numerator/denominator
strings. These volumes measure trading activity in comparable units.
Fractional entitlements and their settlement remain portfolio decisions.

### Simulation inputs

Load once and request the lookback again at each simulated close.

```python
from datetime import date
from data.adjustments import load_history

book = load_history()
security = "INE335Y01020"  # frozen key for IRCTC
today = date(2022, 1, 3)
bars = book.history(security, start=date(2021, 10, 1), as_of=today)
factor = book.factor(security, date(2021, 10, 27), as_of=today)
```

Use these EQ bars for indicators and absolute price rules. For an opening
decision use the last completed close. History stops at the requested
date and exposes the trading ticker and ISIN. Keep the frozen key internal
and the cohort out of signals before evaluation.

The ex-date sets the share units. The following trading close supplies
the last price and identity evidence required by the audit. The simulation
can use the factor only after both confirmation and disclosure. A date-only
notice becomes usable on the following calendar day, including when it
introduces a conflict. Opening queries still use the previous close.
Before a recorded late announcement, simulation returns the same history
and readiness as if that notice were absent. Once disclosed, an unconfirmed
change blocks lookbacks crossing the ex-date with `PendingAdjustment`.
Shorter windows starting on or after the ex-date carry a pending warning.
Without an announcement date we retain the ex-date as the assumed
visibility date. The retrospective research export still uses ex-date units.
If competing terms surface later, the audit keeps the change under review.
Where the original terms passed verification, `conflict_from` records when
the conflict first became known. From that date a crossing window is
blocked. Earlier closes retain their original confirmation requirement.
Unresolved share changes keep blocking windows that cross them.

The source files lack a complete history of publication times and revisions.
The date-only rule cannot prove when each notice first reached traders.

Warnings retain their original economic date even when disclosed later.
Scheme warnings use the filing establishing the effective or record date,
separately from final entitlement terms. Share confirmations match the
source notice and component as well as the security and ex-date.
Check `economic_boundaries` before interpreting returns. Rights, demergers,
buybacks and merger relationships carry dated warnings. A scheme record
date is labelled separately when the effective date is unknown. Cash
dividends are excluded. Consult the action and scheme reports even when
a trading line ends. Missing and non-EQ sessions need separate handling.

### Research outputs

Follow `data/processed/adjustments/current.json` to its version directory.
The pointer lists SHA-256 digests and changes only after verification.
The Parquet file uses one fixed research basis for the entire window.
Even an early cutoff uses retrospective verification, which can include
a confirmation session after that cutoff.
Never feed it to a historical strategy.

| File | Contents |
| --- | --- |
| `adjusted_observations.parquet` | Raw fields including symbol and ISIN, frozen ticker, stable ID, basis, event references, economic boundaries and adjusted OHLCV. Only EQ is eligible. Other series have null adjusted fields. |
| `adjustment_events.csv`, `adjustment_factors.csv`, `adjustment_review.csv` | Covered components, eligible changes and review items respectively. Join source ID and component to the versioned action audit for full terms. |
| `scheme_relationships.csv`, `missing_sessions.csv` | Separate position relationships and every missing security-session with its original status and reason. |
| `boundary_checks.csv` | Prior close and volume in ex-date units, ex-close and percentage move. |
| `adjustment_summary.json` | Coverage, counts and the action snapshot with its hashes. Its summary identifies the universe, provider, calendar and raw file checksums. |

The [verification pass](adjustment_checks.py) rereads the raw files and
checks every exported observation. See [real examples](FINDINGS.md#share-unit-checks).

## Portfolio events

Run the [offline catalogue](portfolio_events.py) after publishing the
full-cutoff action audit and share adjustments.

```powershell
.\.venv\Scripts\python.exe -m data.portfolio_events
```

The command checks the two input versions and reconciles issuer terms
against their action components or scheme relationships. A reference
to the same transaction in another source supplies evidence only.
The [terms](portfolio_terms.py) and [source register](portfolio_evidence.csv)
are reviewed inputs. Update them together when an issuer corrects a notice.
Document dates with only a month or reporting period are supporting
references and cannot release terms for a simulation.

For a retrospective calculation, pass a whole number of shares already
eligible on the record date. The calculation never creates positions.

```python
from data.entitlements import entitlements
from data.portfolio_terms import SCHEMES

offer = next(event for event in SCHEMES if event.origin == "BHARTIARTL")
claims = entitlements(offer, 100, choice="subscribe")
```

Leaving the election unset returns a right with no assumed payment.
`subscribe` requests all basic whole rights. `sell` and `decline` leave
the subscription unexercised. No proceeds, fill or credit are assumed.
All cash amounts are INR. A call is due from eligible partly paid holders
on the separate call record date. Never add that amount a second time
to the subscription commitment.

Each legal leg carries a gross Fraction, whole units, remainder and policy.
Keep fractions with their own leg until settled. `combine_claims` groups
mandatory gross claims by resulting ISIN and retains each event and leg.
Consolidate eligible lots per origin before calling it. Existing holdings
in a survivor remain separate. An ISIN received outside the cohort does
not expand the strategy universe.

### Historical use

Use `data.portfolio_events.events_as_of(day)` with a Python date. It returns
a cumulative list of record-date terms and separately dated call notices.
Use the event ID once per eligible origin. The ID includes the original
ISIN, record date and category. Each term pairs a stable `leg_id` with its
ratio. Never change the ID when editing a display label. Use the
later of the record date and the day after the selected terms disclosure.
An early proposal alone cannot release final terms. The call notice can
appear before its own record date and does not establish who owes cash.
This query validates only disclosed terms for eligible dates. Full validation
of the catalogue and evidence runs during publication. The query omits
retrospective delivery details, future tickers, prices
and settlement outcomes. Absence of terms does not clear an economic
boundary flagged by the share history. Hold valuation for review.

The full catalogue and calculations above are for research. For simulation
use only dated terms, evidence of actual credit and trading admission, and
a current observation. `received_line_available` checks those minimum dates
and a supplied suspension. A separate series and execution policy is still
required. No receipt, disposal, tax, dividend or buyback is booked here.

### Local reports

Follow `data/processed/portfolio/current.json` to the version and checksums.
Blank dates and prices are unknown or inapplicable. Do not fill them with zero.

| Report | Use |
| --- | --- |
| `portfolio_events.csv`, `portfolio_event_review.csv` | Origin, continuation, last trade, boundary, legal dates, disclosure and open decisions |
| `security_relationships.csv`, `entitlement_rules.csv` | Join by `event_id` and `leg_id` for resulting identities, exact ratios, fractional treatment and delivery restrictions |
| `rights_offers.csv`, `payment_calls.csv` | Optional subscriptions, separate instruments, trading windows, application payments and subsequent obligations |
| `supporting_securities.csv` | One line per ISIN with market coverage, first observed series, first EQ, quoted prices and missing sessions |
| `price_discovery.csv` | Parent close before the ex-date less its ex-date open. Diagnostic only |
| `retained_notices.csv` | Dividend, voluntary buyback and review references back to the original components |
| `evidence.csv`, `portfolio_event_summary.json` | Dated document links, reasoning, input digests, versions and counts |

The price check starts at listing for new lines, at the trading window for
rights, and at issue or record for existing lines without separate admission
evidence. The earliest window wins when several legs use one ISIN. Existing
market quotes do not prove that a newly allotted lot was available.
Each observed ticker must agree with its ISIN and dated rename history.
See [historical findings](FINDINGS.md#portfolio-events).

## Cleaning and warm-up

Run [cleaning](cleaning.py) offline after publishing the full-period
adjustments and portfolio catalogue. The first command uses the default
windows. The second shows how to choose different observation counts.

```powershell
.\.venv\Scripts\python.exe -m data.cleaning
.\.venv\Scripts\python.exe -m data.cleaning --lookbacks 10 50 125
```

Follow `data/processed/cleaning/current.json` for the version and file
hashes. A failed check leaves the previous publication in place.

| File | Contents |
| --- | --- |
| `cleaned_observations.parquet` | Byte-identical copy of the checked research table, including raw fields, series, historical identifiers, factors and economic flags. Only actual market rows. |
| `coverage.parquet` | One row per frozen `security_id` and session `date`. Observed symbol, ISIN and series are blank for gaps. No prices are synthesized. |
| `missing_observations.csv` | Retrospective category, confidence, evidence, original identity finding and expected identifiers. |
| `restriction_review.csv` | Actual trades that conflict with effective restrictions or listing dates. Empty apart from the header when none conflict. |
| `security_coverage.csv` | First and last observations, series and gap counts, longest and ending EQ runs. |
| `series_transitions.csv` | Previous and next observed series and dates, with the number of intervening missing sessions. |
| `financial_anomalies.csv` | Review flags for zero volume or turnover and absolute raw close changes of at least 20%, with intervening action references. |
| `warmup.csv` | First ready close, first ready evaluation close with positive volume, and readiness immediately before evaluation and at the cutoff. |
| `cleaning_summary.json` | Counts, lookbacks and source versions with checksums. |

Wrong sessions, conflicting identities, duplicate rows, invalid financial
fields and differences from the raw reconstruction stop publication.
The 20% screen follows D11. It catches large changes including splits
and compares consecutive observed closes even across gaps. It never
establishes an error or removes a price.

### Security schedules

Cleaning reads [dated evidence](trading_restrictions.csv) offline and records
its SHA-256 in the summary. Check the symbol and ISIN at the effective
start against the frozen line. For readmission or a schedule change, add
the first unrestricted date as the exclusive end, with its own notice,
source and availability. Rerun cleaning. Check the review CSV before
extending coverage. An open interval requires another search for updates.

`schedule_permitted` means no **known withdrawal or weekly rule** blocks
that session. A false value sets `restriction` and blocks candidacy.
Both entry and exit must be effective and known. We use the next calendar
day after each dated notice for these cases. Weekly trading uses the first
open session of the Monday–Sunday week, including special sessions.
The calendar retains every exchange session. A permitted date still needs
an actual observation and separate portfolio and execution checks.

Gap explanations use effective dates retrospectively. Listing evidence
only explains earlier gaps. Blank publication fields on annual reports
mean we have no verified publication day. Without confirmation, matching
first trade and symbol history support inference only. A missing permitted
trade remains unresolved without other evidence. Overlapping schedule
records stop publication. A competing scheme and restriction yield one
unresolved gap. Contradictory trades stay in the market table.

### Using readiness flags

At each completed close, `observed` includes all series. Only EQ contributes
to `indicator_input`. A missing or non-EQ session breaks the consecutive
run. Each disclosed demerger limits the run to closes from its ex-date
because ordinary share factors cannot account for the distribution. If
the terms arrive late, keep post-ex closes and apply the limit from the
first informed session without rewriting earlier decisions. A verified
rename preserves the run. `pending_adjustment` warns that the full run
crosses an unconfirmed change. Each `ready_N` checks its own last N
consecutive EQ closes against the [as-of factor](#simulation-inputs).
Shorter windows can be usable while longer windows are blocked.

`trading_candidate` requires a permitted schedule and a positive-volume
EQ observation from evaluation onward. It says nothing about fills, subsequent availability
or portfolio restrictions. Use the required window flag separately and
do not use today's close or volume for today's opening decision. Query
the as-of history for prices. The fixed-basis research table, retrospective
gap reasons, first-ready dates and whole-period summaries are audit data
and must stay out of historical signals. See [coverage findings](FINDINGS.md#coverage-and-warm-up).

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

## Plan, import and verify NSE ZIPs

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

### Calendar

The downloader defaults to the [2021 pilot calendar](FINDINGS.md#checking-the-calendar).
For downloader plans outside the pilot, supply a CSV with columns `date,session,source`.
Include every calendar day in the requested range, using ISO dates,
`regular`, `special` or `closed`, and the supporting exchange notice.
Mark live weekend sessions as special and exclude mock trading. The loader
checks gaps and duplicates. Review the evidence separately.

For the full project window use `--start 2020-12-19 --end 2026-12-18` with
`--calendar data/nse_calendar.csv`. The TejHQ CLI uses this file by default. With a custom
calendar and `--sessions`, give a start date that covers the lookback.
Without one the loader requires coverage from 19 December 2020.

### Report checks

[NSE reports](https://www.nseindia.com/all-reports) list 8 July 2024 as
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
symbols catches small files but cannot prove completeness. Investigate
historical exceptions such as zero volume or blank non-EQ fields.

### Cache and review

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

### Source access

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

## Review and attribution

Codex assisted with the downloader, readers, validation, comparison,
selection, action audit, adjustments, portfolio rules, cleaning, export,
market queries, tests and documentation. Follow the
[independent review workflow](EDGE_CASES.md#reviewing-changes).
