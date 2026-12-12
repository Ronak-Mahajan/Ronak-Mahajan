"""Shared types for the agentic research loop: Trial record + Proposer protocol."""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, replace
from typing import Any, Optional, Protocol, runtime_checkable

import numpy as np
import pandas as pd

__all__ = ["Trial", "Proposer", "scalar_metrics", "get_dsl", "get_backtest", "metric"]


def get_dsl(dsl=None):
    """Return the DSL module (lazy import so the agents package imports even
    while aqr.dsl is unavailable; a stub can be injected for tests)."""
    if dsl is not None:
        return dsl
    from aqr import dsl as _dsl
    return _dsl


def get_backtest(evaluate_factor=None):
    """Return the ``evaluate_factor`` callable (lazy import / injectable)."""
    if evaluate_factor is not None:
        return evaluate_factor
    from aqr.backtest import evaluate_factor as _ef
    return _ef


def scalar_metrics(metrics: Optional[dict]) -> Optional[dict]:
    """JSON-safe copy of a metrics dict: keeps scalars only (drops Series such
    as ``ls_returns``), numpy -> python, NaN/inf -> None."""
    if metrics is None:
        return None
    out: dict[str, Any] = {}
    for k, v in metrics.items():
        if isinstance(v, (pd.Series, pd.DataFrame, np.ndarray, list, tuple, dict)):
            continue
        if isinstance(v, (bool, np.bool_)):
            out[k] = bool(v)
        elif isinstance(v, (int, np.integer)):
            out[k] = int(v)
        elif isinstance(v, (float, np.floating)):
            f = float(v)
            out[k] = f if math.isfinite(f) else None
        elif isinstance(v, str) or v is None:
            out[k] = v
    return out


def metric(metrics: Optional[dict], key: str, default: float = float("nan")) -> float:
    """Safe float lookup in a metrics dict (None / missing / non-numeric -> default)."""
    if not metrics:
        return default
    v = metrics.get(key)
    if v is None:
        return default
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return f


@dataclass
class Trial:
    """One proposed expression and everything that happened to it.

    EVERY proposal becomes a Trial in the ledger - including unparsable,
    duplicate and rejected ones - because the number of trials is what
    deflates the Sharpe ratio of whatever survives.
    """

    expr: str
    metrics_train: Optional[dict] = None
    metrics_valid: Optional[dict] = None
    accepted: bool = False
    reason: str = ""
    round: int = 0
    proposer: str = ""
    # --- audit extras -------------------------------------------------------
    trial_id: int = -1
    canonical: Optional[str] = None          # canonical DSL string (None if unparsable)
    complexity: Optional[int] = None
    stage: str = ""                          # gate where the trial stopped (or "accepted")
    max_corr: Optional[float] = None         # max |corr| with library factors at review time
    elapsed: float = 0.0
    timestamp: float = field(default_factory=time.time)
    same_signal_as: Optional[int] = None     # trial_id whose TRAIN signal is rank-identical (stage "duplicate_signal")
    mirror_of: Optional[int] = None          # trial_id whose TRAIN signal is the exact negation of this one

    #: stages that are not new trials: the expression (or its signal) was already in the ledger
    DUPLICATE_STAGES = ("duplicate", "duplicate_signal")
    #: stages reached only after the train significance gate; what happened next depends on the
    #: library (built from validation outcomes) or on validation itself
    POST_TRAIN_STAGES = ("accepted", "valid", "corr")

    @property
    def is_duplicate(self) -> bool:
        """True for an exact re-proposal ("duplicate") and for a formula whose
        train signal ranks the stocks exactly like an earlier trial's
        ("duplicate_signal", e.g. ``cs_rank(x)`` after ``x``).  Neither is a new
        test, so neither counts towards N or spends budget; both stay in the
        ledger."""
        return self.stage in self.DUPLICATE_STAGES

    @property
    def evaluated(self) -> bool:
        """True if a train backtest was actually run (a real 'look' at the data)."""
        return self.metrics_train is not None

    def train(self, key: str, default: float = float("nan")) -> float:
        return metric(self.metrics_train, key, default)

    def valid(self, key: str, default: float = float("nan")) -> float:
        return metric(self.metrics_valid, key, default)

    @property
    def passed_train(self) -> bool:
        """Did the trial clear every TRAIN gate up to and including significance?"""
        return (self.accepted or self.stage in self.POST_TRAIN_STAGES or self.stage == "passed_train"
                or self.metrics_valid is not None
                or (self.stage == "eval_error" and "validation" in (self.reason or "")))

    def train_view(self) -> "Trial":
        """Copy with everything that depends on VALIDATION removed.

        This is what proposers are given.  Validation metrics are dropped, and
        the three outcomes that can follow the train significance gate
        (accepted / failed validation / redundant with a library member, where
        the library itself is made of validated factors) collapse into one
        opaque stage ``"passed_train"``.  A proposer therefore cannot learn,
        directly or through rejection reasons, which factors survived
        validation, and cannot adapt to the validation set.
        """
        if not self.passed_train:
            return replace(self, metrics_valid=None, accepted=False, max_corr=None, elapsed=0.0)
        return replace(self, metrics_valid=None, accepted=False, max_corr=None, elapsed=0.0,
                       stage="passed_train",
                       reason="passed the train significance gate (redundancy and held-out outcomes are "
                              "not shown to proposers)")

    def to_record(self) -> dict:
        return {
            "type": "trial",
            "trial_id": self.trial_id,
            "round": self.round,
            "proposer": self.proposer,
            "expr": self.expr,
            "canonical": self.canonical,
            "complexity": self.complexity,
            "accepted": bool(self.accepted),
            "stage": self.stage,
            "reason": self.reason,
            "max_corr": None if self.max_corr is None or not math.isfinite(self.max_corr) else float(self.max_corr),
            "metrics_train": scalar_metrics(self.metrics_train),
            "metrics_valid": scalar_metrics(self.metrics_valid),
            "elapsed": round(float(self.elapsed), 4),
            "timestamp": self.timestamp,
            "same_signal_as": self.same_signal_as,
            "mirror_of": self.mirror_of,
        }

    @classmethod
    def from_record(cls, rec: dict) -> "Trial":
        return cls(
            expr=rec.get("expr", ""),
            metrics_train=rec.get("metrics_train"),
            metrics_valid=rec.get("metrics_valid"),
            accepted=bool(rec.get("accepted", False)),
            reason=rec.get("reason", ""),
            round=int(rec.get("round", 0)),
            proposer=rec.get("proposer", ""),
            trial_id=int(rec.get("trial_id", -1)),
            canonical=rec.get("canonical"),
            complexity=rec.get("complexity"),
            stage=rec.get("stage", ""),
            max_corr=rec.get("max_corr"),
            elapsed=float(rec.get("elapsed", 0.0)),
            timestamp=float(rec.get("timestamp", 0.0)),
            same_signal_as=rec.get("same_signal_as"),
            mirror_of=rec.get("mirror_of"),
        )


@runtime_checkable
class Proposer(Protocol):
    """Anything that turns the trial history into new candidate expressions.

    ``history`` is every trial so far (rejected ones included) as a
    :meth:`Trial.train_view`: TRAIN metrics only.  The research loop strips
    validation metrics and validation-dependent outcomes before a proposer
    sees them, so a proposer cannot fit to the validation set even by
    accident.  Returning fewer than ``n`` (or an empty list) is fine.
    """

    name: str

    def propose(self, history: list[Trial], n: int) -> list[str]:  # pragma: no cover - protocol
        ...
