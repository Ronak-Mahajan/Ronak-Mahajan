# FINSABER: Can LLM-based Financial Investing Strategies Outperform the Market in Long Run?

> **ABSTRACT ONLY.** Read 2026-12-12. Full text not opened (arxiv.org is blocked from this machine; Scite holds no full text). Read directly: the abstract and the authors' repository READMEs (`main`, `reproduce`). Items tagged *snippet* are search-engine extracts of the arXiv HTML: second-hand, and arXiv versions v1-v5 reportedly differ. Re-check against the PDF before quoting.

## Citation and link (verified)

Li, W. W., Kim, H., Cucuringu, M., & Ma, T. (2025). *Can LLM-based Financial Investing Strategies Outperform the Market in Long Run?* arXiv:2505.07078. Published at KDD 2026 (ACM), pp. 2711-2722 (Scite metadata); Datasets and Benchmarks Track, oral (repo README).

- https://arxiv.org/abs/2505.07078
- https://doi.org/10.1145/3770854.3785702
- Code: https://github.com/waylonli/FINSABER

Confirmed via web search, the Scite DOI record and the repository.

## What they did

- **Re-tested** (README): FinMem and FinAgent, on OpenAI models (*snippet*: gpt-4o-mini, plus a GPT-4o FinAgent variant). FinCon appears as a stock selector only.
- **Baselines** (README): buy-and-hold, SMA cross, WMA, Bollinger, ATR band, trend following, turn-of-the-month, ARIMA, XGBoost, FinRL.
- **Period** (README): 2004-01-01 to 2024-01-01, S&P 500 names; price, news, filings. Rolling test windows of size 1 and 2, step 1 (unit unstated); trainable baselines get 2 or 3 training years.
- **Universe, three tiers** (README): `selected_4` popular tickers; "selective" setups reusing the original papers' tickers; "composite" setups where a rule picks 5 names (random, momentum, low-volatility, FinCon selector).
- **Bias handling**: the abstract names survivorship and data-snooping bias; *snippet* adds look-ahead. **Not verified**: whether delisted or index-deleted names are in the data, and how look-ahead is blocked.
- **Trading costs: not verified.** FINSABER-2's README lists next-open execution, slippage and liquidity caps as later additions.

## Reported results

Reported by the authors; 2004-2024, S&P 500 names, costs unverified.

- Abstract: the "perceived superiority of LLM-based methods deteriorates" under longer, broader testing.
- *Snippet*, low-volatility composite setup: buy-and-hold has the best Sharpe (0.703) and annual return (7.898%); FinAgent Sharpe 0.241.
- *Snippet*: neither agent has significant alpha (all p > 0.34); FinAgent shows +6.57% alpha in one scenario only.
- *Snippet*, Sharpe by regime: FinAgent 0.12 bull, -0.38 bear; FinMem -0.19 and -0.97. Abstract: too conservative in bull markets, too aggressive in bear markets.

## What the evidence does and does not support

Supports: for these two agents, results from short windows and hand-picked tickers do not survive a 20-year window and rule-based ticker selection.

Does not support:

- "LLMs cannot find alpha." Two agents, one model family, long-only single-name timing.
- Any claim about cross-sectional long-short factors, which is what `aqr` produces. Timing versus buy-and-hold in 2004-2024 US large caps mostly tests cash drag against equity beta.
- "Zero alpha." p > 0.34 on 5-name portfolios is low power, not a null result.
- A clean out-of-sample test. My observation, not the paper's: the models' training data plausibly covers most of the period. That leak favours the agents, so the negative finding is conservative, but any positive cell is suspect.

## What to copy into the aqr harness's evaluation protocol

1. **Relabel current real-data results.** `data/all_stocks_5yr.csv` is 2013-2018, early-2018 members back-filled (per `data/PROVENANCE.md`): the setup this paper discredits. Nothing is promoted to the library on it alone.
2. **The universe is set by rule, never by the proposer.** Record the rule and seed in the ledger; each alternative universe tried is a trial.
3. **Three-tier report per candidate**: proposer's window, full history, random-subset universes. Promotion needs the last two.
4. **Baselines in the same engine at the same `cost_bps` and `delay`**: equal-weight universe, momentum, low-volatility. Compute `deflated_sharpe` on the excess over the best baseline.
5. **Regime split**: Sharpe and drawdown for bull and bear sub-periods, labels fixed before the run.
6. **Rolling windows, not one `split_panel` cut**: report the per-window Sharpe distribution and feed it to `pbo_cscv`.
7. **Every setup x window x universe cell counts** toward `n_trials` and `effective_n_trials`. Never quote the best cell.

## Open questions

- Does the dataset hold point-in-time membership, including delisted names?
- What costs, execution timing and position sizing did the paper's runs use?
- How many LLM seeds per cell, and how large is run-to-run variance?
- Was memorisation tested, for example with anonymised tickers or a post-cutoff window?
