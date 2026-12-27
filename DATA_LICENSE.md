# Market data sources and usage

The [MIT License](LICENSE.md) covers our software and documentation.
It grants no rights to third-party market data. This repository provides
the code and synthetic test inputs. Anyone running it with real data
must obtain their own copies under the applicable terms.

| Source | What we use | Terms and attribution |
| --- | --- | --- |
| [National Stock Exchange of India (NSE)](https://www.nseindia.com/all-reports) | Original cash-market Bhavcopies supply prices for the final 34 sessions (2 November to 18 December 2026) and support comparisons and permitted gap checks. The corporate action CSV corroborates overlapping notices and supplies the final nine notices. | [Website terms](https://www.nseindia.in/static/nse-terms-of-use) and [data policy](https://www.nseindia.in/static/market-data/nse-data-policy) |
| [TejHQ Indian Markets](https://huggingface.co/datasets/tejhq/indian-markets/tree/main/nse) | Unadjusted NSE prices, NSE action records and symbol history | [Dataset description and licence notes](https://huggingface.co/datasets/tejhq/indian-markets/blob/main/README.md) |

The [index reports and split evidence](data/FINDINGS.md#split-evidence)
are also third-party material. Keep mirror copies separate from original
exchange archives.

TejHQ describes personal and research use as free and says it cannot
grant exchange rights. Its code licence does not cover the data. Our
mentor approved this source for project work. That approval gives us
no permission to redistribute the underlying records.

## Working with the data

- Keep original ZIPs, Parquet files and the cache under `data/raw/`.
  Keep generated tables and exports under `data/processed/` or
  `data/exports/`. Keep the fixed `data/universe.csv` and generated
  `data/prices.csv` local too.
- For each input, record the provider, URL, retrieval date, available
  dates, provider revision when available and SHA-256 checksum. Keep
  the original files unchanged so a later revision can be compared.
- Use the [offline import instructions](data/README.md) for permitted
  NSE archives. The website terms restrict automated collection.
  A working download link does not grant bulk access.
- Keep market records out of commits, releases, public demos and
  downloadable build artifacts. Check source permissions before sharing
  derived datasets, index constituents, corporate actions or price history.
  Use synthetic examples for public demos unless publication is permitted.
