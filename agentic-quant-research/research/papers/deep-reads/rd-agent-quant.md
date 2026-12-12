# Deep read: R&D-Agent-Quant (RD-Agent(Q))

**Status: abstract only.** Read 2026-12-12. arxiv.org and the NeurIPS site were unreachable here, so the paper body was not read. Read directly: a search summary of the abstract, the RD-Agent README, the repo's Qlib backtest template. Tags: **[secondhand]** = search snippets quoting the paper's tables; **[memory]** = recalled, not re-checked. Confirm both against the PDF before citing.

## Citation and link (verified)

Yuante Li, Xu Yang, Xiao Yang, Minrui Xu, Xisen Wang, Weiqing Liu, Jiang Bian. "R&D-Agent-Quant: A Multi-Agent Framework for Data-Centric Factors and Model Joint Optimization." arXiv:2505.15155 (q-fin.CP), 2025. NeurIPS 2025, DOI 10.52202/085713-3967, pp. 131781-131830; the proceedings URL names the Datasets and Benchmarks track (page not opened).

- https://arxiv.org/abs/2505.15155
- https://github.com/microsoft/RD-Agent

Existence confirmed by web search, Scite (arXiv and NeurIPS DOI records) and the README BibTeX.

## What they did

- **Method (abstract).** An LLM multi-agent loop that jointly optimises factors and models: a Research stage and a Development stage linked by feedback, with a multi-armed bandit scheduler choosing whether to work on factors or the model next.
- **Architecture [memory].** Five units: Specification, Synthesis, Implementation (the Co-STEER code agent), Validation, Analysis. New factors are de-duplicated by correlation against the current library.
- **Data, per the repo template** (`rdagent/scenarios/qlib/experiment/factor_template/conf_baseline.yaml`): Qlib China data, CSI 300, benchmark SH000300. Train 2008-01-01 to 2014-12-31, validation 2015-2016, test from 2017-01-01 (end date is a template variable; the paper's test ends 2020 [secondhand]). Label: `Ref($close,-2)/Ref($close,-1)-1`. Default model LightGBM.
- **Portfolio.** Qlib `TopkDropoutStrategy` (top 50, drop 5), long-only against the index, fills at the close, 9.5% price-limit filter.

## Reported results

All reported by the authors; China A-shares (CSI 300); test 2017-2020 [secondhand].

- Abstract and README: about 2x the annualised return of classical factor libraries with over 70% fewer factors; better than deep time-series models on a smaller budget; run cost "under $10".
- [secondhand] Best row, RD-Agent(Q) with o3-mini: IC 0.0532, ARR 14.21%, IR 1.74, MDD -7.42%. Factor-only: IC 0.0497, ARR 11.84%. Model-only: IC 0.0467, ARR 10.99%.
- **Costs.** The template charges 5 bps to open, 15 bps to close, 5 CNY minimum. Not confirmed: whether the headline ARR is net of these, and whether it is excess or absolute.

## What the evidence does and does not support

- **Leakage.** The 2017-2020 test window sits entirely before the training cutoff of any 2024-25 backend. The proposer has read about those years and about factor research tuned on this Qlib split, so nothing is out-of-sample for it.
- **Feedback window.** In the template the only backtest window starts at `test_start`. Unless the paper holds out a further period, the metrics fed back to the agents and the metrics reported cover the same window. Check this first.
- **Multiple testing.** No deflated Sharpe, PBO or trial-count correction appears in anything I read; loop, run and seed counts not seen.
- **Sample length.** About four years, one market. By my calculation (iid-normal approximation) an IR of 1.74 over four years has a standard error near 0.8, before any deflation.
- **Costs.** Fixed bps only, no impact model.
- **Baselines.** Static libraries get one look; the agent gets many. Not checked: whether an equal-budget random or evolutionary search is included.
- **Replication.** Code is public; no independent replication found (brief search). LLM runs are not deterministic.

## What to test or replicate in the aqr harness

**Equal-budget, anonymised-proposer comparison.** On `load_panel("real")` (S&P 500, 2013-02 to 2018-02, survivorship-biased, also pre-cutoff), run four arms with the same `Critic` and 200 ledger trials each, 5 seeds: `RandomGrammarProposer`, `EvolutionaryProposer`, `LLMProposer`, and `LLMProposer` on an anonymised panel (tickers shuffled, dates shifted). For each arm's best accepted factor report net `ls_sharpe` from `evaluate_factor` (`cost_bps` 5 and 15), `deflated_sharpe` using the ledger's `n_trials` and `sharpe_variance()`, `effective_n_trials`, and `pbo_cscv` over all trial return series. Touch the test split once (`mark_test_touched`). Pre-registered rule: the LLM earns its place only if it beats random on deflated Sharpe across seeds and the anonymised arm keeps most of the gain.

## Open questions

- Which split drives agent feedback: validation or test?
- How many loops and runs sit behind the headline row, and how dispersed are they?
- Does any result survive on data after the backend's cutoff?
- Does the bandit scheduler beat random alternation at equal budget?
