# Agentic AI for quantitative finance research: a critical synthesis

Compiled 2026-12-12 from the 69 verified papers in [papers.md](papers.md). Every number below is what the authors report, unless I say otherwise. Most details come from abstracts, index records and full-text excerpts, not from PDFs read end to end.

## (a) A taxonomy of agent architectures

Almost every system in this literature is a version of one loop: **propose, implement, evaluate, reflect.** The systems differ in what the loop searches over, what controls the search, and what is remembered between rounds.

**1. What is searched.**
- *Formulaic alphas*: expressions over price and volume fields. Examples are [Alpha-GPT](https://arxiv.org/abs/2308.00016), [FAMA](https://aclanthology.org/2024.findings-acl.233), [AlphaAgent](https://arxiv.org/abs/2502.16789), [Chain-of-Alpha](https://arxiv.org/abs/2508.06312) and [LLM+MCTS](https://arxiv.org/abs/2505.11122).
- *Alphas as code*: [CogAlpha](https://arxiv.org/abs/2511.18850), the closest finance analogue to [AlphaEvolve](https://arxiv.org/abs/2506.13131).
- *Factors and models together*: [RD-Agent(Q)](https://arxiv.org/abs/2505.15155).
- *Whole research pipelines*: [AutoScientist-Quant](https://arxiv.org/abs/2608.28632) also chooses libraries and models.
- *Trading decisions directly*: [TradingAgents](https://arxiv.org/abs/2412.20138), [FinMem](https://arxiv.org/abs/2311.13743), [FinCon](https://arxiv.org/abs/2407.06567) and [FinAgent](https://arxiv.org/abs/2402.18485).
- *Selection from an existing factor pool*: [Alpha-R1](https://arxiv.org/abs/2512.23515).

**2. Who proposes and who criticises.**
- *Role-play societies* copy an investment firm: analysts, a bull/bear debate, a trader and a risk desk ([TradingAgents](https://arxiv.org/abs/2412.20138), [HedgeAgents](https://arxiv.org/abs/2502.13165), [QuantAgents](https://arxiv.org/abs/2510.04643)).
- *Manager-analyst hierarchies* pass distilled "beliefs" downward ([FinCon](https://arxiv.org/abs/2407.06567)).
- *Contest designs* fund only the agents that scored well recently ([ContestTrade](https://arxiv.org/abs/2508.00554)).
- *Proposer-critic pairs* use an LLM judge for hypothesis-factor alignment ([AlphaAgent](https://arxiv.org/abs/2502.16789)).

**3. Search controller.**
- Plain iterative refinement ([Chain-of-Alpha](https://arxiv.org/abs/2508.06312)).
- Genetic programming seeded by the LLM ([Alpha-GPT](https://arxiv.org/abs/2308.00016)).
- RL with LLM injections ([hybrid LLM+AlphaGen](https://doi.org/10.1007/s11704-025-41061-5)).
- MCTS ([Alpha Jungle](https://arxiv.org/abs/2505.11122)).
- Evolution over whole trajectories ([QuantaAlpha](https://arxiv.org/abs/2602.07085)).
- Bandit scheduling ([RD-Agent(Q)](https://arxiv.org/abs/2505.15155)).
- Budget-aware improve/combine/pivot/stop control ([AutoScientist-Quant](https://arxiv.org/abs/2608.28632)).

**4. Memory.** Options include layered memory scored by recency, relevance and importance ([TradingGPT](https://arxiv.org/abs/2309.03736), [FinMem](https://arxiv.org/abs/2311.13743)), stores of past trajectories ([FAMA](https://aclanthology.org/2024.findings-acl.233)'s Chain-of-Experience) and self-growing knowledge bases ([QuantAgent](https://arxiv.org/abs/2402.03755)). Note that every memory which stores backtest outcomes leaks information from the evaluation window into later proposals.

**5. Tools and evaluator.** The evaluator is the backtest engine, usually Qlib, plus metrics such as IC, ICIR, Sharpe and drawdown. Two design choices have the most effect on how far results can be trusted:
- *Fixed, tested tools versus free-form code.* [QRAFTI](https://arxiv.org/abs/2604.18500) reports that chained tool calls beat free-form code generation. [Gencay](https://arxiv.org/abs/2608.27734) uses tools that cannot express look-ahead at all.
- *Whether the feedback window is separate from the reported window.* Only [AutoScientist-Quant](https://arxiv.org/abs/2608.28632) and [Gencay](https://arxiv.org/abs/2608.27734) separate them explicitly.

## (b) What is established and what is hype

**Fairly well established:**

1. **Backtests run before the LLM's training cutoff are contaminated.**
   - Models recall exact pre-cutoff economic values, ignore instructions to forget the future, and reconstruct masked entities ([Lopez-Lira, Tang & Zhu](https://arxiv.org/abs/2504.14765)).
   - Look-ahead bias explains much of commercial LLMs' earnings-prediction skill ([Levy, JAR 2026](https://doi.org/10.1111/1475-679x.70058)).
   - Re-implemented on one backbone, five well-known trading agents lost 51-62% of their Sharpe ratio once moved past the cutoff ([Profit Mirage](https://arxiv.org/abs/2510.07920)).
   - One important qualification: for news *embeddings* fed into a regression, point-in-time models match a larger leaky model, so the bias there looks modest ([He et al., JFE 2026](https://doi.org/10.1016/j.jfineco.2026.104374)). How large the leakage is depends on the application.
2. **Published LLM trading agents do not beat buy-and-hold under honest tests.**
   - Over two decades, FinMem and FinAgent show no significant alpha ([FINSABER](https://arxiv.org/abs/2505.07078)).
   - After the cutoff, top agents earned about 2% in four months and every agent lost to the passive benchmark in the downturn window ([StockBench](https://arxiv.org/abs/2510.02209)).
   - Flagship models lost money in live trading ([DeepFund](https://arxiv.org/abs/2505.11065)).
   - A seed-varied rerun of TradingAgents trailed buy-and-hold in the same stock (Koviazin et al., listed under Further reading).
3. **Under a common protocol, independent re-runs do not reproduce the ranking of LLM alpha miners.** [FactorBench](https://arxiv.org/abs/2610.06947) finds that no paradigm dominates and that all 76 execution failures happened in LLM pipelines. [AutoScientist-Quant](https://arxiv.org/abs/2608.28632) finds most agentic baselines lose money after costs.
4. **General capability does not predict trading.** LMArena rank correlates with returns at 0.054 for stocks ([LiveTradeBench](https://arxiv.org/abs/2511.03628)). StockBench and [AI-Trader](https://arxiv.org/abs/2512.10971) say the same.
5. **LLMs generate factors well but judge them poorly.** Papers citing [AlphaBench](https://iclr.cc/virtual/2026/poster/10008434) report near-random zero-shot ranking of factors. This is a reason to keep a numerical evaluator in the loop.

**Plausible but not established:**
- Agent *architecture* matters more than the backbone model ([Agent Market Arena](https://arxiv.org/abs/2510.11695)). The evidence is a visual comparison over two months.
- Fine-grained task decomposition helps ([Miyazaki et al.](https://arxiv.org/abs/2602.23330)). This is the best-controlled system paper: 50 trials, a Mann-Whitney test and a window chosen after the cutoff. Even so, the edge comes mostly from the technical agent, and removing some agents *raised* the Sharpe ratio.
- Live LLM stock recommendations carry a signal ([Signal or Noise](https://arxiv.org/abs/2604.17327)). It is significant against a random-portfolio null in one cohort (p = 0.003) and not in the other (p = 0.17), and the authors are the system's vendor.

**Hype:**
- Sharpe ratios of 3-8 from a few months on a few mega-caps.
- "~300% in three years" backtests inside the backbone's training window ([QuantAgents](https://arxiv.org/abs/2510.04643), [HedgeAgents](https://arxiv.org/abs/2502.13165)).
- QuantaAlpha's indexed v1 claims: IC 0.15, 27.75% ARR, "can support production trading" ([QuantaAlpha](https://arxiv.org/abs/2602.07085)). Independent re-runs show sign reversals. Lower revised figures are rumoured but were not verified in this session.
- On the research-automation side, [AI Scientist](https://arxiv.org/abs/2408.06292)-style claims of near-human quality rest on the system's own LLM reviewer. An independent test found 42% of experiments failed from coding errors (Beel et al., under Further reading).

## (c) Recurring methodological failures

1. **Look-ahead through LLM memorisation.** Common fixes fail: date instructions, masking company names ([Glasserman & Lin](https://arxiv.org/abs/2309.17322) introduced masking, and later work shows it can be reversed) and "the LLM only proposes formulas". A factor proposer can still remember *which kinds* of factor worked on A-shares in 2017-2020. [RD-Agent(Q)](https://arxiv.org/abs/2505.15155)'s reported test window falls before its backbones' cutoffs. [AlphaAgent](https://arxiv.org/abs/2502.16789), [CogAlpha](https://arxiv.org/abs/2511.18850) and [Alpha Jungle](https://arxiv.org/abs/2505.11122) all test on 2021-2024. One audit counts it: among 51 papers not known to test after the cutoff, 98% had no leakage control (Zhang 2026 audit, under Further reading).
2. **Loop leakage.** The feedback window is the same as the reporting window. AutoScientist-Quant reports this, plus two look-ahead bugs in evaluation code reused across agentic pipelines.
3. **No multiple-testing deflation.** GP, MCTS, evolution and contests all evaluate hundreds or thousands of candidates. Almost no paper keeps a trial ledger or reports a [Deflated Sharpe](https://papers.ssrn.com/abstract=2460551) or [PBO](https://papers.ssrn.com/abstract=2326253). [Gencay](https://arxiv.org/abs/2608.27734) is the exception, and even there every LLM-found strategy fails. The same paper shows that a leaky oracle with Sharpe 35 *passes* DSR and PBO, so deflation cannot replace structural leakage control.
4. **Tiny samples.** Examples: one year on SSE 50 ([Automate Strategy Finding](https://arxiv.org/abs/2409.06289)), six months behind a Sharpe of 4.03 ([Alpha-R1](https://arxiv.org/abs/2512.23515)), and 40-80 trading days in the live benchmarks. The Zhang audit gives a median test window of 12 months.
5. **No costs.** About half of trading papers deduct no costs (Zhang audit). LiveTradeBench and StockBench say outright that they do not model fees. The [Lopez-Lira & Tang](https://doi.org/10.2139/ssrn.4412788) signal is concentrated in small stocks and bad news, exactly where costs and short-sale limits bite.
6. **Survivorship and fixed universes.** Survivorship bias is mentioned in 1.2% of 164 papers ([Kong et al.](https://arxiv.org/abs/2602.14233)). Even FactorBench uses a fixed CSI 300 subset.
7. **Unreported run-to-run variance and unstable versions.** Results change across seeds and across arXiv versions. QuantaAlpha's numbers changed across revisions, and TradingAgents' relayed table is internally inconsistent.
8. **Beta presented as alpha.** StockBench's regime split and KTD-Fin's return decomposition (Further reading) suggest that agent returns are largely market and style exposure.

## (d) Open research problems

1. Leakage-free proposers. Can point-in-time models ([ChronoGPT](https://doi.org/10.1016/j.jfineco.2026.104374) and successors) serve as factor proposers without losing too much capability? How much quality does a vintage model give up?
2. Deflation for adaptive search. DSR and PBO assume exchangeable trials, but an agent's trial k depends on trials 1 to k-1. We need effective-trial-count estimators for LLM search trajectories.
3. Measuring memorisation of *strategy classes*, not just facts: does the model "know" that low-volatility worked in 2010-2020?
4. Allocating the search budget under honest accounting. [From Search to Research](https://arxiv.org/abs/2609.35559) finds parallel search beats sequential, but does this survive trial deflation?
5. Reliable LLM critics. If judges are near random at ranking factors, what should the critic in a proposer-critic loop actually do?
6. Execution realism for agent portfolios: turnover, capacity, borrow and market impact.
7. Live, long-horizon, multi-seed benchmarks with power calculations, so that "no edge" becomes an informative null.

## (e) Eight testable projects for 2-6 weeks with public data

Default data: daily US equity prices from a free vendor (Yahoo Finance via `yfinance`, or Tiingo's free tier), SEC EDGAR, FRED, GDELT headlines, the Ken French data library, and Qlib's public A-share dataset. Every project should keep a trial ledger and report a Deflated Sharpe ratio.

**1. Probe whether models memorise strategy classes.**
- *Hypothesis:* an LLM asked which of a list of well-known anomalies (value, momentum, low-vol, profitability and so on) earned positive long-short returns in a named past year does better than chance before its cutoff and at chance after it.
- *Data:* Ken French factor returns, one row per factor-year.
- *Method:* prompt two or three models across years, score accuracy against the realised sign, and compare before and after each cutoff with a permutation test.
- *Falsified if:* pre-cutoff accuracy is not significantly above post-cutoff accuracy at the 5% level.

**2. Deflate an open-source miner with a trial ledger.**
- *Hypothesis:* the best factor from an RD-Agent(Q) or AlphaAgent run has a DSR below 0.95 on a sealed window after the cutoff.
- *Data:* Qlib CN data, with mining restricted to dates before the backbone's cutoff and a holdout after it.
- *Method:* log every evaluated factor, then compute DSR (effective N from the factor correlation matrix) and PBO via CSCV.
- *Falsified if:* DSR > 0.95 and PBO < 0.2 on the holdout.

**3. Test the LLM as a factor judge.**
- *Hypothesis:* the LLM's predicted ranking of 200 candidate factors has a Spearman correlation with realised out-of-sample RankIC that is not significantly above zero.
- *Data:* Alpha101/158-style formulas computed on US daily data.
- *Method:* ask the model to rank factors from their formula and a description, then compare with RankIC on a post-cutoff year, using a bootstrap confidence interval.
- *Falsified if:* the lower bound of the 95% CI is above 0.1.

**4. Separate beta from alpha in a trading agent.**
- *Hypothesis:* daily returns of an open-source TradingAgents run on 20 DJIA stocks after the cutoff have no significant alpha after controlling for Fama-French five factors plus momentum.
- *Data:* prices, news and factor returns.
- *Method:* five seeds, a regression with Newey-West errors, and a power calculation stated in advance (minimum detectable alpha).
- *Falsified if:* alpha t > 2 in pooled seeds and the result holds at x2 costs. If the minimum detectable alpha is unrealistically large, report the test as underpowered and not as a null.

**5. Compare run-to-run variance with design effects.**
- *Hypothesis:* the variance across seeds of one agent configuration is as large as the variance between configurations (backbone or prompt).
- *Data:* the same as project 4.
- *Method:* 3 configurations x 10 seeds, then a one-way ANOVA and an intraclass correlation.
- *Falsified if:* the between-configuration F-test gives p < 0.01 with ICC > 0.5.

**6. Find the cost break-even of LLM-mined factors.**
- *Hypothesis:* most LLM-mined factors (released in open repositories, or re-mined) stop paying at round-trip costs between 10 and 20 bp.
- *Data:* Qlib CN or US daily data.
- *Method:* turnover-aware top/bottom-quintile portfolios with costs swept from 0 to 50 bp, as in FactorBench, recording each factor's break-even cost.
- *Falsified if:* more than half the factors keep a positive net Sharpe at 20 bp.

**7. Run spanning tests against the known factor zoo.**
- *Hypothesis:* most "novel" LLM factors are spanned by Alpha101 and published anomaly factors.
- *Data:* the same as project 6, plus Ken French factors.
- *Method:* regress each new factor's long-short returns on the zoo and apply a t > 3 hurdle in the spirit of Harvey, Liu and Zhu.
- *Falsified if:* more than 20% of factors keep t > 3 alpha.

**8. Check whether search scaling survives deflation.**
- *Hypothesis:* the apparent gain from larger search budgets (10, 30 or 100 candidates; parallel versus sequential) disappears after deflating by trial count on a sealed holdout.
- *Data:* the same as project 2.
- *Method:* a fixed generate-and-refine loop at each budget, three seeds, holdout DSR versus budget.
- *Falsified if:* holdout DSR rises monotonically with budget and the difference between the largest and smallest budget has a bootstrap CI that excludes zero.

## (f) Recommended reading order (12 papers)

1. [Lopez-Lira & Tang, Can ChatGPT forecast stock price movements?](https://doi.org/10.2139/ssrn.4412788): the founding result.
2. [Glasserman & Lin, look-ahead bias in GPT sentiment](https://arxiv.org/abs/2309.17322): the first leakage diagnostic.
3. [Lopez-Lira, Tang & Zhu, The Memorization Problem](https://arxiv.org/abs/2504.14765): why the common fixes fail.
4. [He, Lv, Manela & Wu, Chronologically Consistent LLMs](https://doi.org/10.1016/j.jfineco.2026.104374): the constructive fix.
5. [Bailey & Lopez de Prado, Deflated Sharpe Ratio](https://papers.ssrn.com/abstract=2460551), read together with [PBO](https://papers.ssrn.com/abstract=2326253).
6. [TradingAgents](https://arxiv.org/abs/2412.20138): the archetype trading-agent architecture.
7. [FINSABER](https://arxiv.org/abs/2505.07078): the long-horizon reality check.
8. [Profit Mirage](https://arxiv.org/abs/2510.07920): the drop in performance after the cutoff.
9. [AlphaAgent](https://arxiv.org/abs/2502.16789): the archetype alpha miner.
10. [RD-Agent(Q)](https://arxiv.org/abs/2505.15155): the codebase you will probably build on.
11. [FactorBench](https://arxiv.org/abs/2610.06947): an independent, cost-aware re-run.
12. [Gencay, What survives honest evaluation?](https://arxiv.org/abs/2608.27734): the evaluation protocol to copy.
