# Deep read: Kakushadze (2016), "101 Formulaic Alphas", as a benchmark library for the harness

Read on 2026-12-12, time-boxed. Tags say how each claim was checked: **[full text]** read in the paper's text this session, **[abstract]** abstract or database record only, **[snippet]** search-result summary only, **[run]** computed in this session, **[my arithmetic]** derived by me.

## Bottom line

- The paper is a catalogue with summary statistics, not a test. Its numbers are gross of costs, on proprietary WorldQuant data, for 4 January 2010 to 31 December 2013.
- I found no published study that re-tests the 101 formulas on later data. Later work uses them as a baseline or a prior, mostly on non-US markets. The harness would be producing that evidence, not checking itself against it.
- 46 of the 101 are translated below and machine-checked: 34 exact, 12 approximate. Another 16 could be written with the same tricks. The remaining 39 need an operator or field the DSL does not have.
- "Published hand-written" is the wrong label. Several formulas carry marks of automated search, so the comparison is machine-found versus published production formulas, not machine versus human.
- The harness defaults currently exclude most of the benchmark: only 7 of the 46 translations have depth 3 or less (the proposers' default `max_depth`), and 10 exceed the critic's `max_complexity` of 25.

## 1. Citation and link (verified)

Kakushadze, Z. (2016). 101 Formulaic Alphas. *Wilmott*, 2016(84), 72-81. https://doi.org/10.1002/wilm.10525

- Preprints: arXiv:1601.00991 (https://arxiv.org/abs/1601.00991) and SSRN (https://doi.org/10.2139/ssrn.2701346).
- Existence check: Scite returned the Wilmott record (DOI, issue 84, pages 72-81, dated 1 July 2016, abstract), the SSRN record and the arXiv record. SciSpace returned the same paper independently.
- What I could read: Scite served the SSRN version's text (22,756 characters). The body is complete. Appendix A is not: only Alpha#8 to Alpha#24 and the tail of the operator definitions survived extraction.
- Authorship: the Wilmott and arXiv records list Kakushadze alone. Scite's SSRN record adds Geoffrey J. Lauprete as second author. I did not resolve the difference.
- The formulas are "proprietary to WorldQuant LLC and are used here with its express permission" **[full text]**.

Where the formulas in this note come from:

1. The Scite full text, for #8 to #24.
2. A public reproduction of all 101: the comment lines of `101Alpha_code_1.py` in the GitHub repository `yli188/WorldQuant_alpha101_code` (https://github.com/yli188/WorldQuant_alpha101_code), downloaded this session. The "original formula" column of the table is copied from that file by script, with only whitespace collapsed.

The two sources agree on #8 to #24. #101 also matches a search-result quote of the arXiv PDF. So 17 of the 46 table rows are double-sourced (#8 to #20, #22 to #24, #101) and 29 rest on the public reproduction alone.

## 2. What the paper is and reports

**What it is [full text].**

- 101 formulas "that are also computer code", listed in Appendix A with the functions and inputs they use.
- Inputs are daily open, high, low, close, volume, close-to-close returns and vwap. One alpha uses market cap, and "a number" use an industry classification to neutralise. `adv{d}` is average daily dollar volume over d days.
- The paper says these are production signals: "80 of these alphas are in production as of this writing". It does not say which 80.
- Alphas are "delay-0" (traded at the time of the data they use, for example at the close) or "delay-1" (traded the next day). The paper gives only two examples: #101 is a delay-1 momentum alpha, and #42 is "essentially" a delay-0 mean-reversion alpha. There is no list.
- The stated use is combination: many faint alphas are merged into one "mega-alpha", and trades cross internally to save costs. The formulas are not presented as standalone strategies.

**What it reports [full text unless tagged].**

| Item | As reported |
|---|---|
| Sample | 4 January 2010 to 31 December 2013, 1,006 daily observations, WorldQuant proprietary data |
| Costs | None: figures are "exclusive of any trading or transaction costs, price impact, etc." |
| Holding period | Average holding period ranges from about 0.6 to 6.4 days, defined as 1 / T, where T is daily turnover |
| Turnover | Built from D (average daily dollar volume traded) and I (total long-plus-short investment). The defining equation did not survive extraction; T = D / I is my reading |
| Pairwise correlation | Mean 15.9%, median 14.3%, between the alphas' realised daily returns |
| Return versus volatility | Strongly related: R scales as V^X with X about 0.76; fitted line ln(R) = -3.509 + 0.761 ln(sigma) |
| Return versus turnover | "No statistically significant dependence" once volatility is in the regression |
| Turnover versus correlation | Turnover has "poor explanatory power" for pairwise correlations |
| Volatility versus turnover | Weak positive relation: ln(sigma) = -6.174 + 0.368 ln(T) |
| Per-alpha results | Table 1 gives distribution summaries only (Sharpe, turnover, holding period, cents-per-share, volatility, return, correlations). I could not read its numbers. A figure caption says the "extreme" outliers in Sharpe, volatility and return are the delay-0 alphas |

**Critical reading.**

1. It is not a test. There is no out-of-sample period, no cost model, and, in the text I could read, no result tied to an individual formula number.
2. Selection is unknown. The 101 were picked from a far larger pool by an unstated rule, and most were still in production, so they are survivors. The number of trials behind each formula cannot be recovered, so the paper's own Sharpe ratios cannot be deflated.
3. The set-up is not specified in the text I read: universe, neutralisation, weighting and position limits are absent. The only hint is a generic "e.g., 2,000 most liquid U.S. stocks" in the conclusions.
4. Many formulas show marks of automated search **[run: read in the reproduction]**:
   - No-op blends with fitted constants: #59 contains `((vwap * 0.728317) + (vwap * (1 - 0.728317)))`, which is just vwap. The same pattern appears in #66 and #89 (low) and #82 (open).
   - Redundant operations: `(rank(open) + rank(open))` in #62, `product(..., 1)` and `sum(..., 1)` in #29, `^1` in #33, `rank(rank(rank(...)))` in #31, and a doubled `indneutralize(..., IndClass.subindustry)` in #100.
   - From #58 on, most windows and weights have five or six significant digits (`8.93345`, `0.728317`).
5. Costs decide everything at these horizons. At the harness default of 5 bps per dollar traded, holding periods of 6.4 and 0.6 days imply a cost drag of about 2% and 21% of the book per year (252 x T x 5 bps) **[my arithmetic]**. A fast formula that fails net of costs on its own has not necessarily decayed; the paper never claimed it worked alone.
6. Because return tracks volatility so closely, ranking alphas by raw return mostly ranks their volatility. Compare on Sharpe or information coefficient.

## 3. Evidence since publication

**Direct evidence: none found.** Two literature searches (SciSpace, Scite) and two web searches turned up no study that reports, formula by formula, how the 101 perform after 2013 or after publication. The search was time-boxed, so this means "not found", not "does not exist".

**What does exist.**

- *Use as a baseline or prior in machine alpha mining.*
  - Li, Wei, Qi et al. (2026), "AlphaLedger", arXiv:2610.23744 (https://arxiv.org/pdf/2610.23744): lists "the 30 Alpha101-style formulas" among its baselines, on Chinese A-shares **[excerpt read; baseline numbers not read]**.
  - Vu, Pham and Tran (2026), SSRN (https://doi.org/10.2139/ssrn.6906675): feeds the 101 formulas to an LLM as a knowledge prior on Vietnamese stocks, and says the seeded system beats unconstrained generation **[abstract]**.
  - Wang and Ventre (2026), "FactorBench" (https://scispace.com/papers/factorbench-a-portfolio-aware-benchmark-for-automated-factor-tc24wx9550n6): about 5,000 mined factors from nine methods across five equity markets; no paradigm consistently dominates **[abstract; whether it includes the 101 not checked]**.
  - Wurker (2026), "Grounding Beats Search" (https://scispace.com/papers/grounding-beats-search-an-ablation-study-of-literature-qkkfhwpddrko): in an agentic alpha system, well-directed ideas mattered more than search intensity **[abstract]**.
  - Yu et al. (2023), "Generating Synergistic Formulaic Alpha Collections via Reinforcement Learning" (https://scispace.com/papers/generating-synergistic-formulaic-alpha-collections-via-3nezdvmm) **[abstract; its treatment of the 101 not checked]**.
  - AutoAlpha, arXiv:2002.08245: a search summary says it compares its factors with the 101 on information coefficient **[snippet only]**.
- *General evidence on decay.* Falck, Rej and Thesmar (2021), "Why and how systematic strategies decay", arXiv:2105.01380 (https://arxiv.org/abs/2105.01380) **[abstract]**. For anomalies published in academic journals, publication year alone explains 30% of the variance in out-of-sample Sharpe decay, and each later publication year adds 5 percentage points of decay. The number of operations needed to compute the signal, plus two outlier-sensitivity measures, add another 15%. This is about journal anomalies, not the 101, but it gives a prior: the long, fitted-looking formulas (#58 to #100) should decay most.
- *Short-horizon signals after costs.* A 2023 *Financial Analysts Journal* paper, "Beyond Fama-French Factors: Alpha from Short-Term Signals" (SciSpace lists Matthias X. Hanauer; https://scispace.com/papers/beyond-fama-french-factors-alpha-from-short-term-signals-58woymjn) **[abstract]**: a composite of short-term signals earns net alpha in a liquid universe with cost-aware trading rules, including out of sample and after publication. Again not the 101, but it shows that the net result depends on combination and trading rules.

**What this means for the harness.** There is no published number to reproduce. Treat the benchmark's result on your data as new evidence with its own uncertainty, not as a known answer.

## 4. Benchmark library

**Conventions used in every row.**

- `rank` becomes `cs_rank` and `Ts_Rank` becomes `ts_rank`. Both DSL ranks are percentile ranks in (0, 1]. The formulas imply normalised ranks (#27 compares a rank with 0.5; #35 uses `1 - Ts_Rank`), but the paper's own definition was not in the text I could read.
- `correlation` becomes `ts_corr`, `stddev` becomes `ts_std` (sample, ddof = 1), `delta` becomes `ts_delta`, `delay` becomes `ts_delay`, `sum` becomes `ts_sum`.
- `vwap` becomes `vwap_proxy`, which the DSL defines as (high + low + close) / 3. Always marked approximate.
- `adv20`: the paper defines `adv{d}` as average daily *dollar* volume **[full text]**.
  - Where a formula divides or compares raw share `volume` with `adv20` (#7, #17, #43, #47), I read it as the 20-day mean of share volume, `ts_mean(volume, 20)`. Shares against dollars would make those comparisons nearly degenerate, and the public implementation does the same (`adv20 = sma(self.volume, 20)`) **[run]**.
  - Where `adv` enters as a level (#25, #36, #75), I use `ts_mean(mul(vwap_proxy, volume), d)`.
  - Both readings are marked approximate.
- Conditionals and comparisons are rewritten with sign identities, which are exact including ties: the indicator of x > 0 is (sign(x) + |sign(x)|) / 2, written `div(add(sign(x), abs(sign(x))), 2)`, and `c ? a : b` is I*a + (1 - I)*b.
- Numeric constants are used as leaves; `aqr.dsl` accepts them.
- "Exact" means operator-for-operator under these conventions, including algebraic rewrites that are exact. "Approximate" means a proxy or an interpretation was needed.

**How the strings were checked [run].** Every string was parsed and evaluated by `aqr.dsl`, then compared cell by cell with an independent pandas transcription of the original infix formula (same substitutions) on a synthetic panel of 600 days by 40 names, using rows 300 onward.

- 42 of the 46 match on 100% of the cells where both sides are defined.
- #50 and #75 match on 99.8%. #15 matches on 81%. In all three the differences are tie-breaks: short-window correlations take few distinct values and `cs_rank` then orders floating-point noise.
- #45: the literal translation matched an exact-arithmetic reference on only 0.6% of cells, because a 2-day correlation is +1 or -1 up to floating-point error and `cs_rank` then ranks that error. Wrapping the correlations in `sign()` gave 88.3%, so the row keeps the literal form. Exclude it from head-to-head comparisons until `ts_corr` is fixed for tiny windows.
- #27 returns NaN where the original returns +1 (the correlation is undefined and the comparison is false).
- Coverage on this small panel was low for #15 (10%), #50 (17%), #75 (36%), #27 (37%) and #3 (59%). A short-window correlation of a cross-sectional rank is undefined whenever that rank does not move within the window. A real universe will give other numbers; check them against the critic's `min_coverage` of 0.5.
- Limit of this check: it catches wrong nesting and argument order. It cannot catch a misreading of the source formula, because the reference is my own transcription.

| # | Original formula (Appendix A, as reproduced) | DSL string | Status | Notes |
|---|---|---|---|---|
| 2 | `(-1 * correlation(rank(delta(log(volume), 2)), rank(((close - open) / open)), 6))` | `neg(ts_corr(cs_rank(ts_delta(log(volume), 2)), cs_rank(div(sub(close, open), open)), 6))` | exact |  |
| 3 | `(-1 * correlation(rank(open), rank(volume), 10))` | `neg(ts_corr(cs_rank(open), cs_rank(volume), 10))` | exact |  |
| 4 | `(-1 * Ts_Rank(rank(low), 9))` | `neg(ts_rank(cs_rank(low), 9))` | exact |  |
| 5 | `(rank((open - (sum(vwap, 10) / 10))) * (-1 * abs(rank((close - vwap)))))` | `mul(cs_rank(sub(open, div(ts_sum(vwap_proxy, 10), 10))), neg(abs(cs_rank(sub(close, vwap_proxy)))))` | approximate | vwap -> vwap_proxy |
| 6 | `(-1 * correlation(open, volume, 10))` | `neg(ts_corr(open, volume, 10))` | exact |  |
| 7 | `((adv20 < volume) ? ((-1 * ts_rank(abs(delta(close, 7)), 60)) * sign(delta(close, 7))) : (-1* 1))` | `sub(mul(div(add(sign(sub(volume, ts_mean(volume, 20))), abs(sign(sub(volume, ts_mean(volume, 20))))), 2), add(mul(neg(ts_rank(abs(ts_delta(close, 7)), 60)), sign(ts_delta(close, 7))), 1)), 1)` | approximate | adv20 read as 20d mean share volume; ternary via sign identity |
| 8 | `(-1 * rank(((sum(open, 5) * sum(returns, 5)) - delay((sum(open, 5) * sum(returns, 5)),10))))` | `neg(cs_rank(sub(mul(ts_sum(open, 5), ts_sum(returns, 5)), ts_delay(mul(ts_sum(open, 5), ts_sum(returns, 5)), 10))))` | exact |  |
| 9 | `((0 < ts_min(delta(close, 1), 5)) ? delta(close, 1) : ((ts_max(delta(close, 1), 5) < 0) ?delta(close, 1) : (-1 * delta(close, 1))))` | `mul(ts_delta(close, 1), sub(add(add(sign(ts_min(ts_delta(close, 1), 5)), abs(sign(ts_min(ts_delta(close, 1), 5)))), sub(abs(sign(ts_max(ts_delta(close, 1), 5))), sign(ts_max(ts_delta(close, 1), 5)))), 1))` | exact | nested ternary via sign identities |
| 10 | `rank(((0 < ts_min(delta(close, 1), 4)) ? delta(close, 1) : ((ts_max(delta(close, 1), 4) < 0)? delta(close, 1) : (-1 * delta(close, 1)))))` | `cs_rank(mul(ts_delta(close, 1), sub(add(add(sign(ts_min(ts_delta(close, 1), 4)), abs(sign(ts_min(ts_delta(close, 1), 4)))), sub(abs(sign(ts_max(ts_delta(close, 1), 4))), sign(ts_max(ts_delta(close, 1), 4)))), 1)))` | exact | nested ternary via sign identities |
| 11 | `((rank(ts_max((vwap - close), 3)) + rank(ts_min((vwap - close), 3))) *rank(delta(volume, 3)))` | `mul(add(cs_rank(ts_max(sub(vwap_proxy, close), 3)), cs_rank(ts_min(sub(vwap_proxy, close), 3))), cs_rank(ts_delta(volume, 3)))` | approximate | vwap -> vwap_proxy |
| 12 | `(sign(delta(volume, 1)) * (-1 * delta(close, 1)))` | `mul(sign(ts_delta(volume, 1)), neg(ts_delta(close, 1)))` | exact |  |
| 13 | `(-1 * rank(covariance(rank(close), rank(volume), 5)))` | `neg(cs_rank(sub(ts_mean(mul(cs_rank(close), cs_rank(volume)), 5), mul(ts_mean(cs_rank(close), 5), ts_mean(cs_rank(volume), 5)))))` | exact | covariance expanded as E[xy]-E[x]E[y]; population vs sample scaling is rank-invariant |
| 14 | `((-1 * rank(delta(returns, 3))) * correlation(open, volume, 10))` | `mul(neg(cs_rank(ts_delta(returns, 3))), ts_corr(open, volume, 10))` | exact |  |
| 15 | `(-1 * sum(rank(correlation(rank(high), rank(volume), 3)), 3))` | `neg(ts_sum(cs_rank(ts_corr(cs_rank(high), cs_rank(volume), 3)), 3))` | exact | tie-sensitive on short windows; see checks |
| 16 | `(-1 * rank(covariance(rank(high), rank(volume), 5)))` | `neg(cs_rank(sub(ts_mean(mul(cs_rank(high), cs_rank(volume)), 5), mul(ts_mean(cs_rank(high), 5), ts_mean(cs_rank(volume), 5)))))` | exact | covariance expanded as in #13 |
| 17 | `(((-1 * rank(ts_rank(close, 10))) * rank(delta(delta(close, 1), 1))) *rank(ts_rank((volume / adv20), 5)))` | `mul(mul(neg(cs_rank(ts_rank(close, 10))), cs_rank(ts_delta(ts_delta(close, 1), 1))), cs_rank(ts_rank(div(volume, ts_mean(volume, 20)), 5)))` | approximate | adv20 read as 20d mean share volume |
| 18 | `(-1 * rank(((stddev(abs((close - open)), 5) + (close - open)) + correlation(close, open,10))))` | `neg(cs_rank(add(add(ts_std(abs(sub(close, open)), 5), sub(close, open)), ts_corr(close, open, 10))))` | exact | convention: DSL ts_std is sample std (ddof=1) |
| 19 | `((-1 * sign(((close - delay(close, 7)) + delta(close, 7)))) * (1 + rank((1 + sum(returns,250)))))` | `mul(neg(sign(add(sub(close, ts_delay(close, 7)), ts_delta(close, 7)))), add(1, cs_rank(add(1, ts_sum(returns, 250)))))` | exact |  |
| 20 | `(((-1 * rank((open - delay(high, 1)))) * rank((open - delay(close, 1)))) * rank((open -delay(low, 1))))` | `mul(mul(neg(cs_rank(sub(open, ts_delay(high, 1)))), cs_rank(sub(open, ts_delay(close, 1)))), cs_rank(sub(open, ts_delay(low, 1))))` | exact |  |
| 22 | `(-1 * (delta(correlation(high, volume, 5), 5) * rank(stddev(close, 20))))` | `neg(mul(ts_delta(ts_corr(high, volume, 5), 5), cs_rank(ts_std(close, 20))))` | exact |  |
| 23 | `(((sum(high, 20) / 20) < high) ? (-1 * delta(high, 2)) : 0)` | `mul(div(add(sign(sub(high, div(ts_sum(high, 20), 20))), abs(sign(sub(high, div(ts_sum(high, 20), 20))))), 2), neg(ts_delta(high, 2)))` | exact | ternary via sign identity |
| 24 | `((((delta((sum(close, 100) / 100), 100) / delay(close, 100)) < 0.05) \|\|((delta((sum(close, 100) / 100), 100) / delay(close, 100)) == 0.05)) ? (-1 * (close - ts_min(close,100))) : (-1 * delta(close, 3)))` | `neg(add(mul(sub(1, div(add(sign(sub(div(ts_delta(div(ts_sum(close, 100), 100), 100), ts_delay(close, 100)), 0.05)), abs(sign(sub(div(ts_delta(div(ts_sum(close, 100), 100), 100), ts_delay(close, 100)), 0.05)))), 2)), sub(close, ts_min(close, 100))), mul(div(add(sign(sub(div(ts_delta(div(ts_sum(close, 100), 100), 100), ts_delay(close, 100)), 0.05)), abs(sign(sub(div(ts_delta(div(ts_sum(close, 100), 100), 100), ts_delay(close, 100)), 0.05)))), 2), ts_delta(close, 3))))` | exact | ternary and || via sign identity |
| 25 | `rank(((((-1 * returns) * adv20) * vwap) * (high - close)))` | `cs_rank(mul(mul(mul(neg(returns), ts_mean(mul(vwap_proxy, volume), 20)), vwap_proxy), sub(high, close)))` | approximate | vwap -> vwap_proxy; adv{d} -> ts_mean(vwap_proxy*volume, d) |
| 26 | `(-1 * ts_max(correlation(ts_rank(volume, 5), ts_rank(high, 5), 5), 3))` | `neg(ts_max(ts_corr(ts_rank(volume, 5), ts_rank(high, 5), 5), 3))` | exact |  |
| 27 | `((0.5 < rank((sum(correlation(rank(volume), rank(vwap), 6), 2) / 2.0))) ? (-1 * 1) : 1)` | `sub(1, add(sign(sub(cs_rank(div(ts_sum(ts_corr(cs_rank(volume), cs_rank(vwap_proxy), 6), 2), 2)), 0.5)), abs(sign(sub(cs_rank(div(ts_sum(ts_corr(cs_rank(volume), cs_rank(vwap_proxy), 6), 2), 2)), 0.5)))))` | approximate | vwap -> vwap_proxy; ternary via sign identity; NaN where the original gives +1; see checks |
| 29 | `(min(product(rank(rank(scale(log(sum(ts_min(rank(rank((-1 * rank(delta((close - 1),5))))), 2), 1))))), 1), 5) + ts_rank(delay((-1 * returns), 6), 5))` | `add(ts_min(cs_rank(cs_rank(log(ts_sum(ts_min(cs_rank(cs_rank(neg(cs_rank(ts_delta(sub(close, 1), 5))))), 2), 1)))), 5), ts_rank(ts_delay(neg(returns), 6), 5))` | exact | scale() dropped (rank-invariant); product(x,1) is identity; assumes ts_rank normalised to (0,1] |
| 30 | `(((1.0 - rank(((sign((close - delay(close, 1))) + sign((delay(close, 1) - delay(close, 2)))) +sign((delay(close, 2) - delay(close, 3)))))) * sum(volume, 5)) / sum(volume, 20))` | `div(mul(sub(1, cs_rank(add(add(sign(sub(close, ts_delay(close, 1))), sign(sub(ts_delay(close, 1), ts_delay(close, 2)))), sign(sub(ts_delay(close, 2), ts_delay(close, 3)))))), ts_sum(volume, 5)), ts_sum(volume, 20))` | exact |  |
| 33 | `rank((-1 * ((1 - (open / close))^1)))` | `cs_rank(neg(sub(1, div(open, close))))` | exact | ^1 is identity |
| 34 | `rank(((1 - rank((stddev(returns, 2) / stddev(returns, 5)))) + (1 - rank(delta(close, 1)))))` | `cs_rank(add(sub(1, cs_rank(div(ts_std(returns, 2), ts_std(returns, 5)))), sub(1, cs_rank(ts_delta(close, 1)))))` | exact |  |
| 35 | `((Ts_Rank(volume, 32) * (1 - Ts_Rank(((close + high) - low), 16))) * (1 -Ts_Rank(returns, 32)))` | `mul(mul(ts_rank(volume, 32), sub(1, ts_rank(sub(add(close, high), low), 16))), sub(1, ts_rank(returns, 32)))` | exact | assumes ts_rank normalised to (0,1] |
| 36 | `(((((2.21 * rank(correlation((close - open), delay(volume, 1), 15))) + (0.7 * rank((open- close)))) + (0.73 * rank(Ts_Rank(delay((-1 * returns), 6), 5)))) + rank(abs(correlation(vwap,adv20, 6)))) + (0.6 * rank((((sum(close, 200) / 200) - open) * (close - open)))))` | `add(add(add(add(mul(2.21, cs_rank(ts_corr(sub(close, open), ts_delay(volume, 1), 15))), mul(0.7, cs_rank(sub(open, close)))), mul(0.73, cs_rank(ts_rank(ts_delay(neg(returns), 6), 5)))), cs_rank(abs(ts_corr(vwap_proxy, ts_mean(mul(vwap_proxy, volume), 20), 6)))), mul(0.6, cs_rank(mul(sub(div(ts_sum(close, 200), 200), open), sub(close, open)))))` | approximate | vwap -> vwap_proxy; adv{d} -> ts_mean(vwap_proxy*volume, d) |
| 37 | `(rank(correlation(delay((open - close), 1), close, 200)) + rank((open - close)))` | `add(cs_rank(ts_corr(ts_delay(sub(open, close), 1), close, 200)), cs_rank(sub(open, close)))` | exact |  |
| 38 | `((-1 * rank(Ts_Rank(close, 10))) * rank((close / open)))` | `mul(neg(cs_rank(ts_rank(close, 10))), cs_rank(div(close, open)))` | exact |  |
| 40 | `((-1 * rank(stddev(high, 10))) * correlation(high, volume, 10))` | `mul(neg(cs_rank(ts_std(high, 10))), ts_corr(high, volume, 10))` | exact |  |
| 42 | `(rank((vwap - close)) / rank((vwap + close)))` | `div(cs_rank(sub(vwap_proxy, close)), cs_rank(add(vwap_proxy, close)))` | approximate | vwap -> vwap_proxy; paper calls this essentially a delay-0 alpha |
| 43 | `(ts_rank((volume / adv20), 20) * ts_rank((-1 * delta(close, 7)), 8))` | `mul(ts_rank(div(volume, ts_mean(volume, 20)), 20), ts_rank(neg(ts_delta(close, 7)), 8))` | approximate | adv20 read as 20d mean share volume |
| 44 | `(-1 * correlation(high, rank(volume), 5))` | `neg(ts_corr(high, cs_rank(volume), 5))` | exact |  |
| 45 | `(-1 * ((rank((sum(delay(close, 5), 20) / 20)) * correlation(close, volume, 2)) *rank(correlation(sum(close, 5), sum(close, 20), 2))))` | `neg(mul(mul(cs_rank(div(ts_sum(ts_delay(close, 5), 20), 20)), ts_corr(close, volume, 2)), cs_rank(ts_corr(ts_sum(close, 5), ts_sum(close, 20), 2))))` | exact | 2-day correlations are +/-1 by construction; numerically ill-conditioned in this DSL; see checks |
| 47 | `((((rank((1 / close)) * volume) / adv20) * ((high * rank((high - close))) / (sum(high, 5) /5))) - rank((vwap - delay(vwap, 5))))` | `sub(mul(div(mul(cs_rank(div(1, close)), volume), ts_mean(volume, 20)), div(mul(high, cs_rank(sub(high, close))), div(ts_sum(high, 5), 5))), cs_rank(sub(vwap_proxy, ts_delay(vwap_proxy, 5))))` | approximate | vwap -> vwap_proxy; adv20 read as 20d mean share volume |
| 50 | `(-1 * ts_max(rank(correlation(rank(volume), rank(vwap), 5)), 5))` | `neg(ts_max(cs_rank(ts_corr(cs_rank(volume), cs_rank(vwap_proxy), 5)), 5))` | approximate | vwap -> vwap_proxy |
| 52 | `((((-1 * ts_min(low, 5)) + delay(ts_min(low, 5), 5)) * rank(((sum(returns, 240) -sum(returns, 20)) / 220))) * ts_rank(volume, 5))` | `mul(mul(add(neg(ts_min(low, 5)), ts_delay(ts_min(low, 5), 5)), cs_rank(div(sub(ts_sum(returns, 240), ts_sum(returns, 20)), 220))), ts_rank(volume, 5))` | exact |  |
| 53 | `(-1 * delta((((close - low) - (high - close)) / (close - low)), 9))` | `neg(ts_delta(div(sub(sub(close, low), sub(high, close)), sub(close, low)), 9))` | exact |  |
| 54 | `((-1 * ((low - close) * (open^5))) / ((low - high) * (close^5)))` | `div(neg(mul(sub(low, close), mul(open, mul(open, mul(open, mul(open, open)))))), mul(sub(low, high), mul(close, mul(close, mul(close, mul(close, close))))))` | exact | ^5 as repeated mul |
| 55 | `(-1 * correlation(rank(((close - ts_min(low, 12)) / (ts_max(high, 12) - ts_min(low,12)))), rank(volume), 6))` | `neg(ts_corr(cs_rank(div(sub(close, ts_min(low, 12)), sub(ts_max(high, 12), ts_min(low, 12)))), cs_rank(volume), 6))` | exact |  |
| 75 | `(rank(correlation(vwap, volume, 4.24304)) < rank(correlation(rank(low), rank(adv50),12.4413)))` | `div(add(sign(sub(cs_rank(ts_corr(cs_rank(low), cs_rank(ts_mean(mul(vwap_proxy, volume), 50)), 12)), cs_rank(ts_corr(vwap_proxy, volume, 4)))), abs(sign(sub(cs_rank(ts_corr(cs_rank(low), cs_rank(ts_mean(mul(vwap_proxy, volume), 50)), 12)), cs_rank(ts_corr(vwap_proxy, volume, 4)))))), 2)` | approximate | vwap -> vwap_proxy; adv{d} -> ts_mean(vwap_proxy*volume, d); windows truncated 4.24304->4, 12.4413->12; comparison as 0/1 via sign identity |
| 101 | `((close - open) / ((high - low) + .001))` | `div(sub(close, open), add(sub(high, low), 0.001))` | exact |  |

**Expressible with the same tricks, not translated here (16).** #21, #46, #49, #51 (conditionals; #49 and #51 use dollar thresholds), #28 (outermost `scale` dropped, adv proxy), #83 (vwap proxy only), #81 (`log(product(x))` equals `ts_sum(log(x))`), and #61, #62, #64, #65, #68, #74, #86, #95, #99 (comparison used as a value, truncated windows, adv proxies).

**The translated set is not a random sample.** 44 of the 46 come from #2 to #55, the simpler early formulas. The fitted-looking later half is represented by #75 alone. Results on this library say little about #58 to #100.

## 5. Operators missing

39 alphas cannot be written: #1, #31, #32, #39, #41, #48, #56 to #60, #63, #66, #67, #69 to #73, #76 to #80, #82, #84, #85, #87 to #94, #96 to #98, #100.

| Missing operator or field | Alphas that use it | Workaround in the current DSL |
|---|---|---|
| `decay_linear(x, d)`, a linearly weighted moving average | 22: #31, #39, #57, #58, #59, #63, #66, #71, #72, #73, #76, #77, #82, #87, #88, #89, #91, #92, #93, #96, #97, #98 | Exact for integer d as the sum of `ts_sum(x, k)` for k = 1..d, divided by d(d+1)/2 (checked for d = 3, largest difference 6.8e-13). Costs d terms, so #31 (d = 10) and #39 (d = 9) are possible but bloated |
| `indneutralize(x, group)` and an industry field | 18: #48, #58, #59, #63, #67, #69, #70, #76, #79, #80, #82, #87, #89, #90, #91, #93, #97, #100 | None. `cs_demean` removes the market mean, not the industry mean |
| Power with a non-integer or data-dependent exponent (`^`, `SignedPower`) | 10: #41 (square root), #84, and #67, #69, #70, #78, #80, #85, #90, #94 (a rank as exponent) | None; the DSL has no exp or pow. Integer powers work by repeated `mul` (#54 done; also #48, #71, #81, #95) |
| `ts_argmax`, `ts_argmin` | 6: #1, #57, #60, #96, #98, #100 | None |
| `scale(x)`, rescale so absolute values sum to 1 | #28, #29, #31, #32, #60, #100 | Can be dropped inside `rank` or `sign` (#29, #31) or when outermost (#28). Needed in #32, #60, #100 |
| `cap`, market capitalisation | #56 | None |
| if/else and comparison | Ternary: #1, #7, #9, #10, #21, #23, #24, #27, #46, #49, #51. Comparison used as a value: #61, #62, #64, #65, #68, #74, #75, #79, #81, #86, #92, #95, #99 | Sign identities. Exact but expensive: #24 reaches complexity 64 |
| `covariance(x, y, d)` | #13, #16 | `ts_mean(x*y)` minus `ts_mean(x)*ts_mean(y)`; the scale difference vanishes inside `rank` |
| `product(x, d)` | #29 (d = 1, a no-op), #81 | In #81 it sits inside a log, so `ts_sum(log(x), d)` replaces it |
| Element-wise `max(a, b)`, `min(a, b)` | #71, #73, #76, #77, #82, #87, #88, #92, #96 | (a + b + abs(a - b)) / 2 and (a + b - abs(a - b)) / 2 |
| True `vwap` and dollar volume | Most | `vwap_proxy` and the adv readings above |
| Non-integer windows | Most of #58 to #99 | Truncate to an integer; the paper's own rule was not in the text I could read |

If you add operators, the order that unlocks most is: `decay_linear`, then if/else with comparisons, then `ts_argmax`/`ts_argmin`, then a power operator, then group neutralisation (which also needs sector data). Each addition widens the search space, so the ledger will count more trials for the same compute.

## 6. How to run the comparison fairly

Harness facts used here **[run: read from the code]**: `forward_returns(horizon=1, delay=1)`, `evaluate_factor(cost_bps=5.0)`, `long_short_weights(n_quantiles=5)`, critic `max_complexity=25`, `min_coverage=0.5`, `max_corr=0.7`, proposers `max_depth=3`.

1. **Freeze the benchmark first.** Commit the table (strings, conventions, signs as published) and its hash before any backtest. Every later change, such as a sign flip, the other `adv` reading, a dropped formula or another horizon, is a trial and goes in the ledger.
2. **One pipeline for both sides.** Same universe, dates, delay, horizon, costs and weighting. Run the benchmark through the evaluator but past the critic, and record which gates each formula would have failed.
   - 10 of 46 exceed `max_complexity=25`: #7, #9, #10, #24, #27, #30, #36, #47, #54, #75. Part of that is the cost of emulating if/else.
   - Only 7 have depth 3 or less by `aqr.dsl.depth`: #3, #4, #6, #12, #42, #44, #101. If the proposers' `max_depth` measures the same thing, the search cannot reach most of the benchmark.
   - Either raise the limits, or also report an equal-budget comparison restricted to benchmark formulas inside them.
3. **Three time windows.** Up to 2013 is the paper's own sample. 2014 to 2015 is after the sample but before publication. 2016 onward is after publication (arXiv January 2016, Wilmott July 2016). For machine factors, separate the discovery window from an untouched hold-out, and make the head-to-head on the hold-out only.
4. **Deflate each side by its own trial count.** Machine factors use the ledger count. The benchmark was selected elsewhere with an unknown count, but on your later data none of it was selected by you, so single formulas need no deflation for your search; "best of 46" needs N = 46 plus every variant you tried. Compare best with best (each deflated), median with median, and pass rates at one fixed bar. The benchmark's pass rate is a useful base rate for tuning the critic.
5. **Gross and net, separately, and also combined.** The paper's figures are gross, so gross is the only like-for-like check against it. Then compare an equal-weight combination of the 46 with a combination of the machine library, which is the use the paper intends. Run the overfitting-probability statistic on the 46 as a strategy set.
6. **Separate rediscovery from discovery.** An LLM proposer has very likely seen these formulas. Correlate each accepted machine factor's signal with the 46 benchmark signals and report near-duplicates as rediscoveries. Decide beforehand whether the 46 are seeded into the library, so that the `max_corr=0.7` gate blocks them; that choice changes what "machine-found" means.
7. **Report the exact and approximate subsets separately** (34 and 12). A loss by a `vwap_proxy` version is not a loss by the original.
8. **Fix data conventions.** Formulas that use price levels or price-unit constants change with the price-adjustment anchor: `cs_rank(close)` in #13, the `.001` in #101, raw price changes in #9, #12 and #23. State whether prices are adjusted and how.
9. **Check replication without using performance.** The paper reports a 15.9% mean (14.3% median) pairwise correlation of return streams for all 101 in 2010 to 2013. Compute the same for your 46. A very different number points to a replication problem, or to the period and universe difference.

## 7. Open questions

- Is there any formula-by-formula out-of-sample study of the 101? I did not find one in a time-boxed search. Theses, blogs and vendor notes were not searched.
- Which alphas are delay-0? The paper names only #42. Under the harness's `delay=1`, delay-0 formulas are being tested outside their design, and the paper says they were its best performers.
- What are the paper's exact definitions of `rank`, `Ts_Rank`, `scale`, `stddev` and non-integer windows? That part of Appendix A was not in the text I could read. Check the arXiv PDF before freezing the table.
- Table 1's actual Sharpe and turnover distributions were not readable. They would set the gross Sharpe a faithful replication should roughly reach in 2010 to 2013.
- Which `adv` reading did WorldQuant intend where share volume is compared with dollar volume (#7, #17, #21, #43, #47)?
- How many independent bets are the 46? The low pairwise correlation suggests many, which matters for the trial count in the deflated Sharpe.
- Does the LLM proposer reproduce these formulas from memory when unprompted? A probe run before the main loop would answer it.
- Is "machine versus human" well posed at all, given the search footprints in the published set?
- A November 2026 arXiv paper, "Adjustment-Anchor Dependence in Formulaic Alpha Languages" (arXiv:2611.07751), appeared in search results by title only. It looks relevant to point 8 above and is unread.
- The DSL's `ts_corr` on very short windows feeds floating-point noise into `cs_rank` (#15, #45, #50, #75). Should the DSL snap near-degenerate correlations, or should the critic reject such expressions?
