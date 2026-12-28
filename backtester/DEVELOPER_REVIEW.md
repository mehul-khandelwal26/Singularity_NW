# Developer retest of PR 3

**Ready for independent review.** This is a Codex-assisted developer report. Human validation and approval remain outstanding.

The clean checkout, fetched branch and remote head all started at `41a9e3c84c548cd03720fb615e462debc3a3b73f` on `backtester/portfolio`. There was no delta from the audited commit. The GitHub API returned two discussion comments, zero inline comments and zero formal reviews. Both discussions and the seven cases in VALIDATION.md informed this retest.

The historical numbers survived reconstruction. What changed is the evidence needed for a successful verification. A different strategy, a missing report or a mislabeled settlement can no longer pass the tested cases. The verifier works from a fixed study contract. Its success does not establish strategy profitability, verified cash receipts or absence of all possible errors.

## Nine audit findings

Line numbers refer to this working tree. Paths without a prefix are under backtester. T denotes [test_audit.py](tests/test_audit.py) and H denotes [historical_audit.py](tests/historical_audit.py).

| # | Severity | Before and cause | Correction and line references | Regression and result |
|---|---|---|---|---|
| 1 | High | The verifier trusted signals. An extra ADANIPORTS buy on 18 Dec 2026 produced 70,218 fills and INR 236,189.61450. Suppressing TRIDENT on 21 Jan 2022 removed four legitimate rejections across scenarios. Both passed. | verify.py 504–569, 640–669 reconstruct notices, the three previous sessions, rational adjusted closes, availability and baseline membership independently of study.signal. | T 190–230 and H 51–92. Both coordinated attacks now fail on the signal. The false round trip lost INR 155.391. Fixed. |
| 2 | High | Entire strategy and basket folders, periods and claims were ignored. INR 99,999,999 passed as INFY gross equity. | schema.py 1–62, study.py 102–149, report.py 62–102, verify.py 93–105, 298–501, 571–689. Closed inventory, independently reconstructed INFY, strict baskets, period continuity and read-only chart check. | T 233–252, 272–337 and H 80–129. Missing paths, malformed headers, false gross equity, regenerated INFY ledgers and damaged SVG rejected. Fixed. |
| 3 | Medium | Missing metrics bypassed comparison. Summary labels, source counts and unlisted asset metadata could misrepresent estimates as cash. | schema.py 63–end and verify.py 26–90, 108–128, 396–501 require typed fields, exact claim identities, canonical fractions, pricing methods, sources and totals. | T 256–337 and H 19–33. Empty metric, fake ISIN, 99/100, confirmed label and fabricated sources rejected. Fixed. |
| 4 | Medium | With an exit on 2 Jan, the 3 Jan split dispute stopped the account on 8 Jan even without entitlement. The previous factor set was checked before holdings. | engine.py 98–155, 255–283 retain withdrawals and check actual prior holdings during chronological replay, before applying ex-date fills. | T 49–71 and H 80–90. Cash 750 and zero shares, re-entry intact. Exposed and restored-residual disputes stop. Fixed. |
| 5 | Medium | Hashing and reopening let a temporary JIOFIN record switch from INR 0.50 to 999 per share. | overnight.py 41–76, bse.py 50–75, data/snapshot.py 11–43, data/dataset.py 23–35 and 124–140, data/tejhq.py 113–124. Hash and consume the same bytes. Tie supporting prices to the publication. | T 160–187 and 340–end. Five shares accrue INR 2.50. Replacements cannot introduce unverified data. Fixed. |
| 6 | Medium | Saturday ex-date missed by session replay left five units and INR 750. | data/share_basis.py 103–107 receives the session list from data/market.py 44. engine.py 260–281, hold.py 56–76 and study.py 81–85 check normalized boundaries. | T 74–91. Closed Saturday, Sunday and holiday rejected. Special Saturday and Sunday disclosure supported. Fixed by explicit rejection. |
| 7 | Low | Dictionary insertion replaced the first bar at a repeated security and date. | data/market.py 13–46 validates dates, members, grid identities and uniqueness before indexing. ShareBasis retains ordering and OHLCV checks. | T 94–114. Identical duplicates, both conflict orders, bad identities, volume, OHLC and calendar errors rejected. Fixed. |
| 8 | Low | Ambient Decimal precision credited a share without debiting INR 1 from 10^30. | portfolio.py 9–115, engine.py 56–79 and 159–179 isolate arithmetic, bound input scales, trap inexact monetary operations and separate allocation and ratio precision. | T 117–143. Cash is 999999999999999999999999999999. Rational checks pass at caller precisions 4, 28 and 80. Fixed. |
| 9 | Low | A fractional index passed range checks and could never equal a session index. | lab.py 32–41 validates integer days and shares, range, ordering, fees and cash before reading the file. | T 150–157. Fractional sale, booleans, strings and reversed dates rejected. Valid first and last day execution and Guide 01 retained. Fixed. |

### Previous reviewer cases

| Mehul finding | Evidence and developer result |
|---|---|
| Late split and next decision | test_review.py 39–147 and T 61. Five visible on 5 Jan, no extra purchase on 8 Jan, five remaining, fees 0.75, final 949.25. Reverse confirmation order tested. |
| False shortage | test_review.py 166–198. A 500.50 order fits at 500.50 or one million, fails at 500 and fails at 500.50 after 5 bps. All 345 standard shortages genuine, minimum 6.39835. |
| Volume | test_review.py 199–end. Five-share round trip blocked at 0, 1, 5 and 9, admitted at 10 and 11. Reserved cash stays unavailable to other opening orders. |
| Later action after exit | H 80–90 and T 49. JUBLFOOD 12–13 Apr 2022 through 19 Apr retained 99,797.425. RELIANCE 23–24 Oct 2024 through 28 Oct retained 99,951.02225. No holdings. |
| Same-day dividend and split | test_extended_review.py 65–96. Five original units times three pay 15. Ten resulting units and equity 1,015 in both permutations. Multiple competing changes require review. |
| Fabricated dividend holdings | test_extended_review.py 116 onward and T 290. Valid 1,014.50 accepted, 500-share 50,514.50 and six-share substitutions rejected. Coordinated final and daily claim changes rejected. |
| Dates and metrics | test_extended_review.py 98–115, T 214–287 and H 19. Invalid, duplicate or missing sessions, false P&L, returns, drawdowns, absent metrics and wrong period dates fail. |

## Historical reconciliation

All values are INR. Fills include both sides. Cash rejections exclude other reasons. Every delta is zero.

| Scenario | Fills | Cash rejections | Before | After |
|---|---:|---:|---:|---:|
| Standard | 70,216 | 345 | 236345.00550 | 236345.00550 |
| All eligible | 99,134 | 21,421 | 73015.42275 | 73015.42275 |
| No fees | 70,906 | 0 | 776277.80 | 776277.80 |
| Double fees | 57,266 | 6,820 | 26298.03730 | 26298.03730 |
| 5 bps | 64,634 | 3,136 | 79029.253305325 | 79029.253305325 |
| INFY price account | 454 | 0 | 993545.63250 | 993545.63250 |
| INFY including 407.50 accrued | same | same | 993953.13250 | 993953.13250 |
| INFY hold | 1 entry | 0 | 997541.9915 | 997541.9915 |
| Share changes | 6 entries | 0 | 1047470.81825 | 1047470.81825 |
| Strict full basket | 60 entries | 0 | null | null |
| Modeled basket | same | same | 1207963.639829752931572391740 | 1207963.639829752931572391740 |

The retained universe was byte-identical after rebuilding from the November archive. Each of three index groups contributed 20 names. The calendar has 1,487 sessions, 1,476 regular and 11 special. The 89,220 cells comprise 85,512 EQ, 263 BE and 3,445 explained gaps. The 85,775 observations were compared with local TejHQ and NSE archive data. Three independent ZIP samples matched 5,252 rows. The quality inventory records 33 anomalies.

From 20 Dec 2021 to 18 Dec 2026, the 1,241 sessions produced 74,460 decisions, comprising 35,457 buys, 35,539 flat and 3,464 unavailable. The separate reference script found zero disagreements and reconciled 362,156 intraday fills. The 349 standard rejections include two missing bars, one restriction and one BE observation in addition to cash shortages. The independent source trace covered 460 unique action records. The evaluation journal contains 385 dividend components, four splits, three bonuses, three demergers, two mergers and one restructuring.

### Modeled wealth and evidence

| Component | Reconstructed INR |
|---|---:|
| Cash after purchases | 603022.16875 |
| Continuing originals | 562302.75 |
| Original dividend accruals | 19117.65 |
| Whole successor units | 19029.71 |
| Estimated fractional proceeds | 3529.861079752931572391740255 |
| Successor dividends | 961.50 |
| Unlisted group at end | 0 |

The 40.05 stale SpiceJet mark is already included in originals. Removing both stale and fractional values gives 1,204,393.72875. Other unconfirmed economic claims remain. Of 1,169 unavailable EQ marks, 602 used BSE, 253 NSE BE, 295 carried NSE EQ, 12 carried NSE BE and seven carried BSE. The IBREALEST carry follows the frozen key through its name change. The strict account has 1,072 blank days.

- The [Mindtree release](https://nsearchives.nseindia.com/corporate/LTI_14112022162939_PressReleaseLTIandMindtreetostartoperatingasamergedentity.pdf) gives 73 per 100. Five yield three whole LTI plus 13/20. The December close proxy gives 2,887.941875. The received lot and existing LTI holding remain separate.
- The [Reliance filing](https://nsearchives.nseindia.com/corporate/RELIANCE_11082023235314_JFSL.pdf) documents the JFSL allotment. The model keeps five JIOFIN and applies the later parent bonus only to RELIANCE.
- The [Tata distribution report](https://www.tataconsumer.com/sites/g/files/gfwrlq316/files/2024-03/confirmation-of-distribution-of-proceeds-from-sale-of-fractional-shares-entitled-to-elligible-shareholders-of-erstwhile-tata-coffee-limited.pdf) supports separate legs of 5/22 and 70/55. One whole Tata Consumer earns dividends. Five times 52.395 plus fifteen times 20.812 gives 574.155. No whole basic right arises.
- TV18 gives 500/172 units, two whole and 39/43. The [Network18 report](https://nsearchives.nseindia.com/corporate/Shambhu_26122024171851_Network18_ReportFractionsharesACID2024.pdf) supports the pooled model of 18,985,671 divided by 254,110. Individual net proceeds remain unknown.
- The [NSE special opening](https://nsearchives.nseindia.com/content/circulars/CMTR70614.pdf) anchors Tata Motors price discovery on 14 Oct 2025. The model keeps the passenger line plus five TMCV. [Vedanta's announcement](https://www.vedantalimited.com/public/uploads/19699/vedanta-creates-history-lists-four-independent-companies.pdf) supports replacing one proxy with four listed legs on 15 Jun 2026, five each of VAML, VEDPOWER, VOGL and VISL.

The [settlement policy](SETTLEMENTS.md) and [source register](../data/portfolio_evidence.csv) describe remaining assumptions. The prior close less ex-date open can include market movement. Modeled claims, accruals and stale values cannot fund purchases. Neither recorded account delivery nor individual receipts, taxes, transaction-specific liquidity or settlement costs are established. Hashes establish file identity against the local pins. The 33-row extension lacks independent volume and identity fields.

## Test record and additional findings

Windows, Python 3.13.5 in .venv, installed data/requirements.txt, pip check clean. No market download or republication. The existing tests first passed 654/654 and 98/98 separately. The new offline file adds 61 cases. Final runs passed 715/715 in 112.18 seconds and 159/159 separately in 18.48 seconds. The opt-in historical script is additional.

The separate suite initially passed 39/46. Its seven failures were missing metrics, unexposed dispute, Saturday boundary, duplicate, precision, replacement and fractional lab day. After changes it passed 45/46 with unchanged assertions, redirecting output only. The remaining test mandates rolling Saturday forward. The upstream contract rejects an invalid ex-date. A separate copy requiring that error passed 46/46. Neither result was skipped or marked expected. The original audit script, logs and old studies were retained. Both archived 51-file studies matched the original SHA-256 inventory.

**Evidence handling exception.** The baseline command ran the original test_guide, which writes lab_prices.csv, actual.txt and observations.txt under build/audit/real. I failed to redirect those three writes before the baseline. Their current hashes match the pre-existing build/lab counterparts. No pre-run hashes for those three audit files were collected, so original byte identity cannot be certified. Subsequent copies write elsewhere. The real exercise ended at INR 99,530.734 before display rounding.

The original verifier accepted both strategies and the combined deletion and metadata attack. After hardening all three failed. Duplicate or missing fills, fabricated execution price and changed Mindtree ratio failed both before and after. Additional controls changed each required path, each table header, each summary section and direct field, each prelisting field and each period column. A rebuilt INFY result with its first buy suppressed failed against the authentic signals. A broken SVG failed and remained damaged. The false ADANIPORTS test also regenerated its chart.

Additional issues encountered and addressed included a second-open risk in BSE and linked publications, supporting source drift, out-of-order trade dates and output reuse. During development an inexact trap leaked into a callback, a disputed replay could reach a sale before identifying the dispute, a failed check retained an open Windows handle and two instrumentation tests required the Parquet source name. These were corrected and retested. Early failed attempts are retained in the ignored recheck area.

The historical reference uses no project imports for the financial calculations. It reconstructs trades and balances using direct arithmetic and uses an absolute tolerance of 1e-17 for selected reported ratios. The v1 verifier compares Decimal results directly. It shares the published identities, calendar, schedule, catalogue, recipient dividend parser and supplier readers with production. Common source errors or replacement of the entire trust root remain possible. Low-level ledger probes accept compact fixtures. Only verify() certifies the complete v1 contract. The source archive, test inventory, guides and audit materials received automated parsing and targeted manual review. This is not a page-by-page human certification.

## Repeatability and performance

The first pair used build/post-audit-fix-1 and -2. The final pair used suffixes 31 and 137 and matching PYTHONHASHSEED values. Each final run matched the first study and each other across all nine directories and 51 files by relative path, size, SHA-256 and bytes. Signatures before and after verification also matched. Compared with build/independent-audit-1, only summary.json changed. Removing the schema version from the parsed object restores exact equality.

The final study and verifier took 50.98 and 46.76 seconds for seed 31, then 77.14 and 50.60 seconds for seed 137. Other checks ran concurrently. A cProfile run of the first 30 alphabetically sorted names, full evaluation decisions and one standard replay, excluding load, produced 37,036 fills before and after. Time changed from 18.42 to 17.74 seconds. Calendar scans had accounted for 8.88 seconds and now use binary search. Adjusted bars and input validation remain material. Timing varies under load. Yearly inputs and scoped immutable images consume memory. Full-prefix replay remains possible on factor changes. No official hidden harness was available.

## Hackathon checklist

| Item | State |
|---|---|
| Shared repository, task branch and PR | Present. No settings, identity, history or main-branch changes. |
| Human ownership, AI disclosure and independent review | Codex-assisted. Owner must understand and explain the implementation. Fresh teammate review, signed validation and approval pending. Manual-first work, team contribution history, mentor permissions and protection settings cannot be inferred. |
| At least 50 historical NSE names and five years | 60, five evaluation years plus warm-up. Historical cohort reproduced. Publication by the selection cutoff remains unproved. Selection bias and prior exposure to test years remain. |
| Seven-column export, dated eligibility and quality controls | Raw EQ contract retained. Separate adjusted series, positive OHLC, nonnegative volume, unique keys, calendar, restrictions, gaps and action checks exercised. |
| Guide 01, timing and accounting | Practice reference and A–E cases, real five-day exercise, next-open decisions, fees, volume, benchmarks, risk, periods and costs checked. No independent authorship or Week 0 stock certification. |
| Reproduction and data handling | Local inputs and ignored outputs. No raw data redistribution. Fresh-clone availability and provider permissions remain external dependencies. |
| Guide 02, exchange, bots and official hidden tests | Separate work or unavailable harness. No overall competition compliance claim. |

## Reproduction

Use PowerShell from the repository root with the original local publication and audit folder. Use a fresh output path on every rerun. The ignored recheck scripts are local evidence. The permanent historical test requires only the published market inputs and a generated v1 study.

```powershell
git status -sb
git rev-parse HEAD
git fetch origin backtester/portfolio
git ls-remote origin refs/heads/backtester/portfolio
$env:PYTHONPATH = (Get-Location).Path
$env:PATH = "$pwd\.venv\Scripts;$env:PATH"
python -m pip install -r data/requirements.txt
python -m pip check
python -m pytest -q
python -m pytest -q backtester/tests
$run = "build/review-" + [guid]::NewGuid()
foreach ($seed in 31,137) {
    $env:PYTHONHASHSEED = "$seed"
    python -m backtester.study --output "$run-$seed"
    python -m backtester.verify --output "$run-$seed"
}
python -m backtester.tests.historical_audit "$run-31"
$aux = "$run-checks"
New-Item -ItemType Directory $aux
foreach ($name in 'test_independent','reference','source','quality','attack','counterfeit') {
    $s = Get-Content -Raw "build/audit/$name.py"
    $s = $s.Replace('build/audit',$aux).Replace('build/independent-audit-1',"$run-31").Replace('build/independent-audit-2',"$run-137")
    Set-Content -Encoding utf8 "$aux/$name.py" $s
}
python -m pytest -q "$aux/test_independent.py" --tb=short
python "$aux/source.py"
python "$aux/quality.py"
python "$aux/reference.py"
python "$aux/attack.py"
python "$aux/counterfeit.py"
git diff --check
git diff --stat
git status -sb
```

The original counterfeit script exits with a ValueError on the corrected implementation. Check the specific ADANIPORTS signal error. For the policy variant in a separate copy, wrap the Saturday construction and simulation in pytest.raises(ValueError, match="Non-session exchange ex-date") in place of the roll-forward expectation. Local runs are recorded under build/recheck, including unchanged.py, policy.py, bench.py, repeat.py, final-hashes.json, historical.log, reference.log, source.log and quality.log. The local repeat script intentionally refuses to overwrite its previous outputs.

## Working tree inventory

Modified under backtester — FINDINGS.md, README.md, SETTLEMENTS.md, bse.py, engine.py, hold.py, lab.py, overnight.py, portfolio.py, report.py, study.py and verify.py.

Modified under data — actions.py, bhavcopy/calendar.py, dataset.py, market.py, portfolio_events.py, security_history.py, share_basis.py and tejhq.py.

New — backtester/DEVELOPER_REVIEW.md, backtester/schema.py, backtester/tests/test_audit.py, backtester/tests/historical_audit.py and data/snapshot.py.

This update covers 20 modified files and five new files. The reviewer maintains VALIDATION.md.
