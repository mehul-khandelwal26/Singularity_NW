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
