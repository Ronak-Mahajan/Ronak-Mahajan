# Deflated Sharpe Ratio and Probability of Backtest Overfitting: deep read

2026-12-12. Line numbers refer to `aqr/stats.py` at sha256 `11d2961e1569…`.

## Citations and links (verified)

- Bailey & López de Prado (2014), "The Deflated Sharpe Ratio: Correcting for Selection Bias, Backtest Overfitting, and Non-Normality", *Journal of Portfolio Management* 40(5), 94–107. [DOI](https://doi.org/10.3905/jpm.2014.40.5.094), [SSRN](https://doi.org/10.2139/ssrn.2460551).
- Bailey, Borwein, López de Prado & Zhu, "The Probability of Backtest Overfitting", *Journal of Computational Finance*. [DOI](https://doi.org/10.21314/JCF.2016.322).

Scite and SciSpace return both papers. They date the second 2016 and truncate its author list, so Zhu and the 2017 issue are unconfirmed.

**I could not read either full text.** Scite holds none, and the public copies I tried were unreachable from this machine. The formulas below are from memory. Web-search snippets, including the [Quantt guide](https://www.quantt.co.uk/resources/deflated-sharpe-ratio), corroborate the SR₀ expression and the per-period convention. Nothing corroborates the CSCV steps.

## The formulas, stated exactly with their units

SR is the mean over the standard deviation of returns at the sampling frequency: per-period, not annualized. T counts return observations. γ₃ is skewness; γ₄ is kurtosis (3 for a Normal). PSR is the probabilistic Sharpe ratio.

    PSR(SR*) = Φ[ (SR − SR*) · √(T−1) / √(1 − γ₃·SR + (γ₄−1)/4 · SR²) ]
    SR₀      = √V · [ (1−γ)·Φ⁻¹(1 − 1/N) + γ·Φ⁻¹(1 − 1/(N·e)) ]
    DSR      = PSR(SR₀)

γ ≈ 0.5772 is the Euler–Mascheroni constant. N is the number of independent trials. V is the variance across trials of their estimated SRs, per-period; annualized V is q·V for q periods a year.

Combinatorially symmetric cross-validation (CSCV) takes a T×N matrix of trial returns:

1. Cut the rows into S equal contiguous blocks, S even.
2. Each of the C(S, S/2) choices of S/2 blocks is in-sample; the rest is out-of-sample (OOS).
3. Take the in-sample winner, its OOS rank r̄ from 1 to N, ω = r̄/(N+1), and λ = ln(ω/(1−ω)).
4. PBO is the share of splits with λ ≤ 0: the winner is in the OOS bottom half.

## Assumptions and where they break (correlated trials, effective number of trials, non-stationarity)

Numbers are my null simulations (100 trials, 1,260 days, 300 runs, annualized; rates ±1.5 points), not the papers'.

- **Correlated trials.** At a common correlation of 0.8 the best null Sharpe averaged 0.48 and SR₀ from raw N was 0.50, because the sample V already shrinks by (1−ρ). Using N_eff = ρ̄ + (1−ρ̄)N = 21 double-counts: SR₀ 0.38, false-positive rate 6.7% instead of 3.7%.
- **Effective number of trials.** For 10 clusters of 10 near-copies, which a mutating proposer produces, N_eff was 91 where 10 is right.
- **Independence.** With independent trials DSR > 0.95 fired 0.3% of the time, not 5%. Serially correlated returns push the other way: √(T−1) overstates precision.
- **V.** Its null value is 252/(T−1) annualized (0.199 simulated). Unequal trial lengths, or a ledger that omits losers, bias it.
- **Non-stationarity.** Both papers treat SR as fixed. CSCV trains on blocks later than its test blocks, so it measures selection robustness, not decay. PBO is a relative rank; uniformly bad trials can score low.

## Code check of aqr/stats.py (findings with line numbers)

**Verdict: the formulas match. Two guard defects, one tie convention, one weak heuristic.**

Confirmed numerically:

- PSR, standard error, minimum track record (128–171, 223–238): per-period SR, non-excess kurtosis in (γ₄−1)/4, √(n−1). Equal to an independent implementation to 1e-12.
- Expected maximum (61, 188): constant, weights and 1/(N·e) correct. 8% below exact at N = 2, 1% above at N = 100.
- Units (166, 203–204): annualized V and SR₀ in, divided by √252 inside PSR. Equal to the per-period formula to 1e-12.
- CSCV (357–369): the 70 logits at S = 8 are identical to brute force.

Discrepancies:

1. **Line 377, `logits <= 0`.** A winner exactly at the median (odd N) counts as overfit, so pure-noise PBO is (N+1)/(2N), not the "~0.5" of line 326: 0.60 at N = 5, 0.61 simulated. Count ties as half.
2. **Line 184, `int(n_trials)`.** Fractional N truncates: 1.9 gives SR₀ = 0. `effective_n_trials` returns floats (263). Latent, since the orchestrator passes integers.
3. **Lines 184–187.** NaN or zero V, or NaN N, gives SR₀ = 0: DSR silently becomes PSR against zero. `ledger.sharpe_variance` returns NaN below two trials. Return NaN.
4. **Lines 241–263.** The "sec. 4" citation for N_eff is unverified, and the rule misleads (above). It is report-only today.
5. **Minor.** Blocks are unequal when S does not divide T (343–344). NaN returns become zero (332). The docstring at 197–198 calls DSR the probability of a positive true Sharpe; it is a confidence level against SR₀.

## How to use these honestly in an automated factor search

- Count every evaluated expression in N, across restarts and prompt or backtest-setting changes. Gate on raw N; show N_eff only as sensitivity.
- Compute V from all evaluated trials on the winner's sample, floored at 252/(T−1).
- Run CSCV on every trial, rejected ones included.
- Cross-check PSR with the Newey–West t-statistic and bootstrap interval in `stats.py`.
- Never let the proposer optimize DSR or PBO; fix thresholds before the single test-set look.

## Open questions

- Which effective-N estimator suits clustered, LLM-mutated expressions?
- Does a best-of-N null describe a proposer that adapts to past results?
- What is the paper's convention at λ = 0, and where does it state the N_eff rule?
- SciSpace surfaced [López de Prado & Porcu (2026)](https://scispace.com/papers/the-deflated-sharpe-ratio-a-unified-framework-for-search-jig15wdu6cz6) and [Canli (2026)](https://scispace.com/papers/the-null-zoo-size-and-power-of-backtest-overfitting-h69ziak4t7rg); I saw abstracts only. Do they supersede these heuristics?
