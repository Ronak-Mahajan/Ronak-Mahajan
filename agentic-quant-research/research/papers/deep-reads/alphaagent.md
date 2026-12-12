# AlphaAgent: deep-read note

**Read status: abstract only.** arxiv.org is unreachable here and Scite/SciSpace returned no full text. Everything below comes from the abstract and web-search summaries of the arXiv HTML (v1/v2). Written 2026-12-12.

## Citation and link (verified)

Tang, Z., Chen, Z., Yang, J., Mai, J., Zheng, Y., Wang, K., Chen, J., & Lin, L. (2025). *AlphaAgent: LLM-Driven Alpha Mining with Regularized Exploration to Counteract Alpha Decay.* arXiv:2502.16789 (v1 24 Feb 2025, v2 9 Jun 2025). https://arxiv.org/pdf/2502.16789

- Confirmed by web search (arXiv, dblp) and Scite records: DOI 10.48550/arxiv.2502.16789 and an ACM version, DOI 10.1145/3711896.3736838 (2025-08-03, pp. 2813-2822). Proceedings name not returned (probably KDD 2025, unverified).
- Code (per the paper): github.com/RndmVariableQ/AlphaAgent.

## What they did

- **Market and period:** CSI 500 (China) and S&P 500 (US), evaluated January 2021 to December 2024. Train/validation dates, data fields, backbone LLM: not confirmed.
- **Method:** an LLM agent loop states a market hypothesis, writes a formulaic factor, backtests it and feeds results back, with three regularizers on generation:
  1. *Originality*: AST similarity between the candidate and existing alphas.
  2. *Complexity*: structural limits on the expression tree (v2 also counts parameters).
  3. *Hypothesis alignment*: the formula must match its stated hypothesis.
- **Claim:** homogeneous, over-engineered factors crowd and decay; regularized exploration decays more slowly.

## Reported results

All reported by the authors, 2021-2024, read second-hand:

- Annual excess return 11.0% (IR 1.5; v2 table 1.488) on CSI 500 and 8.74% (IR 1.05; v2 table 1.0545) on S&P 500, described as after transaction costs; cost rates not found.
- IC 0.0212 (CSI 500) and 0.0056 (S&P 500); horizon not confirmed.
- Best baselines by annualized return: LSTM 4.96% (CSI 500), DeepSeek-R1 2.75% (S&P 500).
- Alpha158, GP and RSI factors reportedly decay to near zero; AlphaAgent's stay stable.
- "81% higher hit ratio" and about 30% fewer tokens; comparator not confirmed.

## What the evidence does and does not support

- **Leakage:** the whole test window precedes the paper (Feb 2025), so any LLM used very likely saw text covering most of it: no post-cutoff out-of-sample. The originality check screens formulas, not the model's knowledge of what worked.
- **Costs:** "after costs" is claimed; rates, turnover and A-share frictions (T+1, price limits, shorting) unconfirmed.
- **Sample length:** four years. IR 1.05 and 1.49 imply t of about 2.1 and 3.0 before selection. If the S&P 500 IC is daily (about 1,000 days), t = 2 needs IC volatility below about 0.09.
- **Multiple testing:** I found no trial count, deflated Sharpe or PBO. The best of 100 zero-skill trials over four years has an expected Sharpe near 1.3, comparable to the reported IRs. This applies only if loop feedback saw 2021-2024 data; check this first.
- **Baselines:** weak (under 5% and 3%); no evidence of equal search budget.
- **Replication:** Scite lists 92 citing publications with 0 supporting and 0 contrasting statements: cited, not independently confirmed. The repo README I fetched describes a CSI 1000/Tushare pipeline, not the paper's setup.

## What to test or replicate in the aqr harness

`Critic` already gates on `complexity` (one scalar, limit 25) and behavioural originality (`corr`, |rank corr| <= 0.7 against the library). Add two pre-registered rules that run before any backtest:

- `originality_ast`: largest common subtree between the canonicalised candidate and each reference-zoo expression (classic factors plus library), divided by candidate size; reject above a fixed cap. (My definition; the paper's formula is unread.)
- `n_params`: cap free windows and constants separately from node count.

**Experiment:** 2x2 ablation (each rule on/off), identical proposers, seeds and trial budget (500 proposals x 5 seeds). Log structural rejects in the ledger, not counted as evaluated. Compare per arm: accepted/evaluated, train-to-valid-to-test rank-IC shrinkage, deflated Sharpe of the combined library (ledger trial counts), PBO, and yearly test IC slope. Use `RandomGrammarProposer` as control: if the rules help it equally, the gain is the filter, not the LLM. Null: the rules move rejections earlier and leave shrinkage unchanged.

## Open questions

- Which split fed the loop's backtest feedback?
- Which LLM, and does performance hold after its cutoff?
- Does AST novelty predict low signal correlation, or do proposers just rewrite known alphas?
- How is hypothesis alignment scored?
