# Overnight valuation of the original 60 stocks

The study buys five shares of each original stock on 20 December 2021.
Initial cash is INR 1,000,000. The entry fee is 0.1%. Cash after entry is
INR 603,022.17 and earns no interest. Positions remain invested through
18 December 2026. The model never sells a claim or spends estimated income.

## Reading the output

Use the files under `build/study/hold_all/`. The strict `equity.csv` leaves
uncertain balances blank. The economic estimate in `modeled_equity.csv`
adds the following components without changing the order ledger.

| Ending component | INR |
| --- | ---: |
| Cash after purchases | 603,022.17 |
| Continuing original holdings | 562,302.75 |
| Original gross dividend accruals | 19,117.65 |
| Whole successor claims | 19,029.71 |
| Fractional proceeds estimate | 3,529.86 |
| Gross dividends on successor units | 961.50 |
| Total | 1,207,963.64 |

The stale amount is already included in the original holdings. It is shown
separately for sensitivity checks. Withdrawn, BE and unlisted assets never
become eligible for simulated trades. The model is retrospective. It cannot
provide trading signals, proof of demat credit or exact tax-adjusted receipts.

## Ten claims

Original legal terms and source dates are in
[portfolio evidence](../data/portfolio_evidence.csv). The model assumes
continuous record eligibility. It values an economic claim at the quoted
price of its target ISIN, including BE prices, even while delivery remains
unverified. It keeps the three retired predecessors out of subsequent marks.
See `ending_claims.csv` for the ten rows and `claim_marks.csv` for their history.

| Origin | Result for five shares | Fraction policy |
| --- | --- | --- |
| Mindtree | 3 LTI plus 13/20 | December sale-month estimate |
| Reliance | 5 Jio Financial | None |
| Tata Coffee plantation | 5/22 Tata Consumer | Five units at INR 52.395 |
| Tata Coffee merger | 1 Tata Consumer plus 3/11 | Fifteen units at INR 20.812 |
| TV18 | 2 Network18 plus 39/43 | Pooled net average |
| Tata Motors | 5 TMCV | None |
| Vedanta | 5 each of VAML, VEDPOWER, VOGL and VISL | Four separate whole claims |

The three converted LTI units accrue income separately from the five existing
LTI shares. Successor dividends use whole units held before the ex-date.
The one whole Tata Consumer share produces no whole basic 1-for-26 right.
No voluntary subscriptions, withholding adjustments or tax refunds are assumed.

- [LTIMindtree's board report](https://www.ltimindtree.com/annual-report-html-2023/pdf/LTIMindtree_Stats.pdf#page=56)
  confirms a December 2022 trust sale and January 2023 distribution. The
  exact rate could not be established. The model uses 65% of the mean
  closing price from 5–30 December, giving INR 2,887.94. A trustee
  statement would be needed to replace this estimate with actual proceeds.
- [Tata Consumer's distribution report](https://www.tataconsumer.com/sites/g/files/gfwrlq316/files/2024-03/confirmation-of-distribution-of-proceeds-from-sale-of-fractional-shares-entitled-to-elligible-shareholders-of-erstwhile-tata-coffee-limited.pdf#page=3)
  gives separate rates for each leg. Apply them from 13 March 2024.
- [Network18's distribution report](https://nsearchives.nseindia.com/corporate/Shambhu_26122024171851_Network18_ReportFractionsharesACID2024.pdf#page=3)
  gives INR 18,985,671 across 254,110 shares. From 20 December 2024
  the model assigns 39/43 of the pooled average. Individual taxes may differ.

Prior to fixing each fraction the model marks it at the target close.
For a new demerger with no price, the model holds the parent’s last
cum-distribution close less its ex-date opening price as a temporary
estimate per parent unit. This can include unrelated price movement.
It prices Vedanta's four legs as one group until listing and replaces the
group with four quotes on listing day. No allocation between unlisted
companies is inferred. These estimates do not change pipeline diagnostics.

## Gaps and suspended trading

Of 1,169 unavailable original EQ marks, 253 use observed NSE BE closes
and 602 use SpiceJet BSE closes. Twelve IBREALEST marks use the previous
close during the weekly restriction. For SpiceJet, 295 sessions from
2 May 2023 through 5 July 2024 retain the 28 April 2023 NSE close because
the BSE dataset begins on 8 July 2024. This understates daily price
variation. Seven more sessions retain the [last BSE close](https://stockanalysis.com/quote/bom/500285/history/)
from 9 December 2026 after [trading was suspended](https://www.moneycontrol.com/news/business/spicejet-turnaround-bet-turns-sour-over-4-lakh-retail-investors-face-trading-freeze-14100845.html/amp).
The resulting INR 40.05 may be unrealizable. Each affected date, source,
price date and amount appears in `gap_marks.csv`.

## Verification and input integrity

The verifier compares the origin, event, leg, units, canonical fraction,
method and ISIN against each entitlement. Before listing, the single group
estimate has blank ISIN and fraction fields. On listing it is replaced by
the individual legs. The ending inventory must match the final marks.
The verifier independently prices fractions and checks carried quote dates,
source counts, stale amounts and the modeled valuation label.

The NSE dividend export, BSE Parquet files and 540-byte extension are
parsed from the bytes checked against size and SHA-256. Supporting NSE
history must also match the annual and archive hashes in the publication.
Integrity checks establish input identity. They cannot authenticate a
broker payment or establish realizability of a stale quote.

## Local inputs

Keep market data under the ignored `data/raw/` tree, subject to
[source permissions](../DATA_LICENSE.md). The local copies used for this
run are already present. On another machine, run `python -m backtester.bse`
to obtain the three pinned [TejHQ BSE files](https://huggingface.co/datasets/tejhq/indian-markets/tree/8fe79fc663f3a195573417f6c3cd66fe5e1795fb/bse).
The loader checks each digest and selects SpiceJet by ISIN INE285B01017.
For the remaining dates use the [BOM 500285 history](https://stockanalysis.com/quote/bom/500285/history/)
from 23 October through 9 December 2026. Save the 33 unadjusted closes as
`data/raw/overnight/500285.csv`, header `date,close`, ascending ISO dates,
two decimal places, UTF-8 without BOM and LF endings including the final
newline. The loader checks the pinned digest. The local JSON files document
retrieval. No third-party price files belong in Git.
