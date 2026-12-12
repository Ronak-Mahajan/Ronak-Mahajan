"""Validation of aqr.stats against known values / known sampling behaviour."""
import math
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from aqr import stats as S  # noqa: E402

ANN = math.sqrt(252)


# ------------------------------------------------------------------ sharpe --
def test_sharpe_known_value():
    r = np.array([0.01, -0.01, 0.02, 0.0, 0.01])
    expected = r.mean() / r.std(ddof=1) * ANN
    assert S.sharpe(r) == pytest.approx(expected, rel=1e-12)
    assert S.sharpe(r, annualize=False) == pytest.approx(expected / ANN, rel=1e-12)
    assert S.sharpe(pd.Series([0.01, np.nan, -0.01, 0.02, 0.0, 0.01])) == pytest.approx(expected, rel=1e-12)


def test_sharpe_degenerate():
    assert math.isnan(S.sharpe([0.01]))
    assert math.isnan(S.sharpe([0.0, 0.0, 0.0]))
    assert math.isnan(S.sharpe([]))


# --------------------------------------------------------------------- PSR --
def test_psr_matches_closed_form():
    rng = np.random.default_rng(1)
    r = rng.normal(0.0005, 0.01, 1500)
    n = r.size
    sr = r.mean() / r.std(ddof=1)
    d = r - r.mean()
    m2 = np.mean(d ** 2)
    g3 = np.mean(d ** 3) / m2 ** 1.5
    g4 = np.mean(d ** 4) / m2 ** 2
    z = sr * math.sqrt(n - 1) / math.sqrt(1 - g3 * sr + (g4 - 1) / 4 * sr ** 2)
    expected = 0.5 * math.erfc(-z / math.sqrt(2))
    assert S.probabilistic_sharpe(r, 0.0) == pytest.approx(expected, rel=1e-10)


def test_psr_at_own_sharpe_is_half_and_monotone():
    rng = np.random.default_rng(2)
    r = rng.normal(0.0004, 0.01, 1000)
    sr_ann = S.sharpe(r)
    assert S.probabilistic_sharpe(r, sr_benchmark=sr_ann) == pytest.approx(0.5, abs=1e-12)
    assert S.probabilistic_sharpe(r, sr_ann - 0.5) > 0.5 > S.probabilistic_sharpe(r, sr_ann + 0.5)


def test_psr_bailey_ldp_textbook_example():
    # Bailey & Lopez de Prado (2012): SR=2.5 annual on monthly data needs skew/kurt adj.
    # Normal-returns special case: PSR = Phi(SR*sqrt(n-1)/sqrt(1+SR^2/2)).
    # Check that formula holds on a large normal sample (g3~0, g4~3).
    rng = np.random.default_rng(3)
    r = rng.normal(0.001, 0.01, 200_000)
    sr = r.mean() / r.std(ddof=1)
    approx = S.norm_cdf((sr - 0.09) * math.sqrt(r.size - 1) / math.sqrt(1 + sr ** 2 / 2))
    got = S.probabilistic_sharpe(r, sr_benchmark=0.09 * ANN)
    assert got == pytest.approx(approx, abs=2e-3)


def test_psr_is_calibrated_under_null():
    """Under H0 (true SR = 0) PSR(0) is ~ Uniform(0,1): P(PSR > 0.95) ~ 5%."""
    rng = np.random.default_rng(4)
    psr = np.array([S.probabilistic_sharpe(rng.normal(0, 0.01, 500)) for _ in range(2000)])
    assert 0.03 < np.mean(psr > 0.95) < 0.075
    assert 0.45 < np.mean(psr) < 0.55
    assert 0.20 < np.mean(psr < 0.25) < 0.30


def test_psr_penalises_negative_skew_fat_tails():
    rng = np.random.default_rng(5)
    base = rng.normal(0.0008, 0.01, 2000)
    crashy = base.copy()
    crashy[::200] -= 0.08  # rare large losses: negative skew, fat tails
    crashy += base.mean() - crashy.mean()          # same mean
    crashy *= base.std(ddof=1) / crashy.std(ddof=1)  # ~same vol (mean shifts slightly)
    normal_like = rng.normal(crashy.mean(), crashy.std(ddof=1), 2000)
    normal_like = (normal_like - normal_like.mean()) / normal_like.std(ddof=1) * crashy.std(ddof=1) + crashy.mean()
    assert S.sharpe(crashy) == pytest.approx(S.sharpe(normal_like), rel=1e-9)
    assert S.probabilistic_sharpe(crashy) < S.probabilistic_sharpe(normal_like)


# ------------------------------------------------- expected max Sharpe / DSR --
def test_expected_max_sharpe_edge_cases_and_monotonicity():
    assert S.expected_max_sharpe(1, 1.0) == 0.0
    assert S.expected_max_sharpe(100, 0.0) == 0.0
    vals = [S.expected_max_sharpe(n, 1.0) for n in (2, 10, 100, 1000, 10000)]
    assert all(b > a for a, b in zip(vals, vals[1:]))
    # scales with sqrt(variance)
    assert S.expected_max_sharpe(100, 4.0) == pytest.approx(2 * S.expected_max_sharpe(100, 1.0))


def test_expected_max_sharpe_known_value():
    # N=100, V=1: (1-g)*Phi^-1(0.99) + g*Phi^-1(1 - 1/(100e)) = 2.5306...
    g = 0.5772156649015329
    expected = (1 - g) * 2.3263478740408408 + g * S.norm_ppf(1 - 1 / (100 * math.e))
    assert S.expected_max_sharpe(100, 1.0) == pytest.approx(expected, rel=1e-12)
    assert S.expected_max_sharpe(100, 1.0) == pytest.approx(2.5306, abs=2e-3)


@pytest.mark.parametrize("n_trials", [10, 100, 1000])
def test_expected_max_sharpe_matches_monte_carlo(n_trials):
    rng = np.random.default_rng(6)
    sims = rng.standard_normal((4000, n_trials)).max(axis=1)
    assert S.expected_max_sharpe(n_trials, 1.0) == pytest.approx(sims.mean(), rel=0.03)


def _noise_best(rng, n_trials, t):
    """Best-of-N pure-noise strategies: (returns of the winner, var of annualized trial Sharpes)."""
    x = rng.normal(0.0, 0.01, (t, n_trials))
    sr = x.mean(axis=0) / x.std(axis=0, ddof=1) * ANN
    return x[:, int(np.argmax(sr))], float(sr.var(ddof=1)), float(sr.max())


def test_dsr_best_of_noise_is_not_significant_but_naive_psr_is():
    """The scientific core: pick the best of N noise strategies.
    Naive PSR calls it significant nearly always; DSR almost never does."""
    rng = np.random.default_rng(7)
    n_trials, t, reps = 100, 1000, 300
    dsr, psr = [], []
    for _ in range(reps):
        best, var_sr, _ = _noise_best(rng, n_trials, t)
        dsr.append(S.deflated_sharpe(best, n_trials, var_sr))
        psr.append(S.probabilistic_sharpe(best, 0.0))
    dsr, psr = np.array(dsr), np.array(psr)
    assert np.mean(psr > 0.95) > 0.90          # selection bias: "significant" > 90% of the time
    assert np.mean(dsr > 0.95) < 0.10          # deflated: false positives at/below nominal-ish
    assert 0.30 < np.median(dsr) < 0.70        # centred: the winner is about as good as expected from luck
    assert np.mean(dsr) < 0.65


def test_dsr_high_for_true_skill_low_after_many_trials():
    rng = np.random.default_rng(8)
    t = 1260
    var_sr = 252.0 / t  # variance of annualized Sharpe estimates of skill-less trials
    # (a) deterministic: a sample whose realised annualized Sharpe is exactly 2.0.
    #     SR0 = 2.5306*sqrt(0.2) = 1.1317 -> z = (2-1.1317)/15.875*sqrt(1259)/sqrt(1+0.126^2/2) = 1.933
    z0 = rng.standard_normal(t)
    z0 = (z0 - z0.mean()) / z0.std(ddof=1)
    skilled = 0.01 * (z0 + 2.0 / ANN)
    assert S.sharpe(skilled) == pytest.approx(2.0, rel=1e-9)
    d100 = S.deflated_sharpe(skilled, 100, var_sr)
    assert d100 == pytest.approx(S.norm_cdf(1.933), abs=3e-3)
    assert d100 > 0.95
    # (b) power: a TRUE Sharpe of 3 survives deflation for 100 trials in >90% of samples,
    #     whereas the best-of-100 noise strategy almost never does (previous test).
    power = np.mean([S.deflated_sharpe(rng.normal(3.0 / ANN * 0.01, 0.01, t), 100, var_sr) > 0.95
                     for _ in range(300)])
    assert power > 0.90
    # monotone in number of trials, equals PSR(0) with a single trial
    assert S.deflated_sharpe(skilled, 1, var_sr) == pytest.approx(S.probabilistic_sharpe(skilled, 0.0))
    seq = [S.deflated_sharpe(skilled, n, var_sr) for n in (1, 10, 100, 10_000, 10_000_000)]
    assert all(b <= a for a, b in zip(seq, seq[1:]))
    # a mediocre SR ~0.8 strategy does NOT survive 1000 trials
    mediocre = rng.normal(0.8 / ANN * 0.01, 0.01, t)
    assert S.deflated_sharpe(mediocre, 1000, var_sr) < 0.5


def test_deflated_sharpe_report_consistency():
    rng = np.random.default_rng(9)
    r = rng.normal(0.0005, 0.01, 800)
    rep = S.deflated_sharpe_report(r, 50, 0.3)
    assert rep["dsr"] == pytest.approx(S.deflated_sharpe(r, 50, 0.3))
    assert rep["expected_max_sharpe_null"] == pytest.approx(S.expected_max_sharpe(50, 0.3))
    assert rep["dsr"] < rep["psr_vs_zero"]
    assert rep["sharpe"] == pytest.approx(S.sharpe(r))


def test_sharpe_std_error_matches_sampling_dispersion():
    rng = np.random.default_rng(10)
    t = 500
    srs = np.array([S.sharpe(rng.normal(0.0005, 0.01, t)) for _ in range(3000)])
    se = S.sharpe_std_error(rng.normal(0.0005, 0.01, t))
    assert se == pytest.approx(srs.std(ddof=1), rel=0.08)


def test_min_track_record_length():
    rng = np.random.default_rng(11)
    r = rng.normal(0.001, 0.01, 2000)
    n_star = S.min_track_record_length(r, 0.0, 0.95)
    assert 1 < n_star < 2000 and S.probabilistic_sharpe(r) > 0.95
    assert S.min_track_record_length(-np.abs(r)) == float("inf")


def test_effective_n_trials():
    rng = np.random.default_rng(12)
    indep = rng.standard_normal((2000, 30))
    assert S.effective_n_trials(indep) == pytest.approx(30, abs=1.0)
    common = rng.standard_normal((2000, 1))
    clones = common + 0.05 * rng.standard_normal((2000, 30))
    assert S.effective_n_trials(clones) < 2.0
    assert S.effective_n_trials(indep, n_trials=300) == pytest.approx(300, rel=0.05)
    # a trial and its mirror image are ONE bet: 10 independent families of 30 members, half of them sign-flipped.
    # The average-correlation formula sees correlations cancel and reports ~300; the eigenvalue version reports ~10.
    fam = rng.standard_normal((2000, 10))
    signs = np.where(np.arange(30) % 2 == 0, 1.0, -1.0)
    cols = [signs[j] * fam[:, [i]].ravel() + 0.05 * rng.standard_normal(2000) for i in range(10) for j in range(30)]
    mirrored = np.column_stack(cols)
    assert S.effective_n_trials(mirrored) == pytest.approx(10, abs=1.5)
    assert S.effective_n_trials(mirrored, method="avg_corr") > 100
    with pytest.raises(ValueError):
        S.effective_n_trials(indep, method="nope")


# --------------------------------------------------------------------- PBO --
def test_pbo_pure_noise_is_about_half():
    vals = []
    for seed in range(12):
        rng = np.random.default_rng(100 + seed)
        vals.append(float(S.pbo_cscv(rng.normal(0, 0.01, (1000, 40)), n_splits=10)))
    assert 0.40 < np.mean(vals) < 0.65
    assert all(0.0 <= v <= 1.0 for v in vals)


def test_pbo_low_with_one_dominant_strategy():
    rng = np.random.default_rng(13)
    x = rng.normal(0, 0.01, (1000, 40))
    x[:, 7] += 0.002  # annualized SR ~ 3.2: genuinely dominant
    res = S.pbo_cscv(x, n_splits=10)
    assert float(res) < 0.05
    assert res.n_combinations == 252 and res.n_strategies == 40
    assert res["pbo"] == float(res) and len(res["logits"]) == 252
    assert res.prob_oos_loss < 0.05


def test_pbo_overfit_family_is_high():
    """Strategies with anti-persistent luck: IS winners are OOS losers."""
    rng = np.random.default_rng(14)
    t, n = 1000, 20
    x = rng.normal(0, 0.01, (t, n))
    half = t // 2
    drift = np.linspace(-0.002, 0.002, n)
    x[:half] += drift          # good in first half ...
    x[half:] -= drift          # ... bad in the second, total mean ~0
    res = S.pbo_cscv(x, n_splits=2)
    assert float(res) == 1.0


def test_pbo_accepts_dataframe_nans_and_degenerate_input():
    rng = np.random.default_rng(15)
    df = pd.DataFrame(rng.normal(0, 0.01, (400, 6)))
    df.iloc[:5, 0] = np.nan
    assert 0.0 <= float(S.pbo_cscv(df, n_splits=8)) <= 1.0
    assert math.isnan(float(S.pbo_cscv(df.iloc[:, :1])))       # one strategy: undefined
    assert math.isnan(float(S.pbo_cscv(df.iloc[:10], n_splits=10)))  # too short
    odd = S.pbo_cscv(df, n_splits=7)                           # odd -> rounded down to 6
    assert odd.n_splits == 6 and odd.n_combinations == 20


# -------------------------------------------------------------- Newey-West --
def test_newey_west_lag0_equals_plain_tstat():
    rng = np.random.default_rng(16)
    x = rng.normal(0.1, 1.0, 777)
    plain = x.mean() / (x.std(ddof=1) / math.sqrt(x.size))
    assert S.newey_west_tstat(x, lags=0) == pytest.approx(plain, rel=1e-12)


def test_newey_west_manual_bartlett():
    x = np.array([1.0, 2.0, 0.5, 3.0, 2.5, 1.5, 4.0, 3.5])
    n = x.size
    e = x - x.mean()
    g0 = e @ e / n
    g1 = e[1:] @ e[:-1] / n
    g2 = e[2:] @ e[:-2] / n
    lrv = g0 + 2 * (2 / 3) * g1 + 2 * (1 / 3) * g2
    expected = x.mean() / math.sqrt(lrv / n * n / (n - 1))
    assert S.newey_west_tstat(x, lags=2) == pytest.approx(expected, rel=1e-12)


def test_newey_west_shrinks_tstat_under_positive_autocorrelation():
    rng = np.random.default_rng(17)
    n = 5000
    eps = rng.standard_normal(n)
    x = np.empty(n)
    x[0] = eps[0]
    for i in range(1, n):
        x[i] = 0.7 * x[i - 1] + eps[i]
    x += 0.2
    t0, t_nw = S.newey_west_tstat(x, lags=0), S.newey_west_tstat(x, lags=30)
    assert abs(t_nw) < 0.6 * abs(t0)
    # theory: long-run variance ratio for AR(1) rho=.7 is (1+rho)/(1-rho) = 5.67 -> t shrinks by ~2.38
    assert abs(t0) / abs(t_nw) == pytest.approx(math.sqrt(1.7 / 0.3), rel=0.2)
    assert isinstance(S.newey_west_tstat(x), float)  # default lag rule works
    assert math.isnan(S.newey_west_tstat([1.0]))


def test_newey_west_size_under_null_with_autocorrelation():
    """HAC t-stat should reject ~5% under H0 for AR(1) data; the naive t-stat over-rejects."""
    rng = np.random.default_rng(18)
    n, reps, rho = 1000, 400, 0.5
    naive = nw = 0
    for _ in range(reps):
        eps = rng.standard_normal(n)
        x = np.empty(n)
        x[0] = eps[0]
        for i in range(1, n):
            x[i] = rho * x[i - 1] + eps[i]
        naive += abs(S.newey_west_tstat(x, 0)) > 1.96
        nw += abs(S.newey_west_tstat(x, 20)) > 1.96
    assert naive / reps > 0.18
    assert nw / reps < 0.11


# ------------------------------------------------------ multiple testing ----
def test_benjamini_hochberg_known_vector():
    # classic worked example (m=10, alpha=0.05): thresholds i*0.005
    p = np.array([0.001, 0.008, 0.039, 0.041, 0.042, 0.060, 0.074, 0.205, 0.212, 0.216])
    rej = S.benjamini_hochberg(p, 0.05)
    assert rej.tolist() == [True, True] + [False] * 8
    # BH original paper example (15 p-values, alpha=0.05) -> 4 rejections
    p15 = np.array([0.0001, 0.0004, 0.0019, 0.0095, 0.0201, 0.0278, 0.0298, 0.0344,
                    0.0459, 0.3240, 0.4262, 0.5719, 0.6528, 0.7590, 1.0])
    assert int(S.benjamini_hochberg(p15, 0.05).sum()) == 4
    assert int(S.bonferroni(p15, 0.05).sum()) == 3  # 0.05/15 = 0.00333


def test_bh_step_up_property_and_order_invariance():
    # p_(3) fails its own threshold but a later one passes -> all up to it rejected
    p = np.array([0.01, 0.02, 0.04, 0.04, 0.9])  # thresholds .01 .02 .03 .04 .05
    assert S.benjamini_hochberg(p, 0.05).tolist() == [True, True, True, True, False]
    perm = np.array([4, 2, 0, 3, 1])
    assert S.benjamini_hochberg(p[perm], 0.05).tolist() == [False, True, True, True, True]


def test_bh_adjusted_pvalues_known():
    p = np.array([0.01, 0.04, 0.03, 0.005])
    # sorted: .005 .01 .03 .04 -> *4/rank: .02 .02 .04 .04
    assert S.bh_adjusted_pvalues(p) == pytest.approx([0.02, 0.04, 0.04, 0.02])
    assert S.bh_adjusted_pvalues([]).size == 0


def test_multiple_testing_nan_counts_as_a_test():
    p = np.array([0.011, np.nan, np.nan, np.nan])
    assert S.bonferroni(p, 0.05)[0]              # m = 4 (NaNs count): 0.011 <= 0.05/4 = 0.0125
    p2 = np.array([0.02, np.nan, np.nan, np.nan])
    assert S.bonferroni(np.array([0.02]), 0.05)[0]
    assert not S.bonferroni(p2, 0.05)[0]         # NaNs still inflate m
    assert not S.benjamini_hochberg(p2, 0.05)[0]
    assert not S.bonferroni(p2, 0.05)[1:].any()


def test_fdr_control_on_simulated_nulls():
    rng = np.random.default_rng(19)
    fdp = []
    for _ in range(200):
        z = rng.standard_normal(200)
        z[:20] += 4.0  # 20 true signals
        p = S.tstat_to_pvalue(z)
        rej = S.benjamini_hochberg(p, 0.10)
        if rej.sum():
            fdp.append(rej[20:].sum() / rej.sum())
    assert np.mean(fdp) < 0.12  # FDR <= alpha * m0/m = 0.09


def test_tstat_to_pvalue():
    assert S.tstat_to_pvalue(1.959963984540054) == pytest.approx(0.05, abs=1e-9)
    assert S.tstat_to_pvalue(1.6448536269514722, two_sided=False) == pytest.approx(0.05, abs=1e-9)
    assert S.tstat_to_pvalue(float("nan")) == 1.0
    assert S.tstat_to_pvalue(np.array([0.0, -1.959963984540054])) == pytest.approx([1.0, 0.05])


# ----------------------------------------------------------- bootstrap ------
def test_bootstrap_ci_covers_and_is_reproducible():
    rng = np.random.default_rng(20)
    r = rng.normal(0.0006, 0.01, 1500)
    ci = S.stationary_block_bootstrap_ci(r, S.sharpe, n_boot=800, seed=3)
    lo, hi = ci
    assert lo < S.sharpe(r) < hi
    assert ci.point == pytest.approx(S.sharpe(r))
    assert ci["lo"] == lo and ci.hi == hi
    again = S.stationary_block_bootstrap_ci(r, S.sharpe, n_boot=800, seed=3)
    assert tuple(again) == tuple(ci)
    other = S.stationary_block_bootstrap_ci(r, S.sharpe, n_boot=800, seed=4)
    assert tuple(other) != tuple(ci)
    # width ~ 2*1.96*se(SR); se of annualized SR ~ sqrt(252/n)
    assert (hi - lo) == pytest.approx(2 * 1.96 * math.sqrt(252 / 1500), rel=0.25)


def test_bootstrap_custom_stat_and_default():
    rng = np.random.default_rng(21)
    r = rng.normal(0.001, 0.01, 600)
    lo, hi = S.stationary_block_bootstrap_ci(r, np.mean, n_boot=500, seed=0)
    assert lo < r.mean() < hi
    se = r.std(ddof=1) / math.sqrt(r.size)
    assert (hi - lo) == pytest.approx(2 * 1.96 * se, rel=0.3)
    default = S.stationary_block_bootstrap_ci(r)  # stat defaults to sharpe
    assert default.point == pytest.approx(S.sharpe(r))
    assert math.isnan(S.stationary_block_bootstrap_ci([0.1, 0.2])[0])


def test_bootstrap_coverage_frequency():
    """~95% of 95% CIs for the mean should contain the truth (iid data)."""
    rng = np.random.default_rng(22)
    hits, reps = 0, 150
    for i in range(reps):
        r = rng.normal(0.0, 0.01, 400)
        lo, hi = S.stationary_block_bootstrap_ci(r, np.mean, n_boot=300, seed=i)
        hits += lo <= 0.0 <= hi
    assert hits / reps > 0.85


def test_block_bootstrap_wider_than_iid_for_autocorrelated_series():
    rng = np.random.default_rng(23)
    n = 3000
    eps = rng.standard_normal(n)
    x = np.empty(n)
    x[0] = eps[0]
    for i in range(1, n):
        x[i] = 0.6 * x[i - 1] + eps[i]
    blocky = S.stationary_block_bootstrap_ci(x, np.mean, n_boot=600, seed=0, block_len=40)
    iid = S.stationary_block_bootstrap_ci(x, np.mean, n_boot=600, seed=0, block_len=1)
    assert (blocky[1] - blocky[0]) > 1.4 * (iid[1] - iid[0])


def test_stationary_indices_are_contiguous_blocks():
    rng = np.random.default_rng(24)
    idx = S._stationary_indices(50, 20, 5.0, rng)
    assert idx.shape == (20, 50) and idx.min() >= 0 and idx.max() < 50
    steps = (np.diff(idx, axis=1) % 50) == 1
    assert 0.6 < steps.mean() < 0.95  # mostly consecutive, mean block ~5 -> ~80% continuation


def test_norm_helpers():
    assert S.norm_cdf(0.0) == 0.5
    assert S.norm_cdf(float("inf")) == 1.0 and S.norm_cdf(float("-inf")) == 0.0
    assert S.norm_ppf(0.975) == pytest.approx(1.959963984540054, abs=1e-9)
    assert S.norm_ppf(0.0) == float("-inf") and S.norm_ppf(1.0) == float("inf")
