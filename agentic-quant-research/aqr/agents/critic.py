"""The critic: a fixed, pre-registered set of gates every proposal must pass.

Gates, in order (cheapest first):

1. ``parse``       - expression must parse in the DSL
2. ``complexity``  - complexity(node) <= max_complexity
2a. ``scale``      - the signal must be scale-free per ticker (``dsl.is_scale_free``):
                     unchanged when one stock's prices are multiplied by c and its
                     volumes divided by c.  Price / volume LEVELS in a split-adjusted
                     file embed split factors from the future, so comparing them
                     across stocks is look-ahead; ratios, returns and dollar volume
                     are fine.
2b. ``lookback``   - dsl.lookback(node) <= max_lookback (the loop passes its train
                     burn-in), so every trial is scored on the same dates
                     (gates 1-2b touch no data)
3. ``coverage``    - enough non-missing signal on train
4. ``tstat``       - TRAIN rank-IC Newey-West t-stat >= min_tstat  (one-sided:
                     a factor with a significantly *negative* IC is rejected;
                     proposing ``neg(expr)`` is a new, counted trial)
5. ``corr``        - max |rank corr| with library factors <= max_corr
6. ``valid``       - VALIDATION rank-IC t-stat >= min_valid_tstat (confirmation
                     on data the proposers never optimise against)

The thresholds are fixed before the loop starts and never adapt to results:
an adaptive critic would itself be an untracked source of selection.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from .base import get_dsl, metric

__all__ = ["Critic", "Verdict"]


@dataclass
class Verdict:
    accepted: bool
    stage: str
    reason: str
    max_corr: Optional[float] = None
    corr_with: Optional[str] = None

    def __bool__(self) -> bool:
        return self.accepted


class Critic:
    def __init__(self, max_complexity: int = 25, min_coverage: float = 0.5, max_corr: float = 0.7,
                 min_tstat: float = 2.0, min_valid_tstat: Optional[float] = 1.0,
                 tstat_key: str = "ic_tstat_nw", dsl=None, require_scale_free: bool = True,
                 max_lookback: Optional[int] = None):
        self.require_scale_free = bool(require_scale_free)
        self.max_lookback = None if max_lookback is None else int(max_lookback)
        self.max_complexity = int(max_complexity)
        self.min_coverage = float(min_coverage)
        self.max_corr = float(max_corr)
        self.min_tstat = float(min_tstat)
        self.min_valid_tstat = None if min_valid_tstat is None else float(min_valid_tstat)
        self.tstat_key = tstat_key
        self._dsl = dsl

    def config(self) -> dict:
        return {"max_complexity": self.max_complexity, "min_coverage": self.min_coverage,
                "max_corr": self.max_corr, "min_tstat": self.min_tstat,
                "min_valid_tstat": self.min_valid_tstat, "tstat_key": self.tstat_key,
                "require_scale_free": self.require_scale_free, "max_lookback": self.max_lookback}

    # ---------------------------------------------------------------- gates --
    def check_syntax(self, expr: str, dsl=None, max_lookback: Optional[int] = None):
        """Gates 1-2b (no data touched). Returns (verdict, node, canonical, complexity);
        verdict.accepted means 'may proceed to evaluation'.  ``max_lookback`` is the
        caller's limit (the loop's burn-in); the tighter of it and the critic's own applies."""
        d = get_dsl(dsl or self._dsl)
        if not isinstance(expr, str) or not expr.strip():
            return Verdict(False, "parse", "unparsable: empty expression"), None, None, None
        try:
            node = d.parse(expr)
            canonical = d.to_str(node)
            cx = int(d.complexity(node))
        except Exception as e:  # any DSL error = unparsable
            return Verdict(False, "parse", f"unparsable: {type(e).__name__}: {str(e)[:160]}"), None, None, None
        if cx > self.max_complexity:
            return (Verdict(False, "complexity", f"complexity {cx} > limit {self.max_complexity}"),
                    node, canonical, cx)
        if self.require_scale_free and hasattr(d, "is_scale_free") and not d.is_scale_free(node):
            return (Verdict(False, "scale", "not scale-free: the signal depends on a stock's price / volume "
                                            "level, which in split-adjusted data embeds future split factors"),
                    node, canonical, cx)
        limits = [x for x in (self.max_lookback, max_lookback) if x is not None]
        if limits and hasattr(d, "lookback"):
            lb, lim = int(d.lookback(node)), int(min(limits))
            if lb > lim:
                return (Verdict(False, "lookback", f"lookback {lb} rows > limit {lim} (train burn-in)"),
                        node, canonical, cx)
        return Verdict(True, "syntax", "ok"), node, canonical, cx

    def tstat(self, metrics: Optional[dict]) -> float:
        """Rank-IC t-stat from a metrics dict (NW t-stat; falls back to IR*sqrt(n))."""
        t = metric(metrics, self.tstat_key)
        if not math.isfinite(t):
            ir, n = metric(metrics, "rank_ic_ir"), metric(metrics, "n_days")
            if math.isfinite(ir) and math.isfinite(n) and n > 1:
                t = ir * math.sqrt(n)
        return t

    def check_train(self, signal: Optional[pd.DataFrame], metrics_train: Optional[dict], library=None) -> Verdict:
        """Gates 3-5 on TRAIN data."""
        cov = metric(metrics_train, "coverage")
        if not math.isfinite(cov) and signal is not None and signal.size:
            cov = float(signal.notna().to_numpy().mean())
        if not math.isfinite(cov) or cov < self.min_coverage:
            return Verdict(False, "coverage", f"coverage {cov:.2f} < {self.min_coverage:.2f}")
        t = self.tstat(metrics_train)
        if not math.isfinite(t):
            return Verdict(False, "tstat", "degenerate signal: rank-IC t-stat undefined")
        if t < self.min_tstat:
            return Verdict(False, "tstat", f"train rank-IC t-stat {t:.2f} < {self.min_tstat:.2f}")
        if library is not None and len(library) and signal is not None:
            c, who = library.max_abs_correlation(signal)
            if c > self.max_corr:
                return Verdict(False, "corr", f"|corr| {c:.2f} > {self.max_corr:.2f} with library factor {who}",
                               max_corr=c, corr_with=who)
            return Verdict(True, "train", "ok", max_corr=c, corr_with=who)
        return Verdict(True, "train", "ok", max_corr=0.0)

    def check_valid(self, metrics_valid: Optional[dict]) -> Verdict:
        """Gate 6 on VALIDATION data (skipped when min_valid_tstat is None)."""
        if self.min_valid_tstat is None:
            return Verdict(True, "accepted", "accepted (no validation gate)")
        t = self.tstat(metrics_valid)
        if not math.isfinite(t):
            return Verdict(False, "valid", "validation rank-IC t-stat undefined")
        if t < self.min_valid_tstat:
            return Verdict(False, "valid", f"validation rank-IC t-stat {t:.2f} < {self.min_valid_tstat:.2f}")
        return Verdict(True, "accepted", f"accepted (valid t-stat {t:.2f})")
