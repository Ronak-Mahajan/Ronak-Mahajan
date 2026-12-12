"""Cross-sectional factor backtest with explicit, conservative timing.

Timing convention (the only one used anywhere in this package)
---------------------------------------------------------------
* ``signal.loc[t]`` is known at the CLOSE of day ``t`` (the DSL guarantees it
  uses data ``<= t`` only).
* The signal is traded ``delay`` days later, at the close of ``t + delay``.
  With the default ``delay=1`` you cannot trade on the close that produced the
  signal.
* The position earns close-to-close returns from ``t + delay`` to
  ``t + delay + horizon``.

So with ``delay=1, horizon=1`` the signal of day ``t`` is paired with
``close[t+2] / close[t+1] - 1``.

Portfolio: dollar-neutral, equal-weight top-minus-bottom quantile; long leg
sums to +1, short leg to -1 (gross 2).  Ties at a quantile boundary share the
remaining leg weight equally, so the book is a function of the signal VALUES
only and never of the order of the ticker columns.  For ``horizon > 1`` the book is the
average of the last ``horizon`` daily cohorts (Jegadeesh-Titman overlapping
portfolios), so ``ls_returns`` is always a series of NON-overlapping daily
returns and its Sharpe needs no overlap correction.

Costs: ``cost_bps`` is charged on every dollar traded (buys and sells), using
the change in target weights (price drift between rebalances is ignored).
"""

from __future__ import annotations

import math
from typing import Mapping

import numpy as np
import pandas as pd

__all__ = [
    "evaluate_factor",
    "forward_returns",
    "long_short_weights",
    "daily_ic",
    "ANNUALIZATION",
]

ANNUALIZATION = 252


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _nw_tstat(x: np.ndarray, lags: int | None = None) -> float:
    """Newey-West (Bartlett kernel) t-statistic of the mean of ``x``."""
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    n = x.size
    if n < 3:
        return float("nan")
    if lags is None:
        lags = int(math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0)))
    lags = int(max(0, min(lags, n - 1)))
    mu = x.mean()
    e = x - mu
    lrv = float(e @ e) / n
    for lag in range(1, lags + 1):
        w = 1.0 - lag / (lags + 1.0)
        lrv += 2.0 * w * float(e[lag:] @ e[:-lag]) / n
    if not lrv > 0:
        return float("nan")
    return float(mu / math.sqrt(lrv / n))


def _rowwise_corr(a: np.ndarray, b: np.ndarray, min_n: int) -> np.ndarray:
    """Pearson correlation of each row of ``a`` with the same row of ``b``."""
    mask = np.isfinite(a) & np.isfinite(b)
    n = mask.sum(axis=1)
    a0 = np.where(mask, a, 0.0)
    b0 = np.where(mask, b, 0.0)
    nn = np.where(n > 0, n, 1)
    ma = a0.sum(axis=1) / nn
    mb = b0.sum(axis=1) / nn
    da = np.where(mask, a - ma[:, None], 0.0)
    db = np.where(mask, b - mb[:, None], 0.0)
    cov = (da * db).sum(axis=1)
    va = (da * da).sum(axis=1)
    vb = (db * db).sum(axis=1)
    ok = (n >= min_n) & (va > 0) & (vb > 0)
    out = np.full(a.shape[0], np.nan)
    out[ok] = cov[ok] / np.sqrt(va[ok] * vb[ok])
    return out


def _rowwise_rank(x: np.ndarray) -> np.ndarray:
    return pd.DataFrame(x, copy=False).rank(axis=1, method="average").to_numpy()


def _ffill(a: np.ndarray) -> np.ndarray:
    """Forward-fill NaNs down each column (causal)."""
    mask = np.isfinite(a)
    idx = np.where(mask, np.arange(a.shape[0])[:, None], 0)
    np.maximum.accumulate(idx, axis=0, out=idx)
    out = np.take_along_axis(a, idx, axis=0)
    out[~np.take_along_axis(mask, idx, axis=0)] = np.nan
    return out


def _sharpe(r: np.ndarray) -> float:
    r = np.asarray(r, dtype=float)
    r = r[np.isfinite(r)]
    if r.size < 2:
        return float("nan")
    sd = r.std(ddof=1)
    if not sd > 0:
        return float("nan")
    return float(r.mean() / sd * math.sqrt(ANNUALIZATION))


def _max_drawdown(r: np.ndarray) -> float:
    """Most negative peak-to-trough move of the compounded equity curve (<= 0)."""
    if r.size == 0:
        return float("nan")
    eq = np.cumprod(1.0 + np.clip(r, -0.999999, None))
    peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))[1:]
    return float((eq / peak - 1.0).min())


def _aligned(signal: pd.DataFrame, panel: Mapping[str, pd.DataFrame]):
    close = panel["close"]
    if not isinstance(signal, pd.DataFrame):
        raise TypeError("signal must be a DataFrame (dates x tickers)")
    if not (signal.index.equals(close.index) and signal.columns.equals(close.columns)):
        signal = signal.reindex(index=close.index, columns=close.columns)
    # C (row-major) copies: row-wise sums are then bit-reproducible regardless of
    # the memory layout pandas happened to give the incoming frames
    S = np.array(signal.to_numpy(dtype=float, na_value=np.nan), dtype=float, order="C", copy=True)
    C = np.ascontiguousarray(close.to_numpy(dtype=float, na_value=np.nan))
    S[~np.isfinite(S)] = np.nan
    # a name is in the universe on day t only if it has a close on day t
    S[~np.isfinite(C)] = np.nan
    return S, C, close


def _forward_returns_arr(C: np.ndarray, horizon: int, delay: int) -> np.ndarray:
    T = C.shape[0]
    F = np.full(C.shape, np.nan)
    lead = delay + horizon
    if T > lead:
        with np.errstate(all="ignore"):
            F[: T - lead] = C[lead:] / C[delay: T - horizon] - 1.0
    F[~np.isfinite(F)] = np.nan
    return F


def forward_returns(panel: Mapping[str, pd.DataFrame], horizon: int = 1, delay: int = 1) -> pd.DataFrame:
    """Return ``close[t+delay+horizon] / close[t+delay] - 1`` indexed by signal date ``t``.

    This is the *label* a signal dated ``t`` is scored against.  It is future
    information relative to ``t`` and must never be fed back into a signal.
    """
    close = panel["close"]
    F = _forward_returns_arr(np.ascontiguousarray(close.to_numpy(dtype=float, na_value=np.nan)),
                             int(horizon), int(delay))
    return pd.DataFrame(F, index=close.index, columns=close.columns)


def _weights_arr(S: np.ndarray, n_quantiles: int, min_assets: int) -> np.ndarray:
    """Top-minus-bottom quantile weights, one row per signal date.

    Each leg has ``k = n // n_quantiles`` slots of weight ``1 / k``.  Names are
    ordered by signal value; a group of tied names that straddles the edge of
    a leg shares the slots it overlaps equally (a group of ``g`` names that
    overlaps ``m`` long slots gives each member ``m / (g * k)``).  Without ties
    this is the plain equal-weight quantile book.  With mass ties (``sign(x)``,
    short ``ts_rank`` windows) the old column-order tie-break built a static
    "last tickers minus first tickers" book unrelated to the signal; now a tie
    group lying in both legs nets to zero and the book shrinks instead.
    """
    valid = np.isfinite(S)
    n = valid.sum(axis=1)
    k = n // n_quantiles
    with np.errstate(all="ignore"):
        hi = np.where(valid, S, -np.inf).max(axis=1)
        lo = np.where(valid, S, np.inf).min(axis=1)
    ok = (n >= min_assets) & (k >= 1) & (hi > lo)
    df = pd.DataFrame(S, copy=False)
    rmin = df.rank(axis=1, method="min").to_numpy()      # 1-based ascending rank of the tie group's first slot
    rmax = df.rank(axis=1, method="max").to_numpy()      # ... and of its last slot
    g = rmax - rmin + 1.0                                # tie-group size (NaN for missing names)
    kk = np.where(ok, k, 1)[:, None].astype(float)
    nn = n[:, None].astype(float)
    with np.errstate(invalid="ignore"):
        long_ = np.clip(kk - (nn - rmax), 0.0, g) / g    # share of the top-k slots held by each member
        short_ = np.clip(kk - (rmin - 1.0), 0.0, g) / g  # share of the bottom-k slots
    W = (long_ - short_) / kk
    W[~valid] = 0.0
    W[~ok] = 0.0
    return W


def long_short_weights(signal: pd.DataFrame, n_quantiles: int = 5, min_assets: int | None = None) -> pd.DataFrame:
    """Equal-weight top-minus-bottom quantile weights per signal date.

    Long leg sums to +1, short leg to -1.  Rows with fewer than ``min_assets``
    valid names (default ``2 * n_quantiles``) or a constant signal are all-zero.
    Ties at the edge of a leg share the remaining weight equally (never broken
    by column order); a tie group that reaches into both legs nets out, so a
    signal with mass ties gets a book smaller than gross 2.
    """
    if min_assets is None:
        min_assets = 2 * n_quantiles
    S = np.array(signal.to_numpy(dtype=float, na_value=np.nan), dtype=float, order="C", copy=True)
    S[~np.isfinite(S)] = np.nan
    W = _weights_arr(S, int(n_quantiles), int(min_assets))
    return pd.DataFrame(W, index=signal.index, columns=signal.columns)


def daily_ic(signal: pd.DataFrame, panel: Mapping[str, pd.DataFrame], horizon: int = 1,
             delay: int = 1, min_assets: int = 10) -> pd.DataFrame:
    """Daily Pearson and Spearman IC series (columns ``ic``, ``rank_ic``)."""
    S, C, close = _aligned(signal, panel)
    F = _forward_returns_arr(C, int(horizon), int(delay))
    ic, ric = _ic_arrays(S, F, min_assets)
    return pd.DataFrame({"ic": ic, "rank_ic": ric}, index=close.index)


def _ic_arrays(S: np.ndarray, F: np.ndarray, min_assets: int):
    both = np.isfinite(S) & np.isfinite(F)
    Sm = np.where(both, S, np.nan)
    Fm = np.where(both, F, np.nan)
    ic = _rowwise_corr(Sm, Fm, min_assets)
    ric = _rowwise_corr(_rowwise_rank(Sm), _rowwise_rank(Fm), min_assets)
    return ic, ric


# --------------------------------------------------------------------------- #
# main entry point
# --------------------------------------------------------------------------- #
def evaluate_factor(
    signal: pd.DataFrame,
    panel: Mapping[str, pd.DataFrame],
    horizon: int = 1,
    n_quantiles: int = 5,
    cost_bps: float = 5.0,
    delay: int = 1,
    min_assets: int | None = None,
    return_series: bool = False,
) -> dict:
    """Score a cross-sectional signal.  See the module docstring for timing.

    Returns a dict with (at least) the contract keys:

    ic_mean          mean daily Pearson IC between signal[t] and the forward
                     return close[t+delay+horizon]/close[t+delay]-1
    rank_ic_mean     mean daily Spearman (rank) IC
    rank_ic_ir       mean / std of the daily rank-IC series (not annualised)
    ic_tstat_nw      Newey-West t-stat of the daily RANK-IC series (lags >=
                     horizon-1 to cover overlapping labels); the Pearson
                     version is ``pearson_ic_tstat_nw``
    ls_returns       pd.Series of daily NET long-short returns (non-overlapping)
    ls_sharpe        annualised Sharpe of ``ls_returns`` (net of costs)
    ls_sharpe_gross  same before costs
    turnover         mean daily one-way turnover as a fraction of the gross
                     book (0 = never trade, 1 = replace the whole book daily)
    max_drawdown     worst peak-to-trough of compounded net equity (<= 0)
    n_days           number of daily observations in ``ls_returns``
    coverage         share of (date, ticker) cells with a close that also have
                     a finite signal

    All values other than the return series are plain Python scalars.
    ``ls_returns_gross`` (the same book before costs) is always included: the
    selection-bias statistics are computed on gross returns, whose no-skill
    distribution is centred on zero.  With ``return_series=True`` the dict
    also carries ``ic_series`` and ``rank_ic_series``.
    """
    horizon = int(horizon)
    delay = int(delay)
    n_quantiles = int(n_quantiles)
    if horizon < 1:
        raise ValueError("horizon must be >= 1")
    if delay < 0:
        raise ValueError("delay must be >= 0")
    if n_quantiles < 2:
        raise ValueError("n_quantiles must be >= 2")
    if min_assets is None:
        min_assets = 2 * n_quantiles

    S, C, close = _aligned(signal, panel)
    T, N = C.shape
    dates = close.index

    # ---- information coefficients ---------------------------------------
    F = _forward_returns_arr(C, horizon, delay)
    ic, ric = _ic_arrays(S, F, min_assets)
    ic_v = ic[np.isfinite(ic)]
    ric_v = ric[np.isfinite(ric)]
    ic_mean = float(ic_v.mean()) if ic_v.size else float("nan")
    ric_mean = float(ric_v.mean()) if ric_v.size else float("nan")
    ric_sd = float(ric_v.std(ddof=1)) if ric_v.size > 1 else float("nan")
    ric_ir = float(ric_mean / ric_sd) if ric_sd and ric_sd > 0 else float("nan")

    def _lags(n: int) -> int:
        base = int(math.floor(4.0 * (max(n, 1) / 100.0) ** (2.0 / 9.0)))
        return max(base, horizon - 1)

    ric_t = _nw_tstat(ric_v, _lags(ric_v.size))
    ic_t = _nw_tstat(ic_v, _lags(ic_v.size))

    # ---- portfolio --------------------------------------------------------
    W = _weights_arr(S, n_quantiles, min_assets)  # cohort weights by signal date
    H = np.zeros((T, N))  # H[s] = book held over (s-1, s]
    for j in range(horizon):
        lag = delay + 1 + j
        if lag < T:
            H[lag:] += W[: T - lag]
    H /= horizon

    Cff = _ffill(C)
    R = np.zeros((T, N))
    with np.errstate(all="ignore"):
        R[1:] = Cff[1:] / Cff[:-1] - 1.0
    R[~np.isfinite(R)] = 0.0  # no price yet / missing -> no P&L

    gross = (H * R).sum(axis=1)
    dH = np.abs(np.diff(H, axis=0, prepend=np.zeros((1, N)))).sum(axis=1)
    cost = dH * (float(cost_bps) * 1e-4)
    net = gross - cost

    active = np.abs(H).sum(axis=1) > 0
    if active.any():
        first = int(np.argmax(active))
        net_s = net[first:]
        gross_s = gross[first:]
        idx = dates[first:]
        turnover = float(dH[first:].mean() / 4.0)
        legs = (H[first:] > 0).sum(axis=1)
        names_per_leg = float(legs[legs > 0].mean()) if (legs > 0).any() else 0.0
        gross_exposure = float(np.abs(H[first:]).sum(axis=1).mean())
    else:
        net_s = np.array([], dtype=float)
        gross_s = np.array([], dtype=float)
        idx = dates[:0]
        turnover = float("nan")
        names_per_leg = 0.0
        gross_exposure = 0.0

    ls_returns = pd.Series(net_s, index=idx, name="ls_returns")
    n_close = int(np.isfinite(C).sum())
    coverage = float(np.isfinite(S).sum() / n_close) if n_close else 0.0

    out = {
        "ic_mean": ic_mean,
        "rank_ic_mean": ric_mean,
        "rank_ic_ir": ric_ir,
        "ic_tstat_nw": ric_t,
        "ls_returns": ls_returns,
        "ls_returns_gross": pd.Series(gross_s, index=idx, name="ls_returns_gross"),
        "ls_sharpe": _sharpe(net_s),
        "ls_sharpe_gross": _sharpe(gross_s),
        "turnover": turnover,
        "max_drawdown": _max_drawdown(net_s),
        "n_days": int(net_s.size),
        "coverage": coverage,
        # ---- extras (scalars only) ------------------------------------
        "rank_ic_tstat_nw": ric_t,
        "pearson_ic_tstat_nw": ic_t,
        "n_ic_days": int(ric_v.size),
        "ls_ann_return": float(net_s.mean() * ANNUALIZATION) if net_s.size else float("nan"),
        "ls_ann_return_gross": float(gross_s.mean() * ANNUALIZATION) if gross_s.size else float("nan"),
        "ls_ann_vol": float(net_s.std(ddof=1) * math.sqrt(ANNUALIZATION)) if net_s.size > 1 else float("nan"),
        "names_per_leg": names_per_leg,
        "gross_exposure": gross_exposure,      # mean sum of |weights|; 2 unless ties shrink the book
        "horizon": horizon,
        "delay": delay,
        "n_quantiles": n_quantiles,
        "cost_bps": float(cost_bps),
    }
    if return_series:
        out["ic_series"] = pd.Series(ic, index=dates, name="ic")
        out["rank_ic_series"] = pd.Series(ric, index=dates, name="rank_ic")
    return out
