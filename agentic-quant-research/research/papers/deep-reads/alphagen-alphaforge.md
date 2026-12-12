# AlphaGen (KDD 2023) vs AlphaForge (AAAI 2025): deep-read note

**ABSTRACT ONLY.** Read 2026-12-12. Both papers confirmed to exist in the Scite and SciSpace indexes; neither full text could be opened (arxiv.org unreachable, none held by Scite). Tags: **[A]** abstract or index record read this session; **[S]** second-hand search summary of the arXiv HTML; **[R]** my unverified recollection. [S] and [R] are leads, not facts.

## Citation and link (verified)

- Yu, S., Xue, H., Ao, X., Pan, F., He, J., Tu, D., & He, Q. (2023). *Generating Synergistic Formulaic Alpha Collections via Reinforcement Learning.* KDD '23, pp. 5476-5486. https://doi.org/10.1145/3580305.3599831 (arXiv 2306.12964). [A]
- Shi, H., Song, W., Zhang, X., Shi, J., Luo, C., Ao, X., Arian, H., & Seco, L. (2025). *AlphaForge: A Framework to Mine and Dynamically Combine Formulaic Alpha Factors.* Proceedings of the AAAI Conference on Artificial Intelligence, 39(12), 12524-12532. https://doi.org/10.1609/aaai.v39i12.33365 (arXiv 2406.18394, 2024). [A] Fourth author as indexed ("Jun Shi"); check the PDF.

## What they did

**AlphaGen.** An RL generator searches formula-form alphas; its return is "the contribution to the combination models' performance" [A], so a candidate is paid for what it adds to the pool, not its stand-alone score. [R]: PPO over reverse-Polish tokens; reward is the IC of the re-fitted linear pool after insertion; Chinese A-shares (CSI300/CSI500), train 2009-2018, validation 2019, test 2020-2021, 20-day forward returns.

**AlphaForge.** Two stages [A]: a "generative-predictive neural network" generates factors while "preserving diversity" ([R]: gradient search through a surrogate fitness predictor with a correlation penalty; generative, not RL), then a combination model selects factors on "temporal performance" and "dynamically adjusts the weights", against AlphaGen-style fixed weights. Market: CSI300 and CSI500 [S]. Period: not confirmed.

## Reported results

- **AlphaGen**, reported by the authors: "higher returns" in investment simulation than previous approaches [A]. No numbers retrieved; period and market as [R] above; costs not confirmed.
- **AlphaForge**, reported by the authors [S]: CSI300 IC 4.40%, RankIC 5.89%, against 2.55% / 3.88% for the best baseline (DSO); CSI500 IC 2.84%, RankIC 5.57%. Test period and cost treatment: not confirmed (IC is pre-cost). A "real money investment" gain is claimed [A]; a third-party summary gives 3 million RMB, nine months, 21.68% excess return [S, self-described as unverified].

## What the evidence does and does not support

- **Supports, weakly:** pool-aware search beat stand-alone search on held-out IC in one market.
- **Transaction costs:** headline metric is IC. Daily re-weighting raises turnover, so the dynamic-versus-static gap is where costs bite.
- **Sample length:** one market; a two-year test window [R] is about 24 non-overlapping 20-day periods.
- **Multiple testing:** neither abstract mentions a trial count or correction. The search scores very many expressions on one training sample, so no deflated Sharpe can be computed from the paper.
- **Baselines:** the papers share an author (Xiang Ao) [A]; AlphaForge beating fixed-weight RL is not an independent check on AlphaGen.
- **Replication:** none found. Scite classifies all 93 (KDD) and 21 (AAAI) citation statements as "mentioning". The real-money claim is one short unaudited account.

## What to test or replicate in the aqr harness

Three arms on the bundled `data/all_stocks_5yr.csv` panel, same proposer, seeds and trial budget N:

- **A, stand-alone:** library admits on the candidate's own IC t-stat (`evaluate_factor`, `newey_west_tstat`).
- **B, AlphaGen-style:** critic scores the *change* in train-window IC of the combined library signal after adding the candidate and re-fitting weights.
- **C, AlphaForge-style:** B's library, re-selected and re-weighted on a trailing window at each rebalance.

Judge on an untouched test split only: net long-short Sharpe under a cost sweep (0/5/10/20 bps per side), `deflated_sharpe` with the ledger's N and `effective_n_trials`, `pbo_cscv` across trials, `stationary_block_bootstrap_ci` on the B-A and C-B Sharpe differences. Pre-register: a difference counts only if its interval excludes zero. The ledger counts every candidate scored against the pool, and every (lookback, top-N) setting in C, as a trial.

## Open questions

- Does the marginal reward find complementary signal, or fit training noise once the easy signal is taken?
- Is dynamic weighting more than factor-IC momentum, and does it survive turnover costs?
- How seed- and order-dependent is the final pool?
- Trial counts, test windows, costs and seeds need the full text (allow arxiv.org in the session network settings).
