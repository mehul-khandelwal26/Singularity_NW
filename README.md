# Singularity_NW

We're building a backtesting system for Indian equities for the Genesis
Singularity track. The first step is to reconstruct what we could have
selected using information available on 30 November 2021.

We plan to select 20 stocks each from the NIFTY 100, NIFTY Midcap 150 and
NIFTY Smallcap 250. We'll use historical index weights, industry constraints
and median daily traded value over the preceding 60 sessions, including
30 November. The target price history runs from 19 December 2020 to
18 December 2026. The first year gives indicators time to warm up.

## What works today

The Python downloader plans trading sessions, checks original NSE ZIPs
and keeps a local record of accepted files and proposed corrections.
You can run the offline tests without market data.

We chose TejHQ's unadjusted yearly files for historical coverage after
comparing three dates with the original NSE reports. We've tested those
files separately. We've defined a common raw observation format and
shared EQ checks. The Parquet importer, stock selection,
cleaning, corporate-action adjustments and backtester are still ahead.

- [Run the downloader and see the source comparison](data/README.md)
- [Data quality decisions and open questions](data/EDGE_CASES.md)
- [Independent validation log](VALIDATION.md)

## Licensing

Our code and documentation use the [MIT License](LICENSE.md).
Market data is excluded. See [data sources and usage](DATA_LICENSE.md).
