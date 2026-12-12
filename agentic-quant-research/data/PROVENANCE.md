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
  The conditioning is also stronger the earlier the date (a 2013 row is conditioned on five more
  years of survival, a 2017 row on months), so train, validation and test are not exchangeable.
  Index ADDITIONS do not fade the same way: names added in 2016-2017 are present for the whole
  window and usually rose before inclusion, so the test window still holds those run-ups.
  Neither effect is measured (no constituent history in the file).
* Prices and volumes are **back-adjusted for splits as of the end of the file**: a past price
  LEVEL embeds every later split of that ticker (AAPL before 2014-06-09 is the traded price
  divided by 7). Levels are therefore not point-in-time. The factor DSL only admits scale-free
  formulas (`aqr.dsl.is_scale_free`; the critic rejects the rest at the `scale` gate), which give
  the same signal on adjusted and unadjusted history.
* Prices are **not dividend-adjusted** (price returns, not total returns).
* The `min_obs=60` universe filter counts observations over the whole file (hindsight). It drops
  one ticker, APTV, whose 44 rows are the last 44 days of the file.
* Spin-offs and a few splits are unadjusted (e.g. EBAY 2015-07-20, NI 2015-07-02, BAX
  2015-07-01, DISCA/DISCK 2014-08-07, LNT 2016-05-19/20). All 13 daily moves above 35% are
  listed in `panel.meta["suspect_returns"]`; nothing is silently repaired.
* Five years / one market regime (a low-volatility bull market). Too short to say much about
  slow factors such as 12-1 momentum.
