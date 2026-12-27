# Data pipeline findings

The [pipeline guide](README.md) explains how to reproduce these checks.
The [edge cases](EDGE_CASES.md) describe what the code catches and where
we still need evidence. These are developer observations through the
final price export. Independent review belongs in
[VALIDATION.md](../VALIDATION.md).

## Getting the price history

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

Collecting roughly 1,500 ZIPs by hand was impractical. We chose TejHQ's
unadjusted yearly prices and kept the original ZIP reader for samples
and permitted gap checks. Both feed the same EQ checks. TejHQ includes
EQ, BE and BZ but omits some other series, so a missing ticker cannot
establish that trading stopped. [Source terms](../DATA_LICENSE.md) still
apply to the underlying records.

| Problem we found | What changed |
| --- | --- |
| A response could contain HTML, a corrupt ZIP or the wrong day. | Check the archive, member name, report date, schema and EQ data before accepting it. A 404 alone cannot establish a holiday. |
| Malformed retry instructions could give the wrong wait time. | Check conflicting values, dates and time zones. Simulate elapsed time in retry tests. |
| A proposed correction could disappear from view when the accepted file needed review or went missing. | Keep both checksums and the pending decision visible across restarts and recovery. Restoring the old bytes never approves the replacement. |
| Original files used two layouts. Some series labels could silently bypass EQ checks. | Read legacy and UDiFF headers, flag unexpected EQ capitalisation and compare OHLC using the official close, volume and turnover in rupees. |

### Comparing the two formats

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
low and high. That extra check is outside the six-field comparison in the CLI.

The comparison command reproduced the exploratory result with the two
accepted November ZIPs and the July inbox ZIP. It checked 10,008, 10,050
and 11,454 values respectively. Both sources trace back to the exchange,
so agreement checks conversion on the sampled dates. We have direct ZIPs
for two selection sessions. In an empty pilot cache those two imports
leave 58 dates missing. A rerun reports two cache hits. Parquet coverage
and the [six mirrored reports](#split-evidence) never fill those SQLite gaps.

## Checking the calendar

The first exploration on 24 December 2026 did not record a provider
revision. Later that day we pinned [all seven yearly files](README.md#local-inputs)
and verified their sizes and SHA-256 values. The repeat run reproduced
the earlier EQ totals. Within the project window the files contain
3,144,272 rows, including 2,796,382 EQ observations from 21 December 2020
to 30 October 2026. No EQ session contained a duplicate ticker or ISIN.

The [2021 NSE cash-market circular](https://nsearchives.nseindia.com/content/circulars/CMTR46623.pdf)
gives a provisional window from 2 September through 30 November 2021.
We exclude weekends, 10 September, 15 October, 5 November and 19 November.
Muhurat trading on 4 November counts as a session. All 60 sessions appear in the pinned files.

A weekday list misses special weekend trading and later holiday changes.
We used [NSE notices recorded by date](nse_calendar.csv) to mark 1,476 regular
sessions, 11 special sessions and 704 closed days in the target window.

| Window | Result |
| --- | --- |
| 2 September to 30 November 2021 | All 60 sessions had EQ rows, including Muhurat trading on 4 November. We counted 97,043 EQ, 11,171 BE and 2,015 BZ rows. |
| 19 December 2020 to 30 October 2026 | All 1,453 expected sessions had EQ rows. No extra dates appeared. |
| After 30 October through 18 December 2026 | The pinned files do not cover the last 34 sessions. The first is 2 November. They include Muhurat trading on Sunday 8 November. |

A day with one EQ observation passes the date check. A stock can still be
missing that day. We report dates beyond the provider cutoff separately
from gaps inside coverage. Check the printed summary even on a successful
import. A zero exit code alone does not prove calendar completeness.

## Reconstructing the 2021 universe

We used the November 2021 constituent PDFs instead of today's index lists.
Wrapped names and industries made line-by-line extraction unreliable.
We pinned the PDFs, read their table positions and checked headings, counts
and duplicate tickers. All 500 cutoff ISINs were unique and all 500 closing
prices matched TejHQ and the 30 November NSE Bhavcopy.

The reports describe 30 November and were created on 1 December. We assume
they were public by the planned evaluation start on 19 December 2021.
We could not verify that date. If they were released later, the earliest
simulation could use information unavailable at the time. The exported
rows retain `publication=unverified`.

### Why the identity counts changed

The first pass used the exact ticker printed in the PDF. Of 500 stocks,
479 had 60 EQ dates. Three of those changed ISIN, leaving 476 with full
coverage and no identity flag. We kept coverage and identity review separate.

| Stock | What we observed | Decision |
| --- | --- | --- |
| ANGELONE | 47 days as ANGELBRKG and 13 as ANGELONE, with the same ISIN. | Link at the 11 November rename. Keep the original tickers on the source rows. |
| CESC | Split on 17 September. The new ISIN appeared on 20 September. | Use the exchange notice pairing the identifiers. |
| KPRMILL | Split on 24 September. The new ISIN appeared on 27 September. | Accept the combined evidence. |
| AFFLE | Split on 7 October. The new ISIN appeared on 8 October. | Accept continuity. Six BE sessions still leave only 54 EQ dates. |
| IRCTC | Split on 28 October. The new ISIN appeared on 29 October. | Accept continuity across all 60 EQ sessions. |

[NSE circular CML/50211](https://www.steelcitynettrade.com/Circulars/Change%20in%20name%20and%20symbol%20of%20Angel%20Broking%20Limited.pdf)
links the two Angel spellings under `INE732I01013`. The exact-ticker audit
still shows 47 absences for ANGELONE. Combining only the approved histories
gives 495 unchanged securities, one rename and four splits.

### Split evidence

The [CESC exchange notice](https://www.msei.in/SX-Content/Circulars/2021/September/Circular-10876.pdf)
pairs INE486A01013 and INE486A01021. It specifies 20 September for the
change and says the new ISIN applies to trades from the 17 September
ex-date. TejHQ still shows the old ISIN on 17 September. The linked
history preserves that row and uses the new ISIN from 20 September.

The team accepted AFFLE, IRCTC and KPRMILL using the issuer filings,
split announcements, two original November reports and six transition
archives from [Papyrus Library](https://www.papyruslibrary.org/nsedata/zips/).
The mirror copies matched TejHQ across 9,557 EQ rows on 24 and 27 September,
7 and 8 October, and 28 and 29 October 2021. Their origin was not directly
authenticated with NSE. They stay outside the accepted exchange cache.
This decision links histories only. Prices and volumes are still unadjusted.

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

The KPRMILL configuration still cites a secondary source. The exchange
record above corroborates it. The two original November reports verify
the later IDs but postdate all three transitions. No single notice pairing
both IDs was found for these three stocks. The team accepted the combined
evidence. The mirror's November controls were byte-identical to the two
accepted originals. All 57,342 field comparisons on the six transition
dates matched. The [scenario replay](README.md#split-evidence) uses the
November originals and TejHQ, without reading the mirror copies.

In each split the identifier changed one trading session after the
ex-date. Using the new ISIN date to adjust prices would shift the
adjustment by a day. Linking the history leaves the original prices intact.

## Choosing the 60 stocks

Weight alone would favour size without measuring how much traded.
We grouped each full historical index by weight before filtering. This
keeps a missing stock from shifting the group boundaries. We then ranked
eligible stocks by median daily traded value in rupees. Only EQ rows
count. An observed zero counts, a missing day never becomes zero, and
a BE or BZ session cannot substitute for EQ. JSWENERGY had 60 BE days,
so it was the only resolved stock without a median. Of the 500 resolved
histories, 499 produced medians. A separate calculation using exact
fractions matched all 496 available before the last three approvals.

| Decision point | 60 EQ days | At least 57 | At least 54 |
| --- | ---: | ---: | ---: |
| Before the three split decisions | 478 | 478 | 482 |
| After approval | 480 | 480 | 485 |

Full coverage gave us enough candidates in every group. We kept 60/60
so each median describes the same sessions. A greedy choice could consume
both slots for an industry too early. We solved all five groups together
within each index. Minimising the sum of ranks prevents a group with
much larger rupee turnover from dominating the other four.

All eight scenarios shared 58 picks. Only IRCTC
changed the result. IRCTC and TATACHEM replaced SRF and INDHOTEL as the
industry cap affected a second group. IRCTC ranked first in Midcap Group 1.
Once SRF left, TATACHEM could take the second chemicals slot alongside
DEEPAKNTR and outrank INDHOTEL in Group 2. KPRMILL ranked 20th in its
group. AFFLE missed the coverage threshold.

| Index | Eligible | Selected | Sum of selected ranks |
| --- | ---: | ---: | ---: |
| NIFTY 100 | 98 | 20 | 80 |
| Midcap 150 | 147 | 20 | 57 |
| Smallcap 250 | 235 | 20 | 65 |

A separate minimum-cost flow calculation reproduced all eight selections.
Checking the final file against the preview gave 60 unique cutoff ISINs
and 3,600 EQ observations. Reruns matched the reference CSV byte for byte.
An earlier check with 42,941 post-cutoff rows removed in memory left the
pre-approval preview unchanged. That test cannot date the PDF publication.

The final rank sum is 202. The earlier preview scored 203 on a different
candidate pool, so the scores cannot decide which identities to accept.

A stale liquidity row once let a ticker marked for review pass selection
in a developer test. The preview now checks status and coverage against
the identity audit. The export rejects unknown statuses and duplicate
selected ISINs. An identical export can be rerun.
A different result cannot silently replace [the fixed list](README.md#fixed-universe).
We keep the original cohort even if a member later disappears.

## Corporate actions

We used [TejHQ's action files](https://huggingface.co/datasets/tejhq/indian-markets/tree/376e581bdbc05aa7705e3724d6f83d112f3adce3/actions)
and symbol history from the price revision. Seven annual files and one
history file matched the published sizes and hashes. Reuse preserves the
cached files. The reader rejects unexpected manifest paths and conflicts in URL, size, hash or revision.

We already had an NSE export starting 15 December 2023. Through 30 October
2026, all 248 overlapping candidate records agreed on ticker, ex-date
and purpose, including duplicate counts. We reject unexpected series
and incomplete CSV fields. We chose to use the same provider for earlier
dates without requiring another manual download. Earlier events lack this
CSV comparison. Agreement on descriptions does not verify cash amounts,
share factors or ownership.

The inventory contains 512 rows, including 483 exact ticker matches and 29 possible aliases.
Provider labels include 443 dividends, 50 meetings, six buybacks, five splits,
four bonuses, three demergers and one rights issue. These are candidates.

The original 6,736-row NSE export contained 257 rows for the names checked.
Nine fell after the provider cutoff, one each for MAZDOCK, INFY, SUNTV,
NAUKRI, NATIONALUM, METROPOLIS, AUROPHARMA, NLCINDIA and ZEEL.
With network calls blocked, both download-enabled and offline reruns
preserved the eight files and manifest and produced identical inventories.

### Revised NSE corporate action export

On 27 December 2026 the NSE page displayed 6,736 records for 15 December
2023 through 19 December 2026. The downloaded CSV contained 6,737 data
rows excluding the header. Its SHA-256 matched the reviewer's download.
We compared all nine fields and counted duplicates independently of row
order. Neither file contained an exact duplicate.

| Export | SHA-256 |
| --- | --- |
| Original, 6,736 rows | `0a6df44a133c92c09b3dd51623ffd130b7d7b232b5b2bd49ae92c5449fc95194` |
| Revised, 6,737 rows | `e0dfc7f9002beae7c93404db6baf357832ffae07d7d6e9a2b27a724e43c38c57` |

The revision added a COASTCORP meeting and dividend notice dated
20 September 2024. Four BOSCHLTD records changed only in the face value
field, from INR 10 to INR 2. Their ex-dates were 23 February and 19 July
2024, 29 July 2025 and 4 August 2026. No other record values changed.

Neither symbol belongs to the 60 frozen securities or their six aliases.
All 248 overlap records and nine later notices matched across exports.
Reordering and the additional row changed 236 of their source row numbers.
The audit retains the new references. All 599 components agree after
accounting for row order and NSE references. The rebuild requires the
revised checksum and stops on any further change.

### Why 147 and 165 are different

The inventory compares the action ISIN with the November 2021 identifier.
For a separate developer check we looked up the same symbol on the ex-date
in the unadjusted price files. We counted a match if the action ISIN
appeared among that day's identifiers for the symbol. We kept the provider
spelling even when the alias history suggested another ticker.

| Action ISIN compared with trading data | Rows |
| --- | ---: |
| Matches both the snapshot and ex-date | 324 |
| Differs from the snapshot but matches the ex-date | 3 |
| Differs from both | 144 |
| Matches the snapshot but differs on the ex-date | 21 |
| No same-symbol trading row on the ex-date | 20 |

The snapshot comparison flagged 147 rows (3 + 144). The ex-date check
flagged 165 (144 + 21), with another 20 lacking a same-symbol row.
These counts overlap. Each discrepancy needs a dated identity check
before we can tell whether the action belongs to the stock.

The three historical matches with a different snapshot ID were IRCTC
events on 21 September (two rows) and 28 October 2021. The other 144
snapshot differences also disagreed with the observed ex-date ISIN.

### Symbol changes in the action feed

Matching the snapshot ISIN against symbol history found these spellings.
A provider can label an older event with a later ticker. The inventory
keeps the row and flags it with `outside_alias_period`.

| Snapshot | Possible alias | Candidates | Outside recorded dates |
| --- | --- | ---: | ---: |
| TATAMOTORS | TMPV | 5 | 4 |
| LTI | LTIM | 0 | 0 |
| LTI | LTM | 13 | 11 |
| MCDOWELL-N | UNITDSPR | 6 | 1 |
| PVR | PVRINOX | 1 | 0 |
| IBREALEST | EMBDL | 4 | 3 |

Those 19 rows and one SPICEJET event account for the 20 missing
same-symbol observations above. JUSTDIAL, SWSOLAR and TV18BRDCST had
no candidate under the names checked. Their event coverage remains open.

## Dated ownership and event terms

The inventory flagged differences against the frozen ISIN. Checking the
dated trading line instead resolved 121 of the 165 ex-date differences
through a previous identifier in symbol history. For 44 rows across
APOLLOHOSP, AUROPHARMA and NATIONALUM, the source ID was absent from
that history. We accepted ownership on the combined issuer prefix,
normalised legal name, exact symbol, frozen ISIN and dated trading line.
These are inferences about ownership, not corrections to the original IDs.

Nineteen events used a later spelling of the same security. For example,
the 14 October 2025 TMPV event belongs to the TATAMOTORS line. The symbol
changed on 24 October. A demerger still needs separate accounting.
SPICEJET's 3 January 2024 meeting remains unassigned because its last
available observation was 28 April 2023. Through 30 October 2026, the audit
confirmed 83,871 security-sessions and found 3,309 gaps.
The gaps include early listing histories, discontinued lines and gaps in
EMBDL during April and May 2026. A missing row alone gives no cause.

JUSTDIAL's July 2020 buyback and SWSOLAR's February 2020 dividend precede
the window. Both have continuous observations, including 56 BE sessions
for SWSOLAR. Neither feed establishes a later event under the names checked.
TV18BRDCST traded through 15 October 2024. [NSE suspended trading](https://nsearchives.nseindia.com/content/circulars/CML64466.pdf)
for amalgamation the next day despite the absence of an action candidate.

The 512 TejHQ subjects through 30 October 2026 produced 590 components.
Seventy-three meetings appeared inside dividend descriptions and five
rows carried a second dividend.
The 448 dividend components comprise 247 unspecified cash payments, 194
interim and seven special dividends. Comparing the sum as decimal text
avoided false mismatches from binary floats. The [Vedanta declaration](https://www.vedantalimited.com/public/uploads/7186/Intimation-Declaration-of-3rd-interim-dividend.pdf)
supplies INR 13 for the bare interim dividend description on 9 March 2022.
The announcement was on 2 March and record date on 10 March.

### Portfolio events

These terms come from issuer or exchange documents. They are separate
from the price-factor checks and do not establish portfolio valuations.

- [Bharti Airtel](https://assets.airtel.in/teams/simplycms/web/docs/equity-rights-issue-faq-04102021.pdf) offered one share per 14. INR 530 was the premium, INR 535 the price and INR 133.75 the application payment. Exercise and later calls require a cash policy.
- [Reliance](https://www.ril.com/sites/default/files/2024-08/RIL_ANNUALREPORT_2023-24.pdf#page=72) distributed one JFSL share per share. The scheme took effect on 1 July 2023, before the 20 July ex-date.
- [Tata Motors](https://cv.tatamotors.com/assets/cv/files/2025-10/TML%20CV%20-%20Newspaper%20Advertisement.pdf) separated commercial vehicles one for one. Keep the passenger line and value the other holding separately.
- [Vedanta](https://www.vedantalimited.com/uploads/shareholder-information/scheme-arrangement/VEDLSEIntimationRecordDate20April2026signed.pdf) specified one share each of VAML, TSPL, MEL and VISL per share. The 1 May 2026 effective and record dates differ from the 30 April ex-date.
- [Mindtree into LTI](https://www.ltimindtree.com/wp-content/uploads/2022/11/LTI-and-Mindtree-receives-approval-of-NCLT.pdf), [INOX into PVR](https://nsearchives.nseindia.com/corporate/PVR_23022023152037_PVRReg30IntimationletterShareallotment.pdf), [Tata Coffee into Tata Consumer](https://www.tataconsumer.com/sites/g/files/gfwrlq316/files/2024-01/tcpl_sic_meeting_allotmentofshares_sd.pdf) and [TV18 into Network18](https://nsearchives.nseindia.com/corporate/NETWORK18_04102024175044_NW18EffectiveDateandRecordDateIntimation04102024.pdf) require separate position review. LTI and PVR retained their own trading lines. Mindtree and LTI were both selected, so blindly extending both would double-count exposure.

#### What a holder could receive

The [evidence register](portfolio_evidence.csv) links the record notices,
allotments, suspensions and later confirmations. These examples start with
100 eligible shares each. They are separate scenarios, never a constructed
portfolio.

| Original line | Gross outcome | Practical consequence |
| --- | --- | --- |
| BHARTIARTL | 7 whole rights and a residual 1/7 ignored for basic allocation | Subscribing costs INR 936.25 initially and commits INR 3,745 in total. The balance is INR 2,808.75. |
| MINDTREE | 73 LTI shares | Add only the received lot to any LTI position. One Mindtree share instead produces a 73/100 claim subject to pooled sale. |
| INOXLEISUR | 30 PVR shares | A PVR holder alone receives nothing extra. PVRINOX is the renamed survivor. |
| RELIANCE | 100 Jio Financial shares alongside Reliance | Credit on 10 August 2023 preceded trading on 21 August. The shares were frozen pending permission. |
| TATACOFFEE | 4 + 6/11 and 25 + 5/11 Tata Consumer shares | The two gross claims sum to 30. The scheme provides for trust sales of fractions. Do not infer 30 delivered shares from the sum. |
| TATACONSUM | 3 basic rights, residual 11/13 ignored | INR 2,454 for full participation. Eligibility depends on the actual successor holding on 27 July 2024. |
| TATAMTRDVR | 70 ordinary Tata Motors shares before deductions | Only the separate A ordinary class converted. The trustee sold shares for tax and fractional settlement. |
| TV18BRDCST | 58 + 6/43 Network18 shares | The 100 for 172 exchange applies to TV18 holders. E18 had separate terms. |
| TATAMOTORS | 100 commercial vehicle shares alongside the passenger line | TMPV continues the original ordinary ISIN. TMCV has its own ISIN. |
| VEDL | 100 each in aluminium, power, oil and gas, and iron and steel alongside Vedanta | Four separate claims. TSPL and MEL in the notice correspond to VEDPOWER and VOGL. |

The Airtel offer was over before evaluation began on 19 December 2021.
The final filing places allotment on 27 October and credit on 28 October,
earlier than the FAQ timetable. The 18 December 2025 call notice set one
final payment of INR 401.25 per partly paid share, payable 2–16 March 2026.
It follows the partly paid holder on 6 February 2026. No initial holding
or call liability follows from selecting the ordinary stock.

The transfer dates explain several apparent price gaps. Mindtree's last
trade was 22 November 2022, Tata Coffee's was 12 January 2024 and TV18's
was 15 October 2024. Exchange suspensions followed. Reusing the survivor's
prices would create trades in an extinct line. LTI, LTIM and LTM are
successive names on one line.

#### Supporting prices

The local files cover all eight Airtel rights sessions but contain no
AIRTELPP row in 1,059 calendar sessions from listing through the day before
suspension. The ordinary share price cannot fill that gap. The other
13 supporting windows, including the two rights windows, have observations
for every expected session. JIOFIN, TMCV and the four Vedanta lines each
began with ten BE observations. A rule requiring EQ must wait longer.

The exchange scheduled special pre-open sessions for all three demergers.
Subtracting the parent open from its prior close gives INR 261.85 for
Reliance, 260.75 for Tata Motors and 484.10 for Vedanta. The last number
covers the entire separation. No split factor or per-child valuation
follows from these differences. The first observed opens for JIOFIN and
TMCV were INR 262 and 335 on their respective listing days.

The source review included the frozen histories, the supporting symbols'
action rows and large overnight moves. It exposed the separate Tata DVR
conversion and Tata Consumer rights offer. This screen cannot establish
that every possible issuer restructuring is present. In particular, a
merger can admit additional shares without a large price move.

### Ordinary share changes

Five splits and four bonuses passed the term and price checks. The
[IEX annual report](https://nsearchives.nseindia.com/annual_reports/AR_24433_IEX_2023_2024_12072024115527.pdf#page=272)
confirms two additional shares per existing share. Its factor is three,
even though its action ID was stale. IRCTC and JUBLFOOD first showed their
new ISIN one session after the split. MAZDOCK, NAUKRI and COFORGE showed
it on the ex-date. The record date never sets the factor boundary.

## Share unit checks

Grouping notices by action type allowed a split and a bonus filed separately
for one ex-date to pass together. The ratio might refer to shares before
or after the split. We now remove duplicate notices from consideration
first, then hold simultaneous changes to share count for review. An
ordinary dividend can still accompany a split. The nine historical
factors survived this check.

Through 30 October 2026 the 60 lines span 1,453 sessions. Of 83,871
confirmed observations, 7,079 EQ rows changed units and 76,529 EQ rows
kept their original values. The 263 BE rows retain raw values only.
The other 3,309 security-sessions still have no trading observation.
The second calculation read the original Parquet rows, rebuilt factors
from face values and bonus terms and compared all four prices, volume
and rupee turnover. It found no differences. This is a developer check.

| Ticker | Ex-date | Factor | Previous close in INR | In ex-date units | Ex-close | Move |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| IRCTC | 2021-10-28 | 5 | 4130.15 | 826.03 | 913.50 | +10.59% |
| IEX | 2021-12-03 | 3 | 729.55 | 243.1833… | 255.75 | +5.17% |
| JUBLFOOD | 2022-04-19 | 5 | 2844.70 | 568.94 | 546.20 | −4.00% |
| BPCL | 2024-06-21 | 2 | 626.25 | 313.125 | 307.60 | −1.76% |
| RELIANCE | 2024-10-28 | 2 | 2655.70 | 1327.85 | 1334.35 | +0.49% |
| MAZDOCK | 2024-12-27 | 2 | 4729.75 | 2364.875 | 2317.40 | −2.01% |
| NAUKRI | 2025-05-07 | 5 | 6984.50 | 1396.90 | 1385.00 | −0.85% |
| COFORGE | 2025-06-04 | 5 | 8499.00 | 1699.80 | 1724.50 | +1.45% |
| METROPOLIS | 2026-03-20 | 4 | 1823.80 | 455.95 | 441.10 | −3.26% |

IRCTC had the largest move. It opened at INR 817 on the split day and
traded between 810 and 983. The close of 913.50 fits that range. Waiting
for the next day's ISIN would have divided the ex-close by five again.
On a 27 October basis the prior close remains 4130.15 and volume remains
5,358,793. On 28 October those same trades represent 26,793,965 shares.
The earlier cutoff produced no adjustments across 12,409 observations.

### When a factor becomes usable

The original simulation inherited the audit's final decision on the ex-date.
Withholding RELIANCE's 29 October 2024 row changed the previous close shown
on 28 October from INR 1327.85 to 2655.70. The audit needs the following
session to confirm the event, so neither answer was safe for that lookback
on 28 October. The simulation now reports a pending change. With the original
data the adjusted close becomes available after trading on 29 October.

For each of the nine events we removed the next observation in memory,
then separately changed its series to BE. Both experiments left the earlier
history, ex-date warning and blocked lookback unchanged. The altered histories
stayed pending at the following close. These checks cover the observations
we have. The feed cannot reconstruct the publication history of every notice.

Each affected stock has only one eligible event in this sample.
Sequential actions and reverse splits rely on synthetic checks. A later
bonus on RELIANCE changes share units across its earlier demerger but
does nothing to value the JFSL distribution.

## Coverage and warm-up

The 60 original lines across 1,453 open sessions give 87,180 possible
observations. Of these, 83,608 were EQ and 263 BE. No BZ or other series
appeared for the cohort. We compared the calendar grid with the seven
yearly files by ISIN, including historical split identifiers. The missing
3,309 rows below each have one explanation through 30 October 2026.
The original audit left 882 unexplained because neither the provider's
history nor the merger notices established a reason for those gaps.

| Evidence | Missing sessions | What we know |
| --- | ---: | --- |
| Confirmed discontinuation | 2,176 | Trading stopped under merger notices for MINDTREE (977), TATACOFFEE (693) and TV18BRDCST (506). See [portfolio events](#portfolio-events). |
| Permission withdrawn | 870 | NSE notice and issuer disclosure agree on SPICEJET. |
| Restricted schedule | 12 | EMBDL's issuer confirms entry. A secondary summary supports exit. |
| Confirmed pre-listing | 251 | Exchange and issuer records corroborate all three previously inferred starts. |

### Why SPICEJET stops in April 2023

The last observation was 28 April. The original 8 July 2024 NSE ZIP
also lacks this line. [NSE/CML/56237](https://archives.nseindia.com/content/circulars/CML56237.pdf)
names SPICEJET (INE285B01017) and withdraws permitted dealings from
2 May, the next open session. [SpiceJet's disclosure, page 94](https://corporate.spicejet.com/Content/pdf/SignedBSEIntimationPPD17092024.pdf#page=94)
confirms circular 0412/2023 dated 31 March and uses BSE for price history.
Withdrawal concerns NSE permission alone. It establishes neither ordinary
delisting nor bankruptcy or merger. We found no subsequent NSE readmission
notice or trade through the cutoff. Check again when extending the window.
The frozen line stays in place without BSE substitution. Valuing an
existing holding and deciding when it could be sold remain open.

### EMBDL's weekly schedule

IBREALEST had become EMBDL with the same ISIN, INE069I01010.
[Embassy's disclosure](https://nsearchives.nseindia.com/corporate/EMBDL_10042026171039_EDL_SE_Intimation_CIRP_1004.pdf)
reports that NSE circular 258/2026 reached members on the evening of
9 April 2026. ASM IBC Stage 1 allowed only the first trading day each
week from 10 April. That Friday was already past the week's first session.
The [5 May summary of NSE/SURV/74055](https://exchangecirculars.com/circulars/nse/2026/nse-2026-05-05-75ffcbaffde805ed-applicability-of-additional-surveillance-measure-under-ibc/)
reports removal from 6 May. We could not verify the original exit PDF.

Grouping open dates by calendar week before applying the interval left
four permitted sessions, 13, 20 and 27 April and 4 May. Each has a BE
row. The other sessions were 10, 15–17, 21–24 and 28–30 April and 5 May.
These match all twelve missing dates. EQ resumed on 6 May.

### Listing dates

Each first observation matches both the provider's history and a separate
record of admission. None required splicing an earlier company's prices.

- JUBLINGREA (61 gaps) began on 19 March 2021 under a demerger scheme.
  The [mirror of NSE/CML/47638](https://www.steelcitynettrade.com/Circulars/Listing%20of%20Equity%20Shares%20of%20Jubilant%20Ingrevia.pdf)
  identifies INE0BY001018 and specifies initial BE trading.
- LXCHEM (65) began on 25 March 2021. The [BSE notice mirror](https://www.steelcitynettrade.com/Circulars/Listing%20of%20Equity%20Shares%20of%20Laxmi%20Organic.pdf)
  identifies INE576O01020. [Laxmi's annual report](https://www.laxmi.com/documents/default.aspx?f=investor-relations%2Floil-annual-report-202021-49.pdf#page=87)
  confirms initial admission on both exchanges.
- SONACOMS (125) listed on 24 June 2021. The [mirror of NSE/CML/48710](https://www.steelcitynettrade.com/Circulars/Listing%20of%20Equity%20Shares%20of%20Sona%20BLW%20Precision.pdf)
  identifies the IPO and INE073K01018 but leaves the date open.
  [Sona's shareholder information](https://sonacomstar.com/annual-report-22-23/pdf/sona-comstar-ar.pdf#page=72)
  confirms the date retrospectively.

### Series and readiness

Five securities account for every BE observation. JUBLINGREA started
with ten BE rows and switched to EQ on 6 April 2021. TRIDENT (61),
SWSOLAR (56), TV18BRDCST (55) and EMBDL (81) moved from EQ to BE and
back again. We preserve the nine changes and restart the EQ count.

There were 246 sessions before evaluation. All 60 lines had at least
100 consecutive usable closes, 57 had 200 and none had 252. The first
57 reached 252 on 27 December 2021. LXCHEM followed on 31 March 2022,
JUBLINGREA on 8 April and SONACOMS on 28 June. At the cutoff, 54 had
252 consecutive usable closes. The four discontinued or absent lines,
EMBDL's series interruption and Vedanta's demerger explain the shortfall.

The 20% screen flagged 33 close changes. Nine coincide with ordinary
share changes and two with the Tata Motors and Vedanta demergers.
The other 22 lack a matching action in the audit. For example, ZEEL
fell about 32.61% on 23 January 2024. ADANIPORTS, BHEL and SAIL all
crossed the threshold on 4 June 2024. These are review candidates.
The raw records passed the price and volume checks and remain intact.

## What the price file leaves out

The initial [seven-column export](README.md#price-contract) contained 83,608
original EQ rows from 21 December 2020 through 30 October 2026.
Rejoining by the frozen key and session reproduced every raw OHLC
value and volume. The 263 BE rows and 3,309 gaps explain the entire
difference from the exchange grid. Treating the CSV alone as a continuous
history would skip both kinds of interruption.

We checked the distinction between execution units and research units
with two earlier closes. IRCTC's 27 October 2021 close was ₹4,130.15.
The five-for-one split gave ₹826.03 on the confirmed basis. Reliance's
25 October 2024 close was ₹2,655.70, or ₹1,327.85 after its bonus.
At the opening of each confirmation session the previous close was
still insufficient to rebase a crossing window. Using the final research
table there would have supplied later information.

The export keeps the original closes in both examples. The October research
table had 7,079 adjusted and 76,529 unchanged EQ observations. Neither
file establishes a fill, the value of a distribution or the availability
of a price after a line stops trading.

## Completing the last 34 sessions

The original NSE ZIPs cover 2 November through 18 December 2026,
including the Sunday Muhurat session. Each day contributed 56 EQ rows.
MINDTREE, TATACOFFEE, TV18BRDCST and SPICEJET remained absent.
We kept their 136 gaps in the coverage grid. No replacement or
forward-fill was needed.

Across all 1,487 sessions through 18 December 2026, we confirmed 85,775
observations (85,512 EQ and 263 BE) and explained all 3,445 gaps.
All 1,904 added rows matched the original archives on symbol, ISIN,
OHLC, volume and rupee turnover. The October
CSV is an exact prefix of the December export. The earlier readiness
flags also stayed identical. At the final close 56 securities had 100
consecutive usable observations and 54 had 252.

Eight dividends and one ZEEL buyback from the NSE export brought the
audit from 590 to 599 components. None of the nine notices changes
share units. The final research table tags earlier ZEEL rows with the
25 November buyback. The NSE export provides no
announcement timestamp. Under the ex-date convention the tag first
appears in simulation history at that close and is absent at the open.

### Keeping checksums tied to the inputs

In a [simulated cache revision](tests/test_hybrid.py), the audit could
read one ZIP and report the checksum of its replacement. The audit now
keeps the paths and hashes it used and checks them against the accepted
versions before returning. The rebuild holds the cache writer lock
through publication.

A [CSV replacement test](tests/test_actions.py) exposed a similar problem.
Reopening the export after checking its hash could drop a notice while
the report still showed the original checksum. The audit now verifies
and parses one copy in memory. Replaying the swap kept the ZEEL buyback.
A subsequent run rejects a replacement that differs from the pinned file.

## What remains

- **Portfolio treatment.** Decide how to value distributions, subscriptions,
  cash flows and fractional entitlements. The price series excludes dividends.
- **Backtest inputs.** Resolve outstanding coverage and valuation questions,
  define execution restrictions and check each indicator's actual needs.
  End-to-end simulation checks belong to the future engine.
