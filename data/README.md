# NSE cash-market data pipeline

Stage 1 provides a Python package and offline environment checks. The
downloader and its command-line interface have not been implemented.

## Setup

Use Python 3.11 or newer. Run these PowerShell commands from the repository
root. Calling the virtual environment's Python directly avoids activation.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r data/requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

Installation may require access to PyPI. The requirements include pytest
for testing, requests for future HTTP downloads and filelock for future
cache coordination. Windows also installs tzdata for the Asia/Kolkata
time zone. Other systems need an IANA time zone database or the tzdata package.

## Offline tests

```powershell
.\.venv\Scripts\python.exe -m pytest --collect-only -q data/tests
.\.venv\Scripts\python.exe -m pytest -q data/tests
```

Expect two tests in `data/tests/test_setup.py`. They check that Python
imports this checkout's `data.bhavcopy` package and can load the exchange
time zone. Neither test contacts NSE or requires market data. Add future
offline tests under `data/tests/` using filenames matching `test_*.py`.

Git ignores the local `.venv/`, Python and pytest caches, and `data/raw/`.
Reserve `data/raw/` for original reports and generated download records.
See [EDGE_CASES.md](EDGE_CASES.md) for planned data-quality checks.
