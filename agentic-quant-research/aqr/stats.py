"""Selection-bias-aware performance statistics.

Everything here is pure numpy + the standard library (no scipy).

References
----------
* Bailey & Lopez de Prado (2012), "The Sharpe Ratio Efficient Frontier"   -> PSR
* Bailey & Lopez de Prado (2014), "The Deflated Sharpe Ratio"             -> DSR
* Bailey, Borwein, Lopez de Prado & Zhu (2017), "The Probability of
  Backtest Overfitting"                                                   -> CSCV / PBO
* Newey & West (1987)                                                     -> HAC t-stat
* Benjamini & Hochberg (1995)                                             -> FDR control
* Politis & Romano (1994)                                                 -> stationary bootstrap

Conventions
-----------
* ``returns`` are per-period (daily) simple returns; NaNs are dropped.
* Every Sharpe ratio that crosses a function boundary is ANNUALIZED
  (``periods_per_year`` = 252 by default).  That includes ``sr_benchmark``,
  ``var_sharpe`` / ``var_trial_sharpes`` (variance of annualized Sharpes) and
  the output of :func:`expected_max_sharpe`.  Internally PSR/DSR work in
  per-period units, which is where the Bailey-LdP standard error is defined.
"""
from __future__ import annotations

import itertools
import math
import warnings
from statistics import NormalDist
from typing import Callable, Iterable, Optional, Sequence

import numpy as np

try:  # pandas is a hard dep of the project, but stats.py works without it
    import pandas as pd
except Exception:  # pragma: no cover
    pd = None  # type: ignore

__all__ = [
    "sharpe",
    "sharpe_std_error",
    "probabilistic_sharpe",
    "expected_max_sharpe",
    "deflated_sharpe",
    "deflated_sharpe_report",
    "min_track_record_length",
    "effective_n_trials",
    "pbo_cscv",
    "pbo_holdout",
    "newey_west_tstat",
    "tstat_to_pvalue",
    "benjamini_hochberg",
    "bh_adjusted_pvalues",
    "bonferroni",
    "stationary_block_bootstrap_ci",
    "norm_cdf",
    "norm_ppf",
    "PBOResult",
    "BootstrapCI",
]

EULER_GAMMA = 0.5772156649015329
_N = NormalDist()


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def norm_cdf(x: float) -> float:
    """Standard normal CDF (handles +-inf / nan)."""
    if x != x:  # nan
        return float("nan")
    if x == float("inf"):
        return 1.0
    if x == float("-inf"):
        return 0.0
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


def norm_ppf(p: float) -> float:
    """Standard normal inverse CDF."""
    if p != p:
        return float("nan")
    if p <= 0.0:
        return float("-inf")
    if p >= 1.0:
        return float("inf")
    return _N.inv_cdf(p)


def _clean(x) -> np.ndarray:
    """1-D float array with NaN/inf removed."""
    a = np.asarray(x, dtype=float).ravel()
    return a[np.isfinite(a)]


def _moments(r: np.ndarray):
    """mean, std (ddof=1), skewness, kurtosis (non-excess; normal = 3)."""
    n = r.size
    mu = r.mean()
    d = r - mu
    m2 = float(np.mean(d * d))
    if m2 <= 0.0:
        return mu, 0.0, 0.0, 3.0
    sd = math.sqrt(m2 * n / (n - 1)) if n > 1 else 0.0
    skew = float(np.mean(d ** 3)) / m2 ** 1.5
    kurt = float(np.mean(d ** 4)) / m2 ** 2
    return mu, sd, skew, kurt


# --------------------------------------------------------------------------- #
# Sharpe ratio, PSR, DSR
# --------------------------------------------------------------------------- #
def sharpe(returns, periods_per_year: int = 252, annualize: bool = True) -> float:
    """Sharpe ratio of a per-period return series (rf = 0).

    Returns NaN for fewer than 2 observations or zero volatility.
    """
    r = _clean(returns)
    if r.size < 2:
        return float("nan")
    sd = r.std(ddof=1)
    if not sd > 0.0:
        return float("nan")
    sr = r.mean() / sd
    return float(sr * math.sqrt(periods_per_year)) if annualize else float(sr)


def sharpe_std_error(returns, periods_per_year: int = 252, annualize: bool = True) -> float:
    """Standard error of the Sharpe estimate under non-normal iid returns
    (Mertens 2002 / Bailey-LdP 2012):

        se(SR) = sqrt( (1 - g3*SR + (g4-1)/4 * SR^2) / (n-1) )      [per-period]
    """
    r = _clean(returns)
    n = r.size
    if n < 3:
        return float("nan")
    mu, sd, skew, kurt = _moments(r)
    if not sd > 0.0:
        return float("nan")
    sr = mu / sd
    var = (1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr) / (n - 1)
    if var <= 0.0:
        return float("nan")
    se = math.sqrt(var)
    return se * math.sqrt(periods_per_year) if annualize else se


def probabilistic_sharpe(returns, sr_benchmark: float = 0.0, periods_per_year: int = 252) -> float:
    """Probabilistic Sharpe Ratio: P(true SR > sr_benchmark | data).

    ``sr_benchmark`` is ANNUALIZED (same units as :func:`sharpe`).

        PSR = Phi( (SR_hat - SR*) * sqrt(n-1) / sqrt(1 - g3*SR_hat + (g4-1)/4*SR_hat^2) )

    with SR in per-period units, g3 = skewness, g4 = kurtosis.
    """
    r = _clean(returns)
    n = r.size
    if n < 3:
        return float("nan")
    mu, sd, skew, kurt = _moments(r)
    if not sd > 0.0:
        return float("nan")
    sr = mu / sd
    sr_star = float(sr_benchmark) / math.sqrt(periods_per_year)
    denom_var = 1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr
    if denom_var <= 0.0:
        return float("nan")
    z = (sr - sr_star) * math.sqrt(n - 1) / math.sqrt(denom_var)
    return norm_cdf(z)


def expected_max_sharpe(n_trials: int, var_sharpe: float, mean_sharpe: float = 0.0) -> float:
    """Expected maximum Sharpe among ``n_trials`` independent zero-skill trials
    whose Sharpe estimates have cross-sectional variance ``var_sharpe``
    (Bailey & Lopez de Prado 2014, eq. for SR_0; the "False Strategy Theorem"):

        E[max SR] ~= mean + sqrt(V) * ( (1-g)*Phi^-1(1 - 1/N) + g*Phi^-1(1 - 1/(N*e)) )

    Output is in the same units as sqrt(var_sharpe) (annualized if the trial
    Sharpes were annualized).  N <= 1 means no selection -> ``mean_sharpe``.
    """
    n = int(n_trials) if n_trials == n_trials else 1
    v = float(var_sharpe) if var_sharpe == var_sharpe else 0.0
    if n <= 1 or v <= 0.0:
        return float(mean_sharpe)
    z = (1.0 - EULER_GAMMA) * norm_ppf(1.0 - 1.0 / n) + EULER_GAMMA * norm_ppf(1.0 - 1.0 / (n * math.e))
    return float(mean_sharpe + math.sqrt(v) * z)


def deflated_sharpe(returns, n_trials: int, var_trial_sharpes: float, periods_per_year: int = 252,
                    mean_trial_sharpes: float = 0.0) -> float:
    """Deflated Sharpe Ratio (Bailey & Lopez de Prado 2014).

    DSR = PSR(SR_0) where SR_0 = E[max Sharpe of ``n_trials`` skill-less trials]
    given the cross-trial variance of (annualized) Sharpe estimates.
    It is the probability that the true Sharpe is positive *after* accounting
    for having picked the best of ``n_trials``; DSR > 0.95 ~ significant at 5%.

    ``var_trial_sharpes`` must be the variance of ANNUALIZED trial Sharpes
    measured on a sample comparable to ``returns``.

    Use ONE basis for everything that goes in: if ``returns`` are gross of
    costs, the trial must have been picked by gross Sharpe and
    ``var_trial_sharpes`` must be the variance of gross trial Sharpes (whose
    no-skill mean is zero, as the formula assumes).  Net-of-cost Sharpes of
    random formulas are centred well below zero and spread out by turnover
    differences, so a net return series compared with a zero-mean benchmark
    built from gross (or net) variances is not this statistic.  For a net
    basis pass ``mean_trial_sharpes`` = the mean net trial Sharpe.

    Calibration caveats: the expected-maximum formula assumes ``n_trials``
    independent trials.  It is conservative for correlated trials and too
    lenient for ADAPTIVE search (hill-climbing pushes the best-of-N above the
    iid maximum); calibrate against null runs of the actual search when that
    matters.
    """
    sr0 = expected_max_sharpe(n_trials, var_trial_sharpes, mean_trial_sharpes)
    return probabilistic_sharpe(returns, sr_benchmark=sr0, periods_per_year=periods_per_year)


def deflated_sharpe_report(returns, n_trials: int, var_trial_sharpes: float, periods_per_year: int = 252) -> dict:
    """DSR plus everything needed to audit it."""
    r = _clean(returns)
    sr0 = expected_max_sharpe(n_trials, var_trial_sharpes)
    return {
        "sharpe": sharpe(r, periods_per_year),
        "sharpe_se": sharpe_std_error(r, periods_per_year),
        "psr_vs_zero": probabilistic_sharpe(r, 0.0, periods_per_year),
        "n_trials": int(n_trials),
        "var_trial_sharpes": float(var_trial_sharpes) if var_trial_sharpes == var_trial_sharpes else float("nan"),
        "expected_max_sharpe_null": sr0,
        "dsr": probabilistic_sharpe(r, sr0, periods_per_year),
        "n_obs": int(r.size),
    }


def min_track_record_length(returns, sr_benchmark: float = 0.0, confidence: float = 0.95,
                            periods_per_year: int = 252) -> float:
    """Minimum number of observations needed for PSR(sr_benchmark) >= confidence
    (Bailey & LdP 2012).  inf if the observed Sharpe does not exceed the benchmark."""
    r = _clean(returns)
    if r.size < 3:
        return float("nan")
    mu, sd, skew, kurt = _moments(r)
    if not sd > 0.0:
        return float("nan")
    sr = mu / sd
    sr_star = sr_benchmark / math.sqrt(periods_per_year)
    if sr <= sr_star:
        return float("inf")
    z = norm_ppf(confidence)
    return 1.0 + (1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr) * (z / (sr - sr_star)) ** 2


def effective_n_trials(returns_matrix, n_trials: Optional[int] = None, method: str = "eigen") -> float:
    """Effective number of independent trials behind a (T x M) matrix of trial returns.

    ``method="eigen"`` (default): the participation ratio of the correlation
    matrix C of the trial returns,

        N_eff = (sum lambda_i)^2 / sum lambda_i^2 = M^2 / sum_ij c_ij^2,

    with the sampling noise of the off-diagonal terms removed (independent
    series of length T have E[c_ij^2] = 1/(T-1), which would otherwise make M
    independent trials look like fewer).  It depends on SQUARED correlations,
    so a strategy and its sign-flipped copy count as one trial: M clones (or
    M/2 clones and their negations) give 1, M independent trials give ~M.

    ``method="avg_corr"``: N_eff = rho + (1 - rho) * N with rho the average
    pairwise correlation (Bailey & Lopez de Prado 2014, sec. 4).  Kept for
    reference; sign-flipped clones cancel in the average, so a family of
    mirrored copies looks fully independent.

    ``n_trials`` (default M) rescales the answer when only M of the N counted
    trials have a return series: N_eff * N / M for "eigen" (the unscored
    trials are assumed to be as redundant as the scored ones), N in the
    formula for "avg_corr".
    """
    m = _as_matrix(returns_matrix)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)  # all-NaN columns
        m = m[:, np.nanstd(m, axis=0) > 0]
    k = m.shape[1]
    n = int(n_trials) if n_trials is not None else k
    if k < 2:
        return float(n)
    if pd is not None:
        c = pd.DataFrame(m).corr().to_numpy()
    else:  # pragma: no cover
        c = np.corrcoef(np.nan_to_num(m), rowvar=False)
    iu = np.triu_indices(k, 1)
    if method in ("avg_corr", "average"):
        rho = float(np.nanmean(c[iu]))
        rho = min(max(rho, 0.0), 1.0)
        return float(rho + (1.0 - rho) * n)
    if method != "eigen":
        raise ValueError(f"unknown method {method!r}; use 'eigen' or 'avg_corr'")
    c2 = np.nan_to_num(c[iu]) ** 2
    t_eff = int(np.isfinite(m).any(axis=1).sum())
    noise = 1.0 / max(t_eff - 1, 1)                       # E[c^2] of two independent series
    off = max(2.0 * float(np.sum(c2 - noise)), 0.0)       # sum over i != j, noise removed
    n_eff = k * k / (k + off)
    return float(min(max(n_eff, 1.0), k) * n / k)


# --------------------------------------------------------------------------- #
# Probability of Backtest Overfitting (CSCV)
# --------------------------------------------------------------------------- #
class PBOResult(float):
    """The PBO as a float, with the audit trail attached.

    Attributes: ``logits`` (one per CSCV split), ``n_combinations``,
    ``n_strategies``, ``n_splits``, ``oos_rank_of_is_best`` (relative ranks),
    ``is_oos_slope`` (regression slope of OOS on IS Sharpe of the IS-best;
    negative = performance degradation), ``prob_oos_loss`` (share of splits
    where the IS-best strategy has a negative OOS Sharpe).
    Also indexable by those names: ``res["pbo"]``, ``res["logits"]``.
    """

    def __new__(cls, pbo, **details):
        obj = super().__new__(cls, pbo)
        obj._details = dict(details)
        obj._details["pbo"] = float(pbo)
        for k, v in details.items():
            setattr(obj, k, v)
        return obj

    def __getitem__(self, key):
        return self._details[key]

    def keys(self):
        return self._details.keys()

    def to_dict(self) -> dict:
        d = dict(self._details)
        for k, v in list(d.items()):
            if isinstance(v, np.ndarray):
                d[k] = v.tolist()
        return d


def _as_matrix(returns_matrix) -> np.ndarray:
    if pd is not None and isinstance(returns_matrix, (pd.DataFrame, pd.Series)):
        m = returns_matrix.to_numpy(dtype=float)
    else:
        m = np.asarray(returns_matrix, dtype=float)
    if m.ndim == 1:
        m = m[:, None]
    return m


def pbo_cscv(returns_matrix, n_splits: int = 10, periods_per_year: int = 252) -> PBOResult:
    """Probability of Backtest Overfitting via Combinatorially Symmetric
    Cross-Validation (Bailey, Borwein, Lopez de Prado & Zhu).

    Parameters
    ----------
    returns_matrix : (T x N) array / DataFrame, one column per strategy (trial).
    n_splits : even number S of contiguous time blocks.  All C(S, S/2) ways of
        choosing S/2 blocks as in-sample (IS) are enumerated; the complement is
        out-of-sample (OOS).

    For each split: pick the strategy with the best IS Sharpe, find its
    relative OOS rank w in (0,1) and logit = log(w / (1-w)).
    PBO = share of splits with logit <= 0, i.e. the IS winner is at or below
    the OOS median.  ~0.5 for pure noise, -> 0 when a strategy truly dominates.

    Only interpretable for a FIXED set of strategies.  If the columns were
    produced by an adaptive search over this same window (later trials bred
    from earlier winners), every "out-of-sample" block was seen by the search
    and PBO is biased towards "not overfit" -- use :func:`pbo_holdout` with a
    window the search never saw.

    Returns a :class:`PBOResult` (a float subclass carrying the logits etc.).
    NaN returns are treated as 0 (flat) so strategies stay comparable.
    """
    m = _as_matrix(returns_matrix)
    m = np.where(np.isfinite(m), m, 0.0)
    t, n = m.shape
    s = int(n_splits)
    if s % 2 == 1:
        s -= 1
    if n < 2 or s < 2 or t < 2 * s:
        return PBOResult(float("nan"), logits=np.array([]), n_combinations=0, n_strategies=n,
                         n_splits=s, oos_rank_of_is_best=np.array([]), is_oos_slope=float("nan"),
                         prob_oos_loss=float("nan"))

    # block sufficient statistics -> Sharpe of any union of blocks in O(S*N)
    edges = np.linspace(0, t, s + 1).astype(int)
    cnt = np.diff(edges).astype(float)                                  # (S,)
    bsum = np.stack([m[edges[i]:edges[i + 1]].sum(axis=0) for i in range(s)])       # (S,N)
    bsq = np.stack([(m[edges[i]:edges[i + 1]] ** 2).sum(axis=0) for i in range(s)])  # (S,N)
    tot_cnt, tot_sum, tot_sq = cnt.sum(), bsum.sum(axis=0), bsq.sum(axis=0)

    def _sr(c, sm, sq):
        mean = sm / c
        var = (sq - c * mean * mean) / max(c - 1.0, 1.0)
        with np.errstate(divide="ignore", invalid="ignore"):
            out = np.where(var > 0, mean / np.sqrt(np.maximum(var, 1e-300)), 0.0)
        return out * math.sqrt(periods_per_year)

    logits, ranks, is_best, oos_best = [], [], [], []
    for comb in itertools.combinations(range(s), s // 2):
        idx = list(comb)
        c_is = cnt[idx].sum()
        s_is, q_is = bsum[idx].sum(axis=0), bsq[idx].sum(axis=0)
        sr_is = _sr(c_is, s_is, q_is)
        sr_oos = _sr(tot_cnt - c_is, tot_sum - s_is, tot_sq - q_is)
        best = int(np.argmax(sr_is))
        # relative rank of the IS winner OOS (average rank for ties), in (0,1)
        below = float(np.sum(sr_oos < sr_oos[best]))
        ties = float(np.sum(sr_oos == sr_oos[best]))        # includes itself
        rank = below + (ties + 1.0) / 2.0                   # 1..N
        w = rank / (n + 1.0)
        logits.append(math.log(w / (1.0 - w)))
        ranks.append(w)
        is_best.append(sr_is[best])
        oos_best.append(sr_oos[best])

    logits_a = np.asarray(logits)
    is_a, oos_a = np.asarray(is_best), np.asarray(oos_best)
    slope = float(np.polyfit(is_a, oos_a, 1)[0]) if np.ptp(is_a) > 0 else float("nan")
    pbo = float(np.mean(logits_a <= 0.0))
    return PBOResult(pbo, logits=logits_a, n_combinations=len(logits), n_strategies=n, n_splits=s,
                     oos_rank_of_is_best=np.asarray(ranks), is_oos_slope=slope,
                     prob_oos_loss=float(np.mean(oos_a < 0.0)))


def pbo_holdout(is_returns, oos_returns, n_blocks: int = 10, periods_per_year: int = 252) -> PBOResult:
    """Backtest-overfitting check on a window the search never saw.

    CSCV (:func:`pbo_cscv`) takes its out-of-sample blocks from the same
    window the strategies were computed on.  That is fine for a fixed list of
    strategies, but an ADAPTIVE search (hill-climbing, an LLM reading a ledger)
    breeds clones of whatever was lucky on that whole window; the clones rank
    high in every half of it, and CSCV reports a reassuringly low PBO for pure
    noise.  Here the selection uses all of ``is_returns`` (T_is x N, what the
    search optimised) and the scoring uses ``oos_returns`` (T_oos x N, same
    columns, a later window that never fed back into the search):

    * the strategy with the best in-sample Sharpe is picked once;
    * the OOS window is cut into ``n_blocks`` contiguous blocks; in each block
      the pick's relative rank w among all N strategies gives a logit
      log(w / (1 - w));
    * the result is the share of blocks with logit <= 0 (pick at or below the
      OOS median).  ~0.5 for noise whether or not the search was adaptive,
      -> 0 when the pick is genuinely better.

    It is one pick scored on a handful of blocks, so it is noisy; read it next
    to ``oos_rank_full`` (relative rank of the pick over the whole OOS window)
    and ``oos_sharpe_full``.  ``prob_oos_loss`` is the share of blocks in which
    the pick's OOS Sharpe is negative.
    """
    a = _as_matrix(is_returns)
    b = _as_matrix(oos_returns)
    a = np.where(np.isfinite(a), a, 0.0)
    b = np.where(np.isfinite(b), b, 0.0)
    n = a.shape[1]
    nb = int(n_blocks)
    if b.shape[1] != n:
        raise ValueError("is_returns and oos_returns must have the same strategies (columns)")
    if n < 2 or nb < 1 or a.shape[0] < 3 or b.shape[0] < 2 * nb:
        return PBOResult(float("nan"), logits=np.array([]), n_combinations=0, n_strategies=n, n_splits=nb,
                         oos_rank_of_is_best=np.array([]), is_oos_slope=float("nan"),
                         prob_oos_loss=float("nan"), is_best=-1, oos_rank_full=float("nan"),
                         oos_sharpe_full=float("nan"), is_sharpe=float("nan"))

    def _sr(x):
        sd = x.std(axis=0, ddof=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(sd > 0, x.mean(axis=0) / np.where(sd > 0, sd, 1.0), 0.0) * math.sqrt(periods_per_year)

    def _rel_rank(sr, j):
        below = float(np.sum(sr < sr[j]))
        ties = float(np.sum(sr == sr[j]))                   # includes itself
        return (below + (ties + 1.0) / 2.0) / (n + 1.0)

    sr_is = _sr(a)
    best = int(np.argmax(sr_is))
    edges = np.linspace(0, b.shape[0], nb + 1).astype(int)
    logits, ranks, oos_best = [], [], []
    for i in range(nb):
        sr = _sr(b[edges[i]:edges[i + 1]])
        w = _rel_rank(sr, best)
        ranks.append(w)
        logits.append(math.log(w / (1.0 - w)))
        oos_best.append(sr[best])
    sr_full = _sr(b)
    logits_a, oos_a = np.asarray(logits), np.asarray(oos_best)
    return PBOResult(float(np.mean(logits_a <= 0.0)), logits=logits_a, n_combinations=nb, n_strategies=n,
                     n_splits=nb, oos_rank_of_is_best=np.asarray(ranks), is_oos_slope=float("nan"),
                     prob_oos_loss=float(np.mean(oos_a < 0.0)), is_best=best,
                     oos_rank_full=_rel_rank(sr_full, best), oos_sharpe_full=float(sr_full[best]),
                     is_sharpe=float(sr_is[best]))


# --------------------------------------------------------------------------- #
# HAC t-statistic
# --------------------------------------------------------------------------- #
def newey_west_tstat(x, lags: Optional[int] = None) -> float:
    """t-statistic of mean(x) != 0 with Newey-West (Bartlett kernel) HAC
    standard errors.

    ``lags=None`` uses the rule of thumb floor(4 * (n/100)^(2/9)).
    With ``lags=0`` this is exactly the ordinary t-stat mean / (s / sqrt(n))
    (s with ddof=1), thanks to the n/(n-1) small-sample correction.
    """
    a = _clean(x)
    n = a.size
    if n < 2:
        return float("nan")
    if lags is None:
        lags = int(math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0)))
    lags = int(max(0, min(int(lags), n - 1)))
    mu = a.mean()
    e = a - mu
    lrv = float(e @ e) / n
    for j in range(1, lags + 1):
        w = 1.0 - j / (lags + 1.0)
        lrv += 2.0 * w * float(e[j:] @ e[:-j]) / n
    var_mean = lrv / n * (n / (n - 1.0))
    if not var_mean > 0.0:
        return float("nan")
    return float(mu / math.sqrt(var_mean))


def tstat_to_pvalue(t, two_sided: bool = True):
    """Normal-approximation p-value(s) for t-stat(s). NaN t -> p = 1 (cannot reject)."""
    arr = np.atleast_1d(np.asarray(t, dtype=float))
    out = np.ones_like(arr)
    for i, v in enumerate(arr):
        if v == v:
            out[i] = 2.0 * (1.0 - norm_cdf(abs(v))) if two_sided else 1.0 - norm_cdf(v)
    return float(out[0]) if np.ndim(t) == 0 else out


# --------------------------------------------------------------------------- #
# multiple testing
# --------------------------------------------------------------------------- #
def bh_adjusted_pvalues(pvals) -> np.ndarray:
    """Benjamini-Hochberg adjusted p-values (q-values). NaN p-values count as
    tests (they are trials!) with p = 1."""
    p = np.asarray(pvals, dtype=float).ravel().copy()
    p[~np.isfinite(p)] = 1.0
    m = p.size
    if m == 0:
        return p
    order = np.argsort(p, kind="mergesort")
    ranked = p[order] * m / np.arange(1, m + 1)
    ranked = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(m)
    out[order] = np.minimum(ranked, 1.0)
    return out


def benjamini_hochberg(pvals, alpha: float = 0.05) -> np.ndarray:
    """Boolean rejection mask controlling the false discovery rate at ``alpha``
    (step-up procedure: reject the k smallest p-values, k = max{i: p_(i) <= i*alpha/m})."""
    return bh_adjusted_pvalues(pvals) <= alpha


def bonferroni(pvals, alpha: float = 0.05) -> np.ndarray:
    """Boolean rejection mask controlling the family-wise error rate at ``alpha``
    (reject p <= alpha / m).  NaN p-values count as tests and are not rejected."""
    p = np.asarray(pvals, dtype=float).ravel().copy()
    p[~np.isfinite(p)] = 1.0
    m = p.size
    if m == 0:
        return np.zeros(0, dtype=bool)
    return p <= alpha / m


# --------------------------------------------------------------------------- #
# stationary block bootstrap
# --------------------------------------------------------------------------- #
class BootstrapCI(tuple):
    """``(lo, hi)`` tuple with extras: ``.lo .hi .point .se .level .block_len
    .n_boot .p_le_zero`` and dict-style access (``ci["lo"]``)."""

    def __new__(cls, lo, hi, **extra):
        obj = super().__new__(cls, (float(lo), float(hi)))
        obj._d = {"lo": float(lo), "hi": float(hi), **extra}
        return obj

    def __getattr__(self, name):
        d = object.__getattribute__(self, "_d")
        if name in d:
            return d[name]
        raise AttributeError(name)

    def __getitem__(self, key):
        if isinstance(key, str):
            return self._d[key]
        return tuple.__getitem__(self, key)

    def to_dict(self) -> dict:
        return dict(self._d)


def _stationary_indices(n: int, n_boot: int, block_len: float, rng: np.random.Generator) -> np.ndarray:
    """(n_boot x n) index matrix for the Politis-Romano stationary bootstrap:
    geometric block lengths with mean ``block_len``, circular wrap-around."""
    p = 1.0 / max(float(block_len), 1.0)
    restart = rng.random((n_boot, n)) < p
    restart[:, 0] = True
    starts = rng.integers(0, n, size=(n_boot, n))
    pos = np.arange(n)[None, :]
    last = np.maximum.accumulate(np.where(restart, pos, 0), axis=1)
    base = np.take_along_axis(starts, last, axis=1)
    return (base + pos - last) % n


def stationary_block_bootstrap_ci(returns, stat: Optional[Callable] = None, n_boot: int = 1000,
                                  seed: Optional[int] = 0, block_len: Optional[float] = None,
                                  level: float = 0.95) -> BootstrapCI:
    """Percentile confidence interval for ``stat(returns)`` using the
    stationary block bootstrap (preserves serial dependence such as
    volatility clustering / autocorrelated factor returns).

    ``stat`` defaults to the annualized :func:`sharpe`.  ``block_len`` is the
    mean block length (default ~ n^(1/3), at least 2).  Returns a
    :class:`BootstrapCI`, usable as ``lo, hi = ...`` or ``res["lo"]``.
    """
    r = _clean(returns)
    n = r.size
    fn = stat if stat is not None else sharpe
    if n < 4:
        return BootstrapCI(float("nan"), float("nan"), point=float("nan"), se=float("nan"), level=level,
                           block_len=float("nan"), n_boot=0, p_le_zero=float("nan"))
    if block_len is None:
        block_len = max(2.0, round(n ** (1.0 / 3.0)))
    rng = np.random.default_rng(seed)
    idx = _stationary_indices(n, int(n_boot), block_len, rng)
    samples = r[idx]                                                     # (n_boot, n)
    if fn is sharpe:
        sd = samples.std(axis=1, ddof=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            vals = np.where(sd > 0, samples.mean(axis=1) / sd, np.nan) * math.sqrt(252)
    else:
        vals = np.array([float(fn(row)) for row in samples])
    vals = vals[np.isfinite(vals)]
    point = float(fn(r))
    if vals.size == 0:
        return BootstrapCI(float("nan"), float("nan"), point=point, se=float("nan"), level=level,
                           block_len=float(block_len), n_boot=0, p_le_zero=float("nan"))
    a = (1.0 - level) / 2.0
    lo, hi = np.quantile(vals, [a, 1.0 - a])
    return BootstrapCI(lo, hi, point=point, se=float(vals.std(ddof=1)) if vals.size > 1 else float("nan"),
                       level=level, block_len=float(block_len), n_boot=int(vals.size),
                       p_le_zero=float(np.mean(vals <= 0.0)))
