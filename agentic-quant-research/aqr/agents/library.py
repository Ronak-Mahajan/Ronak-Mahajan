"""Factor library: accepted factors, their correlations, and combinations."""
from __future__ import annotations

import json
import math
import warnings
from dataclasses import dataclass, field
from typing import Mapping, Optional

import numpy as np
import pandas as pd

from .base import get_dsl, metric, scalar_metrics

__all__ = ["FactorLibrary", "FactorRecord", "signal_correlation", "cs_rank_centered"]


def _subsample_rows(df: pd.DataFrame, max_dates: Optional[int]) -> pd.DataFrame:
    if max_dates is None or len(df) <= max_dates:
        return df
    idx = np.unique(np.linspace(0, len(df) - 1, max_dates).round().astype(int))
    return df.iloc[idx]


def signal_correlation(a: pd.DataFrame, b: pd.DataFrame, max_dates: Optional[int] = 250,
                       min_names: int = 5) -> float:
    """Average cross-sectional Spearman correlation between two signals.

    For each date (subsampled to at most ``max_dates`` evenly spaced common
    dates) rank both signals across the names where both are present and
    correlate; return the mean over dates.  NaN if there is no usable date.
    """
    idx = a.index.intersection(b.index)
    cols = a.columns.intersection(b.columns)
    if len(idx) == 0 or len(cols) < min_names:
        return float("nan")
    a2 = _subsample_rows(a.loc[idx, cols], max_dates)
    b2 = b.loc[a2.index, cols]
    x = a2.to_numpy(dtype=float)
    y = b2.to_numpy(dtype=float)
    ok = np.isfinite(x) & np.isfinite(y)
    xr = pd.DataFrame(np.where(ok, x, np.nan)).rank(axis=1).to_numpy()
    yr = pd.DataFrame(np.where(ok, y, np.nan)).rank(axis=1).to_numpy()
    n = ok.sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)  # all-NaN dates
        xm = xr - np.nanmean(xr, axis=1, keepdims=True)
        ym = yr - np.nanmean(yr, axis=1, keepdims=True)
        num = np.nansum(xm * ym, axis=1)
        den = np.sqrt(np.nansum(xm * xm, axis=1) * np.nansum(ym * ym, axis=1))
        rho = np.where((den > 0) & (n >= min_names), num / den, np.nan)
    if not np.isfinite(rho).any():
        return float("nan")
    return float(np.nanmean(rho))


def cs_rank_centered(signal: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional percentile rank mapped to [-0.5, 0.5] (NaN preserved).
    Makes heterogeneous factors comparable before combining."""
    return signal.rank(axis=1, pct=True) - 0.5


@dataclass
class FactorRecord:
    expr: str
    metrics_train: dict = field(default_factory=dict)
    metrics_valid: Optional[dict] = None
    proposer: str = ""
    round: int = 0
    trial_id: int = -1
    ls_returns_train: Optional[pd.Series] = None
    signal_sample: Optional[pd.DataFrame] = None   # subsampled train signal, for correlation checks

    def to_record(self) -> dict:
        return {"expr": self.expr, "proposer": self.proposer, "round": self.round, "trial_id": self.trial_id,
                "metrics_train": scalar_metrics(self.metrics_train),
                "metrics_valid": scalar_metrics(self.metrics_valid)}


class FactorLibrary:
    """Accepted factors plus the machinery the critic and the final evaluation need.

    * ``max_abs_correlation(signal)`` - redundancy check for a candidate
    * ``correlation_matrix()`` - signal (rank) correlation between members
    * ``combine(panel, method)`` - equal-weight or IC-weighted composite signal
      (weights come from TRAIN metrics only; never from test)
    """

    def __init__(self, max_corr_dates: int = 250, dsl=None):
        self.factors: list[FactorRecord] = []
        self.max_corr_dates = max_corr_dates
        self._dsl = dsl

    # ----------------------------------------------------------- container --
    def __len__(self) -> int:
        return len(self.factors)

    def __iter__(self):
        return iter(self.factors)

    def __contains__(self, expr: str) -> bool:
        return any(f.expr == expr for f in self.factors)

    @property
    def exprs(self) -> list[str]:
        return [f.expr for f in self.factors]

    def add(self, expr: str, signal: Optional[pd.DataFrame] = None, metrics_train: Optional[dict] = None,
            metrics_valid: Optional[dict] = None, proposer: str = "", round: int = 0,
            trial_id: int = -1) -> FactorRecord:
        """Add an accepted factor. ``signal`` is its TRAIN signal (a subsample is
        cached for correlation checks)."""
        if expr in self:
            raise ValueError(f"factor already in library: {expr}")
        mt = metrics_train or {}
        ls = mt.get("ls_returns")
        rec = FactorRecord(
            expr=expr, metrics_train=dict(mt), metrics_valid=dict(metrics_valid) if metrics_valid else None,
            proposer=proposer, round=round, trial_id=trial_id,
            ls_returns_train=ls if isinstance(ls, pd.Series) else None,
            signal_sample=None if signal is None else
            _subsample_rows(signal, self.max_corr_dates).astype("float32"),
        )
        self.factors.append(rec)
        return rec

    # ---------------------------------------------------------- correlation --
    def max_abs_correlation(self, signal: pd.DataFrame) -> tuple[float, Optional[str]]:
        """(max |rank corr| with any member, that member's expr). (0.0, None) when empty."""
        best, who = 0.0, None
        for f in self.factors:
            if f.signal_sample is None:
                continue
            c = signal_correlation(signal, f.signal_sample, max_dates=None)
            if math.isfinite(c) and abs(c) > best:
                best, who = abs(c), f.expr
        return best, who

    def correlation_matrix(self) -> pd.DataFrame:
        """Signal rank-correlation matrix of library members (train sample)."""
        names = self.exprs
        k = len(names)
        m = np.eye(k)
        for i in range(k):
            for j in range(i + 1, k):
                si, sj = self.factors[i].signal_sample, self.factors[j].signal_sample
                c = signal_correlation(si, sj, max_dates=None) if si is not None and sj is not None else float("nan")
                m[i, j] = m[j, i] = c
        return pd.DataFrame(m, index=names, columns=names)

    def returns_correlation_matrix(self) -> pd.DataFrame:
        """Correlation of members' train long-short return series."""
        cols = {f.expr: f.ls_returns_train for f in self.factors if f.ls_returns_train is not None}
        if not cols:
            return pd.DataFrame()
        return pd.DataFrame(cols).corr()

    # ---------------------------------------------------------- combination --
    def weights(self, method: str = "equal", key: str = "rank_ic_mean") -> dict[str, float]:
        """Combination weights (sum to 1).

        ``equal``: 1/K.  ``ic``: proportional to max(train rank IC, 0); falls
        back to equal weights if no member has a positive train IC.
        """
        k = len(self.factors)
        if k == 0:
            return {}
        if method in ("equal", "ew"):
            return {f.expr: 1.0 / k for f in self.factors}
        if method in ("ic", "ic_weighted"):
            raw = np.array([max(metric(f.metrics_train, key, 0.0), 0.0) for f in self.factors])
            raw = np.where(np.isfinite(raw), raw, 0.0)
            if raw.sum() <= 0:
                return {f.expr: 1.0 / k for f in self.factors}
            raw = raw / raw.sum()
            return {f.expr: float(w) for f, w in zip(self.factors, raw)}
        raise ValueError(f"unknown combination method: {method!r}")

    @staticmethod
    def combine_signals(signals: Mapping[str, pd.DataFrame], weights: Mapping[str, float]) -> pd.DataFrame:
        """Weighted average of cross-sectionally rank-centred signals.  A name
        missing in some factors is averaged over the factors where it exists
        (weights renormalised per cell); missing everywhere -> NaN."""
        num = den = None
        for expr, sig in signals.items():
            w = float(weights.get(expr, 0.0))
            if w == 0.0:
                continue
            z = cs_rank_centered(sig)
            ok = z.notna()
            contrib, wmask = z.fillna(0.0) * w, ok.astype(float) * abs(w)
            num = contrib if num is None else num.add(contrib, fill_value=0.0)
            den = wmask if den is None else den.add(wmask, fill_value=0.0)
        if num is None:
            return pd.DataFrame()
        return num / den.where(den > 0)

    def evaluate_signals(self, panel, dsl=None) -> dict[str, pd.DataFrame]:
        d = get_dsl(dsl or self._dsl)
        return {f.expr: d.evaluate(f.expr, panel) for f in self.factors}

    def combine(self, panel, method: str = "equal", dsl=None,
                signals: Optional[Mapping[str, pd.DataFrame]] = None) -> pd.DataFrame:
        """Composite signal of all members on ``panel`` (dates x tickers)."""
        if not self.factors:
            raise ValueError("cannot combine an empty library")
        sigs = signals if signals is not None else self.evaluate_signals(panel, dsl)
        return self.combine_signals(sigs, self.weights(method))

    # ------------------------------------------------------------------- io --
    def to_records(self) -> list[dict]:
        return [f.to_record() for f in self.factors]

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_records(), fh, indent=2)
