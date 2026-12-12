# data/ -- cached market data (not tracked in git)

| file | source | content |
|------|--------|---------|
| `all_stocks_5yr.csv` | https://raw.githubusercontent.com/plotly/datasets/master/all_stocks_5yr.csv (mirror of the Kaggle "S&P 500 stock data" set by Cam Nugent) | daily open/high/low/close/volume, 505 tickers, 2013-02-08 .. 2018-02-07, 619,040 rows |

`aqr.data.load_panel("real")` downloads the file here on first use. `load_panel("auto")`
uses it when present/downloadable and otherwise falls back, loudly, to synthetic data.

Caveats (full text in the `aqr/data.py` module docstring and in `panel.meta`):

* **Survivorship bias.** The tickers are the S&P 500 members of early 2018, back-filled to
  2013. No delisted, acquired or index-deleted stock is present. Every result on this file is
  an optimistic bound, not an estimate of tradable performance.
* Prices are split-adjusted but **not dividend-adjusted** (price returns, not total returns).
* Spin-offs and a few splits are unadjusted (e.g. EBAY 2015-07-20, NI 2015-07-02, BAX
  2015-07-01, DISCA/DISCK 2014-08-07, LNT 2016-05-19/20). All 13 daily moves above 35% are
  listed in `panel.meta["suspect_returns"]`; nothing is silently repaired.
* Five years / one market regime (a low-volatility bull market). Too short to say much about
  slow factors such as 12-1 momentum.
