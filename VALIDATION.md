# Validation Log

This file records independent validation of the project's
components.

Each entry should include the component tested, commit hash,
validator's name, date, checks performed, results and any
unresolved issues.

## PR #1 · Historical NSE equity pipeline · 27 December 2026

**Review result — changes needed for a reproducible rebuild.** All numerical
targets were reproduced. The current NSE corporate action download differs
from the pinned snapshot, so both unmodified rebuilds stopped before export.

- Developer — Mehul Khandelwal
- Reviewer account — arushag212-sketch. Codex executed the checks and prepared
  this record. Human sign-off is pending.
- Tested code — `add146de53b88d16af87a2c1205cd974711a76ea`. The final retest
  used the same code with validation notes only.
- Environment — Windows 11 build 26300, Python 3.13.5, fresh `.venv`,
  requests 2.34.2, filelock 3.32.7, pyarrow 27.0.0, tzdata 2026.6,
  pytest 9.2.0 and pdfplumber 0.11.11.

### Results

| Check | Expected | Observed |
| --- | ---: | ---: |
| Offline tests | 555 | 555 passed |
| Unique stocks | 60 | 60 with distinct cutoff ISINs |
| Stocks per index | 20 | 20 each |
| Trading sessions | 1,487 | 1,476 regular and 11 special |
| Raw EQ prices | 85,512 | 85,512 |
| Explained gaps | 3,445 | 3,445 |
| Unexplained gaps | 0 | 0 |
| Complete rebuild on unchanged branch | 2 successes | 2 stops at CSV checksum |
| Isolated rebuild with current CSV checksum | 2 consistent exports | 2 identical exports |

### Reproduction and source checks

1. Installed with `python -m pip install -r data/requirements.txt`.
   `python -m pip check` found no broken requirements.
   `python -m pytest -q data/tests` passed in 37.95 seconds on retest.
2. Obtained the missing local inputs following [the data guide](data/README.md).
   Verified all 15 TejHQ files at revision
   `376e581bdbc05aa7705e3724d6f83d112f3adce3` and all three November 2021
   constituent PDF hashes. The seven price files covered 1,453 sessions
   through 30 October 2026 with no missing or unexpected dates.
3. Checked the CRCs of 37 distinct NSE ZIPs. Three extra downloads were
   byte-identical duplicates. Imported 34/34 final sessions using
   `python -m data.download --import-dir data/raw/inbox --calendar data/nse_calendar.csv --start 2026-11-02 --end 2026-12-18`.
   The 4 and 30 November 2021 and 8 July 2024 comparison archives matched
   TejHQ on all 5,252 EQ rows and 31,512 numeric values with no identity conflicts.
4. Ran `python -m data.pipeline` twice on the unchanged branch after obtaining
   all inputs. Both runs verified 1,487 sessions and the three comparisons,
   then rejected the CSV in `data.actions.references`. Earlier attempts before
   acquisition stopped at the constituent ZIP and later the 34 missing sessions.

### Corporate action discrepancy and isolated retest

The 15 December 2023 to 19 December 2026 NSE Equity CSV had 6,737 data rows.
The site and original findings reported 6,736. Removing one line at a time
in memory never reproduced the original digest. The exact differences remain
unknown. No raw records were edited.

| CSV | SHA-256 |
| --- | --- |
| Project pin | `0a6df44a133c92c09b3dd51623ffd130b7d7b232b5b2bd49ae92c5449fc95194` |
| Current download | `e0dfc7f9002beae7c93404db6baf357832ffae07d7d6e9a2b27a724e43c38c57` |

All 248 overlapping events matched on ticker, ex-date, purpose, multiplicity
and record date. The nine later events covered the expected eight dividends
and ZEEL buyback. The audit produced 599 components. BHARTIARTL rights
exercise and call cash flows remain flagged for portfolio review.

In an isolated copy only, changed `NSE_SHA256` to the current download's
digest and ran `python -m data.pipeline` twice. Both runs completed with
byte-identical outputs. The tracked code and source pins remain unchanged.

| Output | SHA-256 |
| --- | --- |
| Universe | `7ca1e1da006647c74b276a9eed76b18a8677c64de71a56b322c0274462ed8a3b` |
| Prices | `bfd63000036cae99217534e875307f395b02376eac5e0def8a868b602d76e497` |
| Missing observations | `7e05d6d74157592a8d520682e87f566b4404ca115a8e10b51d219b72d073d991` |

### Independent checks

- Recomputed the 60-session turnover medians and liquidity ranks. A separate
  minimum-cost flow calculation reproduced every selection. NIFTY 100, Midcap
  150 and Smallcap 250 had 98, 147 and 235 eligible stocks and selected rank
  sums of 80, 57 and 65 respectively. Each group supplied four stocks, with
  at most two per industry per index. AFFLE had 54 EQ and six BE sessions.
- Reconciled all 89,220 stock sessions using dated identities and restrictions
  separately from the CSV-dependent rebuild. Found 85,512 EQ rows, 263 BE
  rows and 3,445 gaps. Each gap had exactly one explanation. Merger exits
  accounted for 2,278, permission withdrawal for 904, pre-listing for 251
  and weekly restrictions for 12. All 34 final sessions had 56 EQ rows each.
  Rechecked every exported OHLC and volume value against source observations.
- Confirmed that a 2-for-1 split and a 1-for-1 bonus each adjusted 1,000 to
  500. Checked delayed disclosure, previous-close queries at the open and
  readiness resets on absent or BE rows. The November 2021 reports' public
  availability by 19 December 2021 remains unverified, leaving a possible
  look-ahead risk.

### Before approval

Provide a permitted way to reproduce the pinned export or review the revised
NSE snapshot and update its pin and provenance in a separate code change.
Repeat both rebuilds on the final unmodified branch and review the publication
date assumption before signing off.
