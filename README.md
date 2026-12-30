# Singularity_NW

## NexusWeave submission

On 30 December 2026, NexusWeave passed **4 of 6 parts** on Event Horizon.
Project files, Docker image, backtester and strategy passed all 30 checks
across those parts. See the [official results and tested revision](VALIDATION.md#official-horizon-results-on-30-december-2026).

[horizon.yaml](horizon.yaml) lists the evaluator commands. The
[Dockerfile](Dockerfile) supports the Python strategy and backtester.
The exchange and bot commands remain placeholders. The historical NSE
study runs separately with licensed data.

Run these checks from the repository root in PowerShell with Docker running.

```powershell
docker build -t nexusweave -f Dockerfile .
docker run --rm --network none --cpus 2 --memory 4g -v "${PWD}/backtester/tests/test_submission.py:/check.py:ro" nexusweave python /check.py
```

Without Docker, run `python backtester/tests/test_submission.py` for the
synthetic command test. It checks the output columns, allocation limits,
earlier weights after removing later dates and a new ticker, and the
closing balances after a purchase and a partial sale.

Run `python -m strategy.main --data prices.csv --out weights.csv` on a
[seven-column scenario](backtester/WEIGHTS.md). The submission uses the
fixed blend of three- and ten-close signals. It skips the study's yearly
model selection and volatility scaling. Each supplied date and ticker
pair gets a weight, zero while history is insufficient. Each position
is capped at 20% and unused funds remain in cash.

Replay the targets with
`python -m backtester.main --prices prices.csv --weights weights.csv --cash 1000000 --cost 0.001 --out build/equity.csv`.
The [Horizon replay](backtester/README.md#horizon-backtest) holds fractional
shares between rebalances and writes `date,equity`. The
[intraday comparison](backtester/README.md#local-intraday-comparison)
keeps the original whole-share reports.

Keep the login code and market prices outside the ZIP. Check the branch
before downloading from GitHub. The ZIP must be at most 50 MB with
`horizon.yaml` at the root or one folder down. Check the online results
separately from local tests.

Codex assisted with the submission configuration, strategy interface,
shared CSV helper extraction, tests and documentation.

## Project overview

We're building a backtester for Indian equities for the Genesis Singularity
track. We fixed a universe of 60 stocks using the November 2021 NIFTY
reports and 60 trading sessions of liquidity data. Each of the NIFTY 100,
Midcap 150 and Smallcap 250 contributes 20 stocks.

## What works today

- We can read unadjusted TejHQ prices, check them against the NSE trading
  calendar and compare individual dates with original Bhavcopy ZIPs.
- We can reproduce the stock list from the historical reports. We assume
  those reports were public by 19 December 2021. Their publication date
  remains unverified, so the selection carries a risk of look-ahead bias.
- We audit [corporate actions](data/README.md#corporate-actions-and-dated-identities) against dated security histories.
  We can [adjust prices and volume](data/README.md#share-adjustments) for verified splits and bonuses through a chosen date.
- We can calculate [portfolio entitlements](data/README.md#portfolio-events)
  for hypothetical holdings and check prices for securities received outside
  the original universe.
- The [offline rebuild](data/README.md#rebuild-the-dataset) checks historical
  coverage, explains gaps and publishes local EQ prices. The
  [market interface](data/README.md#query-a-session) supplies raw rows,
  dated adjustments, trading restrictions and indicator readiness.

The [Python backtester](backtester/README.md) runs the Week 1 exercises,
tracks cash and positions, and compares trading costs across the 60 stocks.
The [daily weight runner](backtester/WEIGHTS.md) produces next-session
targets capped at 20% per stock. See the [study results](backtester/FINDINGS.md)
and the [core retest](VALIDATION.md#core-retest-on-30-december-2026).
Simulated trades stay separate from the price export.

The target period is 19 December 2020 through 18 December 2026. The first
year provides indicator history before evaluation starts on
19 December 2021. The pinned TejHQ files cover the first 1,453 sessions.
Verified NSE Bhavcopies supply the final 34 through 18 December 2026.

## Where to start

- [Pipeline findings and open questions](data/FINDINGS.md)
- [Setup, offline tests and pipeline commands](data/README.md)
- [Edge cases and how the code handles them](data/EDGE_CASES.md)
- [Independent validation log](VALIDATION.md)

## Licensing

Our code and documentation use the [MIT License](LICENSE.md).
Market data is excluded. See [data sources and usage](DATA_LICENSE.md).
