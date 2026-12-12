# Factor-decay base rates for automated factor search

Deep-read note, 2026-12-12. *My inference* and *my arithmetic* mark what is not in the papers.

## Citations and links (verified)

All four DOIs resolved in Scite; no retraction or correction notices.

1. Harvey, Liu & Zhu, "... and the Cross-Section of Expected Returns", *Review of Financial Studies* 29(1), 5-68 (2016). https://doi.org/10.1093/rfs/hhv059. **Abstract only.** Third author: Heqing Zhu (SciSpace, NBER) or Caroline Zhu (Scite).
2. McLean & Pontiff, "Does Academic Research Destroy Stock Return Predictability?", *Journal of Finance* 71(1), 5-32 (2016). https://doi.org/10.1111/jofi.12365. **Abstract only.**
3. Chen & Zimmermann, "Open Source Cross-Sectional Asset Pricing", *Critical Finance Review* 11(2), 207-264 (2022). https://doi.org/10.1561/104.00000112. **Abstract only**, from the 2021 working-paper version, https://doi.org/10.17016/FEDS.2021.037.
4. Jensen, Kelly & Pedersen, "Is There a Replication Crisis in Finance?", *Journal of Finance* 78(5), 2465-2518 (2023). https://doi.org/10.1111/jofi.13249. Open access. **Read in part**: introduction and start of Section I (about 24,000 of 93,000 characters), not the empirical Section III.

## What each found

- **HLZ (abstract).** "A new factor needs to clear a much higher hurdle, with a t-statistic greater than 3.0", and "most claimed research findings in financial economics are likely false".
- **McLean-Pontiff (abstract).** Across 97 predictors, portfolio returns are "26% lower out-of-sample and 58% lower post-publication". The 26% is "an upper bound estimate of data mining effects"; the other 32% is attributed to publication-informed trading. Declines are larger for predictors with higher in-sample returns.
- **Chen-Zimmermann (working-paper abstract).** Of 319 characteristics, 161 were clearly significant originally and 98% of those reproduce with t above 1.96; regressing reproduced on original t-stats gives slope 0.90 and R2 83%. No decay figure.
- **JKP (introduction).** 153 factors, 93 countries, 13 themes. The US replication rate climbs a ladder: 35% in Hou, Xue and Zhang (as cited), 55.6% on JKP's raw-return baseline, 61.3% excluding originally insignificant factors, 82.4% on CAPM alpha, 75.6% after a Benjamini-Yekutieli correction, and 82.4% under the Bayesian model (Bayesian FDR 0.1%). The global rate is also 82.4%; publication-bias-robust priors give 81.5% and 79.8%.

## Where they disagree and why

- **"Likely false" against 82.4%.** JKP's ladder shows the gap is mostly definition and method: sample and construction (35% to 55.6%), CAPM alpha in place of raw return (61.3% to 82.4%), and a hierarchical prior pooling correlated factors in place of a cutoff (75.6% to 82.4%).
- **Reproduction is not discovery.** Chen-Zimmermann's 98% is reproduction at t > 1.96 of results already selected for significance. It bounds coding error, not false discovery.
- **Reading the decay.** Where McLean-Pontiff see data mining plus informed trading, JKP see "the expected outcome based on Bayesian learning", yet concede it "is somewhat stronger than predicted by our Bayesian model" and that the strongest factors decay, possibly from "arbitrage or data mining".
- **Shared blind spot.** All four condition on publication. None gives a base rate for an unfiltered machine search.

## What this implies for an automated factor search

- **Decay to expect.** Haircut in-sample mean return by 26% before any crowding and by 58% once a signal is public (McLean-Pontiff). *My inference:* for the harness 26% is a floor. A search loop selects high in-sample returns, where McLean-Pontiff find larger declines, and JKP's shrinkage is heavier for shorter samples.
- **Hurdle.** t > 3.0 (HLZ) is the minimum; t > 1.96 is only a reproduction check. HLZ set 3.0 against hundreds of published factors, so a ledger holding more trials needs a higher bar (*my inference*). Add false-discovery control over every ledger trial: Benjamini-Yekutieli cost JKP about 7 points (82.4% to 75.6%) and, as JKP cite, took Hou-Xue-Zhang from 35% to 18%.
- *My arithmetic:* on the repo's five-year panel (2013-02 to 2018-02), t = 3.0 needs an annualised Sharpe near 3.0/sqrt(5) = 1.34.

## One experiment for the aqr harness

**Decay calibration with a placebo.** For every `TrialLedger` trial, accepted or not, record in-sample and withheld-test mean long-short return and `newey_west_tstat`, never fed back to the loop. Report: (1) decay = 1 - test/in-sample mean return for the accepted library, against 26% and 58%; (2) JKP's alpha-hacking regression of test on in-sample alpha, where a negative intercept or too-small slope is the signature; (3) the share with positive test return among trials passing t > 1.96, t > 3.0, `benjamini_hochberg` and `deflated_sharpe`. Then rerun with forward returns permuted across stocks within each date: the largest placebo t-stat is the harness's own hurdle. (Signatures and one docstring read, not the code.)

## Open questions

- HLZ's method-level cutoffs and factor count (316 or 314 in secondary sources): unverified.
- JKP's Section III slope of out-of-sample on in-sample alpha: unread.
- What prior suits DSL-generated expressions? JKP's is empirical-Bayes on published factors.
- Decay is quoted for mean returns; what is the Sharpe equivalent?
- Does the published Chen-Zimmermann text report any decay?
