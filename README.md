# Singularity_NW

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
