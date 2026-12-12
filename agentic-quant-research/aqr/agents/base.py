"""Shared types for the agentic research loop: Trial record + Proposer protocol."""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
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

    @property
    def is_duplicate(self) -> bool:
        return self.stage == "duplicate"

    @property
    def evaluated(self) -> bool:
        """True if a train backtest was actually run (a real 'look' at the data)."""
        return self.metrics_train is not None

    def train(self, key: str, default: float = float("nan")) -> float:
        return metric(self.metrics_train, key, default)

    def valid(self, key: str, default: float = float("nan")) -> float:
        return metric(self.metrics_valid, key, default)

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
        )


@runtime_checkable
class Proposer(Protocol):
    """Anything that turns the trial history into new candidate expressions.

    ``history`` is the full ledger so far (accepted AND rejected trials).
    Proposers must only use TRAIN metrics from it; validation metrics exist in
    the records for audit, not for search.  Returning fewer than ``n`` (or an
    empty list) is fine.
    """

    name: str

    def propose(self, history: list[Trial], n: int) -> list[str]:  # pragma: no cover - protocol
        ...
