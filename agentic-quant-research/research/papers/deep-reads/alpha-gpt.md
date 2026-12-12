# Alpha-GPT (2023) and Alpha-GPT 2.0 (2024): deep read

**Abstract only.** Read on 2026-12-12. I read only the two abstracts (SciSpace records) and a search-engine summary of the revised first paper. Scite holds no full text, and arxiv.org, ar5iv and aclanthology.org were unreachable from this machine. Anything marked "search summary" is second-hand; check it against the PDF.

## Citation and link (verified)

- Wang, S., Yuan, H., Zhou, L., Ni, L. M., Shum, H.-Y., & Guo, J. *Alpha-GPT: Human-AI Interactive Alpha Mining for Quantitative Investment.* arXiv:2308.00016, posted 31 Jul 2023: https://arxiv.org/abs/2308.00016. Also indexed as an EMNLP 2025 demo paper, DOI 10.18653/v1/2025.emnlp-demos.14: https://aclanthology.org/2025.emnlp-demos.14. Indexers spell the first and third authors' names differently.
- Yuan, H., Wang, S., & Guo, J. *Alpha-GPT 2.0: Human-in-the-Loop AI for Quantitative Investment.* arXiv:2402.09746, 15 Feb 2024: https://arxiv.org/abs/2402.09746. Preprint only; its abstract carries the footnote "Draft. Work in progress".

Both confirmed in SciSpace, Scite and web search.

## What they did

**Alpha-GPT (abstract).** Proposes human-AI interaction as a way to mine alphas: a prompt-engineering framework on a large language model, and a system that turns a researcher's trading idea into formulaic alphas. It positions itself against hand-crafted factors and genetic-programming search. Search summary of the revised version: four questions. Do generated expressions match the input idea? Does an algorithmic search layer improve the model's seed alphas? Can the user steer the search? Can the system explain its alphas?

**Alpha-GPT 2.0 (abstract).** Extends the human-in-the-loop idea from alpha mining to the modelling and analysis phases of the pipeline. Search summary: a multi-agent system.

Not seen for either: data, market, sample period, language model, or number of candidates evaluated.

## Reported results

- Alpha-GPT, original abstract: no numbers. Effectiveness is shown "via a number of alpha mining experiments".
- Alpha-GPT, revised abstract (search summary, not read by me): reported by the authors, a top-10 rank among more than 41,000 teams in the WorldQuant International Quant Championship 2024. Sample period, market and trading costs: not seen.
- Alpha-GPT 2.0: the abstract reports no quantitative result.

## What the evidence does and does not support

- **Leakage.** Any language model has read the public factor literature, so a formula that backtests well on history before its training cutoff may be recall, not discovery. Neither abstract mentions a control.
- **Costs and sample length.** Not visible; treat as unreported.
- **Multiple testing.** Neither abstract mentions a trial count, deflated Sharpe or overfitting probability. A system that generates and searches many expressions needs all three.
- **Baselines.** Genetic programming is named as the contrast; I saw no comparison numbers.
- **Competition rank.** One outcome, with a human in the loop. It cannot separate the system from its operator, and I did not check the contest's scoring rules.
- **Replication.** No code release or independent replication found (search not exhaustive). Version 2.0 is a self-declared draft.

What I read supports "this is a workable system design". It does not support any claim of out-of-sample, net-of-cost alpha.

## What to test or replicate in the aqr harness

An equal-budget seed ablation: their second question, with trial accounting. Run four arms of 200 ledger trials each, on the same `split_panel` cut with `cost_bps=5`:

1. `RandomGrammarProposer`
2. `EvolutionaryProposer`
3. `LLMProposer` alone
4. `LLMProposer` seeds refined by `EvolutionaryProposer`

Log every evaluation in `TrialLedger`. On the untouched test slice, report per arm: net long-short Sharpe, `deflated_sharpe` using `effective_n_trials`, `pbo_cscv` over the arm's trial-return matrix, and a `stationary_block_bootstrap_ci` on the Sharpe difference against arm 2.

Leakage control: compute `signal_correlation` of each model seed against the `ClassicFactorProposer` set, and report the share above 0.7 (absolute) as the recall rate.

Decide beforehand: if the difference interval contains zero, "model seeds help" is not supported here.

Caveat: the bundled panel (2013-02-08 to 2018-02-07, survivor-only S&P 500) lies entirely inside any current model's training data, and a one-year test slice gives a standard error near 1.0 on an annualised Sharpe.

## Open questions

- What data, period, language model and costs do the PDF's experiments use?
- How many expressions were evaluated per reported alpha?
- Does the model arm beat genetic programming at an equal evaluation budget?
- Who scores idea-to-expression "consistency", and how?
- Does version 2.0 contain any experiment at all?
