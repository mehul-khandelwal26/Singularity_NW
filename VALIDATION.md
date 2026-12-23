# Data pipeline checks

## Developer checks, 22 December 2026

Codex ran these checks on Windows with Python 3.14.3 and pytest 9.2.0.
They cover the downloader working tree in the commit introducing this
entry. These are developer results only. Independent review is pending.

From the repository root, using the Python environment in data/README.md,
we ran `python -m pip check`, `python -m pytest -q data/tests` and
`python -m data.download --plan --end 2021-11-30 --sessions 60`.

| Check | Expected | Observed |
| --- | --- | --- |
| Dependencies and offline tests | No conflicts, all tests pass | No broken requirements, 33 passed |
| Calendar plan | 60 sessions including Muhurat trading | 60 expected, ending 30 November |
| Synthetic pilot missing one October ZIP | Keep the gap and retry it | 59/60, then 59 cached and one recovered. All 60 hashes matched a clean import |
| Interrupted simulated HTTP transfer | Stop after three failures, keep partial bytes out of accepted files | Three attempts, no accepted file. Restart succeeded and the next check reused it |
| Cache recovery and revisions | Preserve earlier versions and reject damaged replacements | Passed after the Windows fix below |

Two cache tests initially failed with Windows error 206 when the temporary
directory and checksum exceeded the legacy path limit. We switched to
extended Windows paths. All 29 tests at that stage passed on rerun.

No live NSE report was tested. We still need permitted original files,
calendar reconciliation, verification of units, header and coverage
assumptions, and a real 60-session comparison. The HTTP tests use mocks.

Before merge a teammate who did not implement the change should record
their name, date, tested commit, environment, commands, inputs, expected
and actual results, limitations, failures, fixes and retests here.

## Downloader review follow-up, 23 December 2026

Codex reproduced the five findings on bf38612 and tested the working
tree changes on Windows with Python 3.14.3 and pytest 9.2.0. These are
developer checks with temporary files, synthetic ZIPs and mocked HTTP.
Independent testing and real archive checks remain pending.

| Input | Before | Expected and observed after the fix |
| --- | --- | --- |
| Third 503 asks for 20 seconds, next trading date follows | Waited 2 seconds | Waited 20 seconds on the simulated clock, or 14 after 6 elapsed |
| Revision on 5 November 2021 | Returned success with 0/0 | Returned 2 and explained the closure. Planning still worked |
| Notice after acceptance | Returned CACHED with no notice event | Recorded NOTICE_CONFLICT and returned 2. Missing and damaged copies retained the accepted history |
| UDiFF headers in a November 2021 archive | Accepted | Held for schema review. Also checked legacy headers on 8 July 2024 |
| Malformed and shared EQ identifiers | Accepted | Held for identity review. A ticker change between days passed |

The old fixtures used short placeholders. We replaced them with synthetic
ISINs and checked the validator against fixed examples too. For unchanged
older files flagged by the new checks we confirmed that the original bytes
survived review and acceptance of a corrected version.

From the repository root, `python -m pytest -q data/tests` passed 33 tests
before editing and 65 after editing, with no failures. `python -m pip check`
found no broken requirements. The 1,000-symbol floor remains provisional.
We have no new evidence on zero-volume rows, non-EQ blanks, traded-value
units, schema exceptions or exchange publication and revision practices.
