"""Append-only trial ledger.

The ledger is the audit trail AND the statistical input for deflation: the
deflated Sharpe ratio needs (a) how many trials were run and (b) the variance
of the Sharpe ratios across those trials.  Nothing is ever removed or
rewritten; each trial is flushed to disk as one JSON line the moment it is
recorded, so a crash cannot lose (hide) trials.
"""
from __future__ import annotations

import json
import math
import os
import time
from collections import Counter
from typing import Iterable, Optional

import numpy as np
import pandas as pd

from .base import Trial, metric

__all__ = ["TrialLedger"]


class TrialLedger:
    """Append-only JSONL ledger of every trial (accepted, rejected, broken).

    Parameters
    ----------
    path : JSONL file (None -> in-memory only).
    mode : ``"append"`` (default) loads an existing file and keeps appending -
        trials from earlier sessions on the same data keep counting, which is
        the honest thing.  ``"fresh"`` starts a new ledger; an existing file is
        *rotated* to ``<path>.<unix-time>.bak`` (never deleted).
    """

    def __init__(self, path: Optional[str] = None, mode: str = "append"):
        if mode not in ("append", "fresh"):
            raise ValueError("mode must be 'append' or 'fresh'")
        self.path = os.fspath(path) if path is not None else None
        self.trials: list[Trial] = []
        self.events: list[dict] = []
        self._seen: set[str] = set()
        self._fh = None
        if self.path is not None:
            d = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(d, exist_ok=True)
            if os.path.exists(self.path) and os.path.getsize(self.path) > 0:
                if mode == "fresh":
                    os.replace(self.path, f"{self.path}.{int(time.time())}.bak")
                else:
                    self._load(self.path)
            self._fh = open(self.path, "a", encoding="utf-8")

    # ------------------------------------------------------------------ io --
    def _load(self, path: str) -> None:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue  # torn last line after a crash; never fatal
                if rec.get("type") == "event":
                    self.events.append(rec)
                else:
                    t = Trial.from_record(rec)
                    self.trials.append(t)
                    if t.canonical:
                        self._seen.add(t.canonical)

    @classmethod
    def load(cls, path: str) -> "TrialLedger":
        """Read-only view of a ledger file (does not open it for writing)."""
        led = cls(None)
        led._load(path)
        led.path = os.fspath(path)
        return led

    def _write(self, rec: dict) -> None:
        if self._fh is not None:
            self._fh.write(json.dumps(rec, default=str, allow_nan=False) + "\n")
            self._fh.flush()

    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -------------------------------------------------------------- append --
    def append(self, trial: Trial) -> Trial:
        """Record a trial (assigns ``trial_id``) and flush it to disk."""
        trial.trial_id = len(self.trials)
        self.trials.append(trial)
        if trial.canonical:
            self._seen.add(trial.canonical)
        self._write(trial.to_record())
        return trial

    def log_event(self, event: str, **payload) -> dict:
        rec = {"type": "event", "event": event, "timestamp": time.time(), **payload}
        self.events.append(rec)
        self._write(rec)
        return rec

    def seen(self, canonical: str) -> bool:
        """Has this canonical expression already been tried?"""
        return canonical in self._seen

    # ------------------------------------------------------ test-set guard --
    @property
    def test_touched(self) -> bool:
        return any(e.get("event") == "test_touched" for e in self.events)

    def mark_test_touched(self, **payload) -> None:
        self.log_event("test_touched", **payload)

    # -------------------------------------------------------------- counts --
    def __len__(self) -> int:
        return len(self.trials)

    def __iter__(self):
        return iter(self.trials)

    @property
    def n_records(self) -> int:
        """All ledger rows, duplicates included."""
        return len(self.trials)

    @property
    def n_trials(self) -> int:
        """Number of distinct trials = every proposal except exact re-proposals
        of an expression already in the ledger.  Unparsable / too-complex /
        rejected proposals all count: this is deliberately conservative and is
        the N that feeds :func:`aqr.stats.deflated_sharpe`."""
        return sum(1 for t in self.trials if not t.is_duplicate)

    @property
    def n_evaluated(self) -> int:
        """Trials for which a train backtest was actually run."""
        return sum(1 for t in self.trials if t.evaluated)

    @property
    def n_valid_looks(self) -> int:
        """How many times the validation set was consulted."""
        return sum(1 for t in self.trials if t.metrics_valid is not None)

    @property
    def n_accepted(self) -> int:
        return sum(1 for t in self.trials if t.accepted)

    @property
    def accepted(self) -> list[Trial]:
        return [t for t in self.trials if t.accepted]

    # ------------------------------------------------------- deflation input --
    def trial_sharpes(self, split: str = "train", key: str = "ls_sharpe") -> np.ndarray:
        """Finite Sharpe ratios (annualized, as produced by the backtest) of all
        evaluated trials on ``split``."""
        attr = "metrics_train" if split == "train" else "metrics_valid"
        vals = [metric(getattr(t, attr), key) for t in self.trials]
        a = np.asarray(vals, dtype=float)
        return a[np.isfinite(a)]

    def sharpe_variance(self, split: str = "train", key: str = "ls_sharpe") -> float:
        """Cross-trial variance of Sharpe ratios - V in the DSR formula.
        NaN with fewer than 2 evaluated trials."""
        s = self.trial_sharpes(split, key)
        return float(np.var(s, ddof=1)) if s.size >= 2 else float("nan")

    def best_trial(self, key: str = "ls_sharpe", split: str = "train") -> Optional[Trial]:
        attr = "metrics_train" if split == "train" else "metrics_valid"
        best, best_v = None, -math.inf
        for t in self.trials:
            v = metric(getattr(t, attr), key)
            if math.isfinite(v) and v > best_v:
                best, best_v = t, v
        return best

    # -------------------------------------------------------------- reports --
    def summary(self) -> dict:
        stages = Counter(t.stage or ("accepted" if t.accepted else "rejected") for t in self.trials)
        by_prop: dict[str, dict] = {}
        for t in self.trials:
            d = by_prop.setdefault(t.proposer, {"proposed": 0, "evaluated": 0, "accepted": 0})
            d["proposed"] += 1
            d["evaluated"] += int(t.evaluated)
            d["accepted"] += int(t.accepted)
        s = self.trial_sharpes()
        return {
            "n_records": self.n_records,
            "n_trials": self.n_trials,
            "n_evaluated": self.n_evaluated,
            "n_valid_looks": self.n_valid_looks,
            "n_accepted": self.n_accepted,
            "by_stage": dict(stages),
            "by_proposer": by_prop,
            "sharpe_variance_train": self.sharpe_variance(),
            "max_trial_sharpe_train": float(s.max()) if s.size else float("nan"),
            "mean_trial_sharpe_train": float(s.mean()) if s.size else float("nan"),
            "test_touched": self.test_touched,
        }

    def to_frame(self) -> pd.DataFrame:
        """Flat DataFrame: one row per trial, metrics prefixed train_/valid_."""
        rows = []
        for t in self.trials:
            row = {"trial_id": t.trial_id, "round": t.round, "proposer": t.proposer, "expr": t.expr,
                   "canonical": t.canonical, "complexity": t.complexity, "accepted": t.accepted,
                   "stage": t.stage, "reason": t.reason, "max_corr": t.max_corr}
            for prefix, m in (("train_", t.metrics_train), ("valid_", t.metrics_valid)):
                if m:
                    for k, v in m.items():
                        if isinstance(v, (int, float, np.integer, np.floating)) or v is None:
                            row[prefix + k] = v
            rows.append(row)
        return pd.DataFrame(rows)
