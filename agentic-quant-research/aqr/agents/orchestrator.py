"""The research loop and the one-shot final evaluation.

Data discipline
---------------
* ``ResearchLoop`` receives the TRAIN and VALIDATION panels only.  There is no
  parameter through which a test panel could reach it.
* Proposers search against TRAIN metrics, and that is all they are shown: the
  history handed to ``propose`` is a list of ``Trial.train_view()`` copies with
  validation metrics and validation-dependent outcomes removed.
* VALIDATION is consulted only for trials that already passed every train gate
  (each look is counted).
* ``final_evaluation`` is the only function that takes the TEST panel.  It
  writes a ``test_touched`` event to the ledger and refuses to run a second
  time on the same ledger (unless ``force=True``, which is also logged).

One scoring convention for every split
--------------------------------------
A signal is always computed with warm-up history and scored on a window whose
first row already has that history:

* TRAIN: the first ``burn_in`` rows of the train panel (default 252, at most
  half the panel) are warm-up only.  Every trial is scored - IC and P&L - on
  the remaining rows, and a formula whose lookback exceeds the burn-in is
  rejected before it is backtested.  All trials therefore share one sample,
  so their Sharpes are comparable and their cross-trial variance means
  something.  (Scoring train cold-start instead would leave a long-lookback
  formula with a handful of P&L days and an absurd Sharpe.)
* VALIDATION / TEST: earlier rows are prepended before evaluating the DSL and
  the signal is cut back to the split's dates.  All DSL ops are causal, so
  this leaks nothing.

Returns/labels never cross a split boundary: the backtest of a split only sees
that split's prices.

Signal-level de-duplication
---------------------------
Before a trial is backtested its train signal is compared (cross-sectional
ranks on a fixed sample of dates) with every earlier trial's.  If the ranks
are identical - ``cs_rank(x)`` after ``x``, ``mul(x, 2)`` after ``x`` - it is
the same test: it is logged as ``duplicate_signal``, is not counted in N and
does not spend budget.  The comparison looks at features only, never at
returns.  An exact NEGATION of an earlier signal is a counted trial (choosing
the sign after seeing the data is a real selection step) and is tagged
``mirror_of``.
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from typing import Callable, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from .. import stats as S
from .base import Trial, get_backtest, get_dsl, metric, scalar_metrics
from .critic import Critic
from .ledger import TrialLedger
from .library import FactorLibrary

__all__ = ["ResearchLoop", "LoopResult", "final_evaluation", "concat_panels", "tail_panel", "format_report",
           "DEFAULT_BURN_IN"]

log = logging.getLogger("aqr.agents")

_PRICE_KEYS = ("open", "high", "low", "close", "volume")
DEFAULT_BURN_IN = 252            # = the DSL's longest window


def concat_panels(*panels: Mapping[str, pd.DataFrame]) -> dict:
    """Stack panels chronologically (used for causal warm-up history only).
    ``returns`` is recomputed from the stacked closes."""
    panels = [p for p in panels if p is not None]
    if len(panels) == 1:
        return dict(panels[0])
    out: dict[str, pd.DataFrame] = {}
    keys = [k for k in panels[0].keys() if k != "returns"]
    for k in keys:
        df = pd.concat([p[k] for p in panels if k in p], axis=0)
        df = df[~df.index.duplicated(keep="last")].sort_index()
        out[k] = df
    if "close" in out:
        out["returns"] = out["close"].pct_change(fill_method=None)
    return out


def tail_panel(panel: Mapping[str, pd.DataFrame], start_row: int) -> dict:
    """Rows ``start_row:`` of every frame (the scored part of a train panel)."""
    return {k: v.iloc[int(start_row):] for k, v in panel.items() if isinstance(v, pd.DataFrame)}


def resolve_burn_in(n_train: int, burn_in: Optional[int] = None) -> int:
    """``burn_in`` rows, or the default: 252, capped at half the train panel."""
    if burn_in is None:
        return int(min(DEFAULT_BURN_IN, n_train // 2))
    b = int(burn_in)
    if b < 0 or b >= n_train:
        raise ValueError(f"burn_in={b} must be in [0, {n_train}) for a train panel of {n_train} rows")
    return b


def _signal_on(expr: str, panel, history_panel, dsl) -> pd.DataFrame:
    """Signal on ``panel`` dates, using ``history_panel`` rows as warm-up."""
    if history_panel is None:
        return dsl.evaluate(expr, panel)
    full = dsl.evaluate(expr, concat_panels(history_panel, panel))
    return full.reindex(panel["close"].index)


class _SignalIndex:
    """Rank fingerprints of train signals, to spot formulas that are the same test.

    A fingerprint is the centred, unit-norm cross-sectional rank vector of the
    signal on ``max_dates`` evenly spaced scored dates.  The mean over dates of
    the dot product of two fingerprints is their average rank correlation; a
    value within ``tol`` of +1 means "same signal", of -1 "exact mirror".
    Only signal values are used - no returns - so this is not a look at the
    outcome.
    """

    def __init__(self, n_rows: int, max_dates: int = 32, tol: float = 1e-4):
        self.rows = np.unique(np.linspace(0, max(n_rows - 1, 0), min(max_dates, max(n_rows, 1))).round().astype(int))
        self.tol = float(tol)
        self._fp: Optional[np.ndarray] = None     # (capacity, D, N) float32
        self._live: Optional[np.ndarray] = None   # (capacity, D) bool: date usable for that trial
        self.ids: list[int] = []

    def fingerprint(self, signal: pd.DataFrame):
        x = signal.to_numpy(dtype=float, na_value=np.nan)[self.rows]
        x = np.where(np.isfinite(x), x, np.nan)
        r = pd.DataFrame(x).rank(axis=1).to_numpy()
        ok = np.isfinite(r)
        cnt = ok.sum(axis=1, keepdims=True)
        mean = np.where(ok, r, 0.0).sum(axis=1, keepdims=True) / np.maximum(cnt, 1)
        c = np.where(ok, r - mean, 0.0)
        norm = np.sqrt((c * c).sum(axis=1, keepdims=True))
        live = (norm[:, 0] > 0) & (cnt[:, 0] >= 5)
        fp = np.where(live[:, None], c / np.where(norm > 0, norm, 1.0), 0.0).astype(np.float32)
        return fp, live

    def match(self, fp_live) -> tuple[Optional[int], Optional[int]]:
        """(id of an earlier identical signal, id of an earlier exact mirror); None where there is none."""
        fp, live = fp_live
        k = len(self.ids)
        if k == 0 or not live.any():
            return None, None
        A, L = self._fp[:k], self._live[:k]
        dots = np.einsum("kdn,dn->kd", A, fp)                       # (k, D) rank correlation per date
        either = L | live[None, :]                                  # a date dead in both says nothing
        n = either.sum(axis=1)
        corr = np.where(n > 0, (dots * either).sum(axis=1) / np.maximum(n, 1), 0.0)
        same = np.flatnonzero(corr >= 1.0 - self.tol)
        mirror = np.flatnonzero(corr <= -(1.0 - self.tol))
        return (self.ids[int(same[0])] if same.size else None,
                self.ids[int(mirror[0])] if mirror.size else None)

    def add(self, trial_id: int, fp_live) -> None:
        fp, live = fp_live
        k = len(self.ids)
        if self._fp is None:
            self._fp = np.zeros((64,) + fp.shape, dtype=np.float32)
            self._live = np.zeros((64, fp.shape[0]), dtype=bool)
        elif k == self._fp.shape[0]:
            self._fp = np.concatenate([self._fp, np.zeros_like(self._fp)])
            self._live = np.concatenate([self._live, np.zeros_like(self._live)])
        self._fp[k], self._live[k] = fp, live
        self.ids.append(int(trial_id))


@dataclass
class LoopResult:
    library: FactorLibrary
    ledger: TrialLedger
    rounds: list = field(default_factory=list)
    trial_returns_train: Optional[pd.DataFrame] = None         # NET; columns = trial_id, every backtested trial
    trial_returns_train_gross: Optional[pd.DataFrame] = None   # same before costs
    budget: int = 0
    stopped: str = ""
    elapsed: float = 0.0
    pbo_train: float = float("nan")                            # CSCV on gross train returns of eligible trials
    config: dict = field(default_factory=dict)

    @property
    def n_trials(self) -> int:
        return self.ledger.n_trials

    @property
    def n_accepted(self) -> int:
        return len(self.library)

    def summary(self) -> dict:
        d = self.ledger.summary()
        d.update({"library": self.library.exprs, "budget": self.budget, "stopped": self.stopped,
                  "elapsed_sec": round(self.elapsed, 2), "n_rounds": len(self.rounds),
                  "pbo_train": self.pbo_train, "config": self.config})
        return d


class ResearchLoop:
    """Propose -> critique -> record, until the trial budget is spent.

    Parameters
    ----------
    panel_train, panel_valid : Panels (dict of DataFrames).  NEVER pass test data.
    proposers : objects with ``.name`` and ``.propose(history, n) -> list[str]``.
    critic : :class:`Critic` (default thresholds if None).
    budget : maximum number of distinct trials (duplicates are logged but free).
    seed : recorded in the ledger; proposers carry their own RNGs.
    round_size : proposals requested per round, split evenly across proposers.
    burn_in : leading train rows used as warm-up only (None: 252, at most half
        the panel).  Every trial is scored on the rows after it; formulas whose
        lookback exceeds it are rejected before any backtest.
    warmup : compute validation signals with train history as warm-up (causal).
    dedupe_signals : log rank-identical train signals as ``duplicate_signal``
        (free, not counted) instead of backtesting them again.
    redact_validation : hand proposers ``Trial.train_view()`` copies (default)
        rather than the raw ledger rows.
    evaluate_factor / dsl : dependency injection (defaults: aqr.backtest / aqr.dsl).
    """

    def __init__(self, panel_train, panel_valid, proposers: Sequence, critic: Optional[Critic] = None,
                 budget: int = 200, seed: int = 0, *, ledger: Optional[TrialLedger] = None,
                 library: Optional[FactorLibrary] = None, round_size: int = 20, horizon: int = 1,
                 n_quantiles: int = 5, cost_bps: float = 5.0, delay: int = 1, warmup: bool = True,
                 burn_in: Optional[int] = None, dedupe_signals: bool = True, redact_validation: bool = True,
                 max_stale_rounds: int = 3, max_rounds: Optional[int] = None, verbose: bool = False,
                 evaluate_factor: Optional[Callable] = None, dsl=None,
                 on_trial: Optional[Callable[[Trial], None]] = None):
        if not proposers:
            raise ValueError("need at least one proposer")
        self.panel_train = panel_train
        self.panel_valid = panel_valid
        self.proposers = list(proposers)
        self.critic = critic if critic is not None else Critic(dsl=dsl)
        self.budget = int(budget)
        self.seed = int(seed)
        self.ledger = ledger if ledger is not None else TrialLedger(None)
        self.library = library if library is not None else FactorLibrary(dsl=dsl)
        self.round_size = max(1, int(round_size))
        self.bt_kwargs = dict(horizon=int(horizon), n_quantiles=int(n_quantiles),
                              cost_bps=float(cost_bps), delay=int(delay))
        self.warmup = bool(warmup)
        n_train = int(len(panel_train["close"]))
        self.burn_in = resolve_burn_in(n_train, burn_in)
        self.panel_train_eval = tail_panel(panel_train, self.burn_in)      # the rows every trial is scored on
        self.n_train_eval = n_train - self.burn_in
        self.dedupe_signals = bool(dedupe_signals)
        self.redact_validation = bool(redact_validation)
        self.max_stale_rounds = int(max_stale_rounds)
        self.max_rounds = max_rounds
        self.verbose = verbose
        self._evaluate_factor = evaluate_factor
        self._dsl = dsl
        self.on_trial = on_trial
        self._trial_returns: dict[int, pd.Series] = {}
        self._trial_returns_gross: dict[int, pd.Series] = {}
        self._signals = _SignalIndex(self.n_train_eval)
        self._n_new = 0  # distinct trials recorded by THIS loop
        # eligibility rule for population statistics: the critic's coverage gate and at least half of
        # the scored window (on the common window every admissible trial has all of it)
        self.ledger.min_coverage = float(self.critic.min_coverage)
        self.ledger.min_days = int(max(self.ledger.min_days, math.ceil(0.5 * self.n_train_eval)))
        for prop in self.proposers:                      # tell generators how much history a formula may use
            if hasattr(prop, "set_search_space"):
                prop.set_search_space(max_lookback=self.burn_in)

    def train_signal(self, expr) -> pd.DataFrame:
        """Signal on the scored train rows (the leading ``burn_in`` rows are warm-up)."""
        return get_dsl(self._dsl).evaluate(expr, self.panel_train).iloc[self.burn_in:]

    # ------------------------------------------------------------ one trial --
    def _process(self, expr: str, proposer: str, rnd: int) -> Trial:
        t0 = time.time()
        dsl = get_dsl(self._dsl)
        ef = get_backtest(self._evaluate_factor)
        trial = Trial(expr=str(expr), round=rnd, proposer=proposer)

        def done(stage: str, reason: str, accepted: bool = False) -> Trial:
            trial.stage, trial.reason, trial.accepted = stage, reason, accepted
            trial.elapsed = time.time() - t0
            return trial

        # gates 1-2b: parse, complexity, scale-free, lookback (no data touched)
        verdict, node, canonical, cx = self.critic.check_syntax(expr, dsl=dsl, max_lookback=self.burn_in)
        trial.canonical, trial.complexity = canonical, cx
        if canonical is not None and self.ledger.seen(canonical):
            return done("duplicate", "duplicate of an earlier trial")
        if not verdict.accepted:
            return done(verdict.stage, verdict.reason)

        # train signal: whole train panel as history, scored rows only
        try:
            signal = dsl.evaluate(node, self.panel_train).iloc[self.burn_in:]
        except Exception as e:
            return done("eval_error", f"evaluation failed: {type(e).__name__}: {str(e)[:160]}")

        # same test as an earlier trial?  (features only; no returns consulted yet)
        if self.dedupe_signals:
            fp = self._signals.fingerprint(signal)
            same, mirror = self._signals.match(fp)
            if same is not None:
                trial.same_signal_as = same
                return done("duplicate_signal", f"train signal ranks stocks exactly like trial {same} "
                                                f"({self.ledger.trials[same].canonical}); not a new test")
            trial.mirror_of = mirror
            trial._fingerprint = fp   # transient; registered by _record once the trial has an id

        # train backtest on the common scored window
        try:
            m_train = ef(signal, self.panel_train_eval, **self.bt_kwargs)
        except Exception as e:
            return done("eval_error", f"evaluation failed: {type(e).__name__}: {str(e)[:160]}")
        trial.metrics_train = m_train

        # gates 3-5 on train
        verdict = self.critic.check_train(signal, m_train, self.library)
        trial.max_corr = verdict.max_corr
        if not verdict.accepted:
            return done(verdict.stage, verdict.reason)

        # gate 6: validation (one counted look)
        try:
            hist = self.panel_train if self.warmup else None
            sig_v = _signal_on(canonical, self.panel_valid, hist, dsl)
            m_valid = ef(sig_v, self.panel_valid, **self.bt_kwargs)
        except Exception as e:
            return done("eval_error", f"validation evaluation failed: {type(e).__name__}: {str(e)[:160]}")
        trial.metrics_valid = m_valid
        verdict = self.critic.check_valid(m_valid)
        if not verdict.accepted:
            return done(verdict.stage, verdict.reason)

        trial._signal_train = signal  # transient; consumed by run() when adding to the library
        return done("accepted", verdict.reason, accepted=True)

    def _record(self, trial: Trial) -> None:
        signal = trial.__dict__.pop("_signal_train", None)
        fp = trial.__dict__.pop("_fingerprint", None)
        self.ledger.append(trial)
        if fp is not None:
            self._signals.add(trial.trial_id, fp)
        if not trial.is_duplicate:
            self._n_new += 1
        for store, key in ((self._trial_returns, "ls_returns"), (self._trial_returns_gross, "ls_returns_gross")):
            ls = (trial.metrics_train or {}).get(key)
            if isinstance(ls, pd.Series):
                store[trial.trial_id] = ls
        if trial.accepted:
            self.library.add(trial.canonical or trial.expr, signal, trial.metrics_train, trial.metrics_valid,
                             proposer=trial.proposer, round=trial.round, trial_id=trial.trial_id)
        if self.on_trial is not None:
            self.on_trial(trial)
        if self.verbose:
            log.info("[r%d %s] %s %s | t=%.2f | %s", trial.round, trial.proposer,
                     "ACCEPT" if trial.accepted else "reject", trial.expr[:80],
                     trial.train(self.critic.tstat_key), trial.reason)

    def _history(self) -> list[Trial]:
        """What proposers get: train views (no validation information) unless switched off."""
        if not self.redact_validation:
            return list(self.ledger.trials)
        return [t.train_view() for t in self.ledger.trials]

    # ----------------------------------------------------------------- run --
    def run(self) -> LoopResult:
        t0 = time.time()
        config = {"budget": self.budget, "seed": self.seed, "round_size": self.round_size,
                  "backtest": self.bt_kwargs, "critic": self.critic.config(), "warmup": self.warmup,
                  "proposers": [getattr(p, "name", type(p).__name__) for p in self.proposers],
                  "train_days": int(len(self.panel_train["close"])),
                  "burn_in": self.burn_in, "train_scored_days": self.n_train_eval,
                  "valid_days": int(len(self.panel_valid["close"])),
                  "dedupe_signals": self.dedupe_signals, "redact_validation": self.redact_validation,
                  "eligibility": {"min_coverage": self.ledger.min_coverage, "min_days": self.ledger.min_days}}
        self.ledger.log_event("loop_start", **config)
        rounds, stale, rnd, stopped = [], 0, 0, "budget"
        while self._n_new < self.budget:
            if self.max_rounds is not None and rnd >= self.max_rounds:
                stopped = "max_rounds"
                break
            before = self._n_new
            info = {"round": rnd, "proposed": {}, "accepted": 0}
            remaining_round = min(self.round_size, self.budget - self._n_new)
            n_prop = len(self.proposers)
            for i, prop in enumerate(self.proposers):
                remaining = self.budget - self._n_new
                if remaining <= 0 or remaining_round <= 0:
                    break
                ask = min(remaining, max(1, math.ceil(remaining_round / (n_prop - i))))
                name = getattr(prop, "name", type(prop).__name__)
                try:
                    exprs = list(prop.propose(self._history(), ask) or [])[:ask]
                except Exception as e:  # a broken proposer must not take the loop down
                    self.ledger.log_event("proposer_error", proposer=name, round=rnd,
                                          error=f"{type(e).__name__}: {str(e)[:200]}")
                    exprs = []
                info["proposed"][name] = len(exprs)
                for expr in exprs:
                    if self._n_new >= self.budget:
                        break
                    trial = self._process(expr, name, rnd)
                    self._record(trial)
                    info["accepted"] += int(trial.accepted)
                    if not trial.is_duplicate:
                        remaining_round -= 1
            info["new_trials"] = self._n_new - before
            info["library_size"] = len(self.library)
            rounds.append(info)
            rnd += 1
            stale = stale + 1 if info["new_trials"] == 0 else 0
            if stale >= self.max_stale_rounds:
                stopped = "proposers_exhausted"
                break

        returns = pd.DataFrame(self._trial_returns) if self._trial_returns else pd.DataFrame()
        gross = pd.DataFrame(self._trial_returns_gross) if self._trial_returns_gross else pd.DataFrame()
        pbo = float("nan")
        elig = [t.trial_id for t in self.ledger.eligible_trials()]
        src = gross if gross.shape[1] else returns
        cols = [c for c in elig if c in src.columns]
        if len(cols) >= 2:
            try:
                pbo = float(S.pbo_cscv(src[cols], n_splits=10))
            except Exception:  # pragma: no cover
                pbo = float("nan")
        result = LoopResult(library=self.library, ledger=self.ledger, rounds=rounds, trial_returns_train=returns,
                            trial_returns_train_gross=gross, budget=self.budget, stopped=stopped,
                            elapsed=time.time() - t0, pbo_train=pbo, config=config)
        self.ledger.log_event("loop_end", stopped=stopped, n_trials=self.ledger.n_trials,
                              n_accepted=len(self.library), elapsed=round(result.elapsed, 3),
                              n_eligible=self.ledger.n_eligible, n_signal_duplicates=self.ledger.n_signal_duplicates,
                              pbo_train=None if not math.isfinite(pbo) else pbo)
        return result


# --------------------------------------------------------------------------- #
# final evaluation: the single look at the test set
# --------------------------------------------------------------------------- #
def _series(m: Optional[dict], key: str) -> Optional[np.ndarray]:
    v = (m or {}).get(key)
    if v is None:
        return None
    r = np.asarray(v, dtype=float)
    return r[np.isfinite(r)]


def _ret_stats(m: Optional[dict], n_trials: int, var_sr: float, mean_sr: float, basis: str,
               n_boot: int, seed: int) -> dict:
    """Plain (net) statistics of one backtest plus its deflated Sharpe on ``basis``.

    ``sharpe`` / ``psr`` / ``sharpe_ci95`` describe the NET return series (what
    would have been earned).  ``dsr`` compares the ``basis`` return series
    (gross by default) with the expected best-of-N Sharpe built from the mean
    and variance of trial Sharpes on that SAME basis.
    """
    net = _series(m, "ls_returns")
    if net is None or net.size == 0:
        return {"sharpe": float("nan"), "n_days": 0}
    gross = _series(m, "ls_returns_gross")
    used = basis if (basis == "net" or (gross is not None and gross.size)) else "net"
    r_b = gross if used == "gross" else net
    sr0 = S.expected_max_sharpe(n_trials, var_sr, mean_sr)
    out = {
        "sharpe": S.sharpe(net),
        "sharpe_se": S.sharpe_std_error(net),
        "psr": S.probabilistic_sharpe(net, 0.0),
        "tstat_nw": S.newey_west_tstat(net),
        "n_days": int(net.size),
        "ann_return": float(np.mean(net) * 252),
        "ann_vol": float(np.std(net, ddof=1) * math.sqrt(252)) if net.size > 1 else float("nan"),
        "sharpe_gross": S.sharpe(gross) if gross is not None and gross.size else float("nan"),
        "psr_gross": S.probabilistic_sharpe(gross, 0.0) if gross is not None and gross.size else float("nan"),
        "dsr_basis": used,
        "expected_max_sharpe_null": sr0,
        "dsr": S.probabilistic_sharpe(r_b, sr0),
    }
    if n_boot and net.size >= 20:
        ci = S.stationary_block_bootstrap_ci(net, S.sharpe, n_boot=n_boot, seed=seed)
        out["sharpe_ci95"] = [ci.lo, ci.hi]
        out["boot_p_sharpe_le_0"] = ci.p_le_zero
    return out


def _loop_config(ledger: TrialLedger) -> dict:
    for e in reversed(ledger.events):
        if e.get("event") == "loop_start":
            return e
    return {}


def final_evaluation(library: FactorLibrary, panel_test, ledger: TrialLedger, *,
                     panel_history=None, panel_train=None, panel_valid=None, loop_result: Optional[LoopResult] = None,
                     method: str = "equal", horizon: int = 1, n_quantiles: int = 5, cost_bps: float = 5.0,
                     delay: int = 1, n_boot: int = 1000, seed: int = 0, alpha: float = 0.05,
                     basis: str = "gross", burn_in: Optional[int] = None, force: bool = False,
                     evaluate_factor: Optional[Callable] = None, dsl=None) -> dict:
    """Touch the TEST panel exactly once and report raw vs deflated performance.

    Parameters
    ----------
    library, ledger : outputs of the research loop.  The ledger supplies
        N = ``ledger.n_trials`` and the mean / variance of trial (train) Sharpes
        over its ELIGIBLE trials.
    panel_test : held-out panel.  A second call on the same ledger raises
        ``RuntimeError`` unless ``force=True`` (logged in the ledger).
    panel_history : optional panel that ends right before the test period
        (train+valid); used ONLY as causal warm-up for rolling windows.
        If omitted but ``panel_train``/``panel_valid`` are given they are used.
    panel_train, panel_valid : optional; enable the in-sample columns of the
        report (combined-library Sharpe in-sample, its DSR, and the haircut).
    loop_result : optional; supplies trial return series (PBO, exact DSR of the
        best in-sample trial).
    basis : ``"gross"`` (default) or ``"net"`` - the ONE basis on which the best
        in-sample trial is chosen, its PSR / DSR are computed, and the trial
        Sharpe variance is measured.
    burn_in : train rows used as warm-up only (default: what the loop recorded
        in the ledger, else 0); the in-sample "train" numbers use the same
        scored window as the search did.

    What "deflated" means here
    --------------------------
    * In-sample numbers (train) ARE selected.  The best in-sample trial is the
      ELIGIBLE trial with the largest train Sharpe on ``basis``; its return
      series on that basis is compared with the best-of-N Sharpe that luck
      alone predicts, E[max] = mean + sqrt(V) * z(N), with V (and, for the net
      basis, the mean) taken over the eligible trials' Sharpes on the same
      basis.  Gross is the default because gross Sharpes of skill-less
      formulas are centred on zero, which is what the Bailey-Lopez de Prado
      formula assumes; net Sharpes are dragged down and spread out by
      turnover, which is cost, not luck.  Mixing bases (a net return series
      against a gross-variance benchmark) gives a number that is close to zero
      for noise and for real signal alike.
    * The expected-maximum formula assumes N independent, non-adaptive trials.
      An evolutionary or LLM-driven search beats it under the null, so treat
      the DSR of an adaptive search as an upper bound on confidence and
      calibrate against null runs of the same search when it matters
      (``experiments/run_experiment.py`` does).
    * The test set was not used for selection, so the test PSR (P[SR>0], on
      net returns) is an honest single-trial statistic.  ``dsr`` on test is a
      conservative extra: as if all N trials had been searched on the test
      window (V rescaled to its length).
    * Per-factor test significance is corrected across library members with
      Benjamini-Hochberg and Bonferroni; the in-sample t-stats of ALL trials
      are corrected the same way to show how many "discoveries" survive.
    """
    if basis not in ("gross", "net"):
        raise ValueError("basis must be 'gross' or 'net'")
    if ledger.test_touched and not force:
        raise RuntimeError("the test set has already been evaluated against this ledger; "
                           "a second look would turn test into validation. Pass force=True to override "
                           "(the override is logged).")
    d = get_dsl(dsl)
    ef = get_backtest(evaluate_factor)
    bt = dict(horizon=horizon, n_quantiles=n_quantiles, cost_bps=cost_bps, delay=delay)
    ledger.mark_test_touched(forced=bool(force and ledger.test_touched), n_factors=len(library),
                             n_trials=ledger.n_trials, test_days=int(len(panel_test["close"])))

    if panel_history is None and (panel_train is not None or panel_valid is not None):
        panel_history = concat_panels(*[p for p in (panel_train, panel_valid) if p is not None])
    if burn_in is None:
        cfg = (loop_result.config if loop_result is not None else None) or _loop_config(ledger)
        burn_in = int(cfg.get("burn_in", 0) or 0)
    if panel_train is not None and not 0 <= burn_in < len(panel_train["close"]):
        burn_in = 0

    n_trials = max(int(ledger.n_trials), 1)
    pop = {b: {"var": ledger.sharpe_variance("train", k), "mean": ledger.sharpe_mean("train", k)}
           for b, k in (("gross", "ls_sharpe_gross"), ("net", "ls_sharpe"))}
    if basis == "gross" and not math.isfinite(pop["gross"]["var"]):
        basis = "net"                                  # an injected backtest without gross numbers
    key = "ls_sharpe_gross" if basis == "gross" else "ls_sharpe"
    var_train = pop[basis]["var"]
    mean_train = 0.0 if basis == "gross" or not math.isfinite(pop["net"]["mean"]) else pop["net"]["mean"]
    n_test = int(len(panel_test["close"]))
    n_train = int(len(panel_train["close"])) - burn_in if panel_train is not None else None
    if n_train is None:
        nd = [metric(t.metrics_train, "n_days") for t in ledger.eligible_trials()]
        nd = [x for x in nd if math.isfinite(x) and x > 0]
        n_train = int(np.median(nd)) if nd else None
    # sampling variance of a Sharpe estimate scales ~ 1/T: rescale V to the test length
    scale = (n_train / n_test) if (n_train and n_test) else 1.0
    var_test = var_train * scale if math.isfinite(var_train) else float("nan")
    sr0_train = S.expected_max_sharpe(n_trials, var_train, mean_train)

    report: dict = {
        "n_trials": n_trials,
        "n_records": ledger.n_records,
        "n_evaluated": ledger.n_evaluated,
        "n_eligible": ledger.n_eligible,
        "n_signal_duplicates": ledger.n_signal_duplicates,
        "n_mirrored_trials": ledger.n_mirrors,
        "n_distinct_signals_up_to_sign": ledger.n_distinct_signals,
        "n_valid_looks": ledger.n_valid_looks,
        "n_accepted": len(library),
        "var_trial_sharpes_train": var_train,
        "var_trial_sharpes_test_scaled": var_test,
        "expected_max_sharpe_null_train": sr0_train,
        "expected_max_sharpe_null_test": S.expected_max_sharpe(n_trials, var_test, mean_train),
        "deflation": {
            "basis": basis,
            "sharpe_key": key,
            "pool": "eligible trials (coverage and minimum-days gate)",
            "eligibility": {"min_coverage": ledger.min_coverage, "min_days": ledger.min_days},
            "mean_trial_sharpes_used": mean_train,
            "var_trial_sharpes_net": pop["net"]["var"],
            "mean_trial_sharpes_net": pop["net"]["mean"],
            "var_trial_sharpes_gross": pop["gross"]["var"],
            "mean_trial_sharpes_gross": pop["gross"]["mean"],
            # sampling variance of an annualized Sharpe estimate with zero true Sharpe
            "var_null_theory_train": (252.0 / n_train) if n_train else float("nan"),
            "train_scored_days": n_train,
            "burn_in": burn_in,
            "test_var_scale": scale,
        },
        "combination_method": method,
        "backtest": bt,
        "alpha": alpha,
    }

    # ---- what a naive agent would report: the best in-sample trial ----------
    best = ledger.best_trial(key, "train")
    if best is not None:
        sr_best = best.train(key)
        nd = best.train("n_days")
        ls_best = None
        src = None if loop_result is None else (loop_result.trial_returns_train_gross if basis == "gross"
                                                else loop_result.trial_returns_train)
        if src is not None and best.trial_id in src.columns:
            ls_best = src[best.trial_id].dropna()
        if ls_best is not None and len(ls_best) > 2:
            psr0 = S.probabilistic_sharpe(ls_best, 0.0)
            dsr = S.probabilistic_sharpe(ls_best, sr0_train)
        elif math.isfinite(nd) and nd > 2:  # normal-returns approximation from (SR, n)
            sr_d = sr_best / math.sqrt(252)
            den = math.sqrt(1.0 + 0.5 * sr_d * sr_d)
            psr0 = S.norm_cdf(sr_d * math.sqrt(nd - 1) / den)
            dsr = S.norm_cdf((sr_d - sr0_train / math.sqrt(252)) * math.sqrt(nd - 1) / den)
        else:
            psr0 = dsr = float("nan")
        report["best_in_sample_trial"] = {
            "expr": best.canonical or best.expr, "trial_id": best.trial_id, "accepted": best.accepted,
            "basis": basis, "train_sharpe": sr_best, "train_sharpe_net": best.train("ls_sharpe"),
            "train_sharpe_gross": best.train("ls_sharpe_gross"), "train_n_days": nd,
            "train_psr": psr0, "train_dsr": dsr, "valid_sharpe": best.valid("ls_sharpe"),
        }

    # ---- multiple testing over ALL trials (train rank-IC t-stats) -----------
    # every non-duplicate trial is a test; trials without a t-stat get p = 1
    tstats = np.array([metric(t.metrics_train, "ic_tstat_nw") for t in ledger.trials if not t.is_duplicate])
    pvals = S.tstat_to_pvalue(tstats, two_sided=False) if tstats.size else np.array([])
    report["multiple_testing_train"] = {
        "n_tests": int(tstats.size),
        "n_significant_raw": int(np.sum(pvals <= alpha)) if tstats.size else 0,
        "n_significant_bh": int(S.benjamini_hochberg(pvals, alpha).sum()) if tstats.size else 0,
        "n_significant_bonferroni": int(S.bonferroni(pvals, alpha).sum()) if tstats.size else 0,
        "expected_false_positives_raw": float(alpha * tstats.size),
    }
    if loop_result is not None:
        report["pbo_train"] = loop_result.pbo_train
        src = loop_result.trial_returns_train_gross
        if src is None or src.shape[1] < 2:
            src = loop_result.trial_returns_train
        cols = [t.trial_id for t in ledger.eligible_trials() if src is not None and t.trial_id in src.columns]
        if len(cols) >= 2:
            report["effective_n_trials"] = S.effective_n_trials(src[cols], method="eigen")
            report["effective_n_trials_note"] = ("participation ratio of the correlation matrix of the eligible "
                                                 f"trials' train returns ({len(cols)} series); mirrored copies "
                                                 "count once")

    if len(library) == 0:
        report["factors"] = []
        report["combined"] = None
        report["verdict"] = (f"No factor survived the critic in {n_trials} trials; nothing to evaluate on test. "
                             f"(The best in-sample trial would have shown a {basis} Sharpe of "
                             f"{report.get('best_in_sample_trial', {}).get('train_sharpe', float('nan')):.2f}; "
                             f"luck alone predicts {sr0_train:.2f}.)")
        ledger.log_event("final_evaluation", n_accepted=0, verdict=report["verdict"])
        return report

    # ---- per-factor test evaluation -----------------------------------------
    test_signals: dict[str, pd.DataFrame] = {}
    factors = []
    for f in library:
        sig = _signal_on(f.expr, panel_test, panel_history, d)
        test_signals[f.expr] = sig
        m = ef(sig, panel_test, **bt)
        t_test = metric(m, "ic_tstat_nw")
        factors.append({
            "expr": f.expr, "proposer": f.proposer, "round": f.round, "trial_id": f.trial_id,
            "train": {k: metric(f.metrics_train, k) for k in ("rank_ic_mean", "ic_tstat_nw", "ls_sharpe",
                                                              "ls_sharpe_gross", "turnover")},
            "valid": {k: metric(f.metrics_valid, k) for k in ("rank_ic_mean", "ic_tstat_nw", "ls_sharpe",
                                                              "ls_sharpe_gross")},
            "test": {**(scalar_metrics(m) or {}),
                     **{"psr": S.probabilistic_sharpe(m.get("ls_returns"), 0.0)
                        if isinstance(m.get("ls_returns"), pd.Series) and len(m["ls_returns"]) > 2 else float("nan")}},
            "test_pvalue": float(S.tstat_to_pvalue(t_test, two_sided=False)),
        })
    p_test = np.array([f["test_pvalue"] for f in factors])
    bh, bonf = S.benjamini_hochberg(p_test, alpha), S.bonferroni(p_test, alpha)
    for f, a, b in zip(factors, bh, bonf):
        f["test_significant_raw"] = bool(f["test_pvalue"] <= alpha)
        f["test_significant_bh"] = bool(a)
        f["test_significant_bonferroni"] = bool(b)
    report["factors"] = factors
    report["n_factors_test_significant"] = {"raw": int(np.sum(p_test <= alpha)), "bh": int(bh.sum()),
                                            "bonferroni": int(bonf.sum())}

    # ---- combined library ----------------------------------------------------
    weights = library.weights(method)
    comb_test = library.combine_signals(test_signals, weights)
    m_test = ef(comb_test, panel_test, **bt)
    combined: dict = {"weights": weights,
                      "test": {**(scalar_metrics(m_test) or {}),
                               **_ret_stats(m_test, n_trials, var_test, mean_train, basis, n_boot, seed)}}
    for name, panel, hist in (("train", panel_train, None), ("valid", panel_valid, panel_train)):
        if panel is None:
            continue
        if name == "train":      # same convention as the search: whole train panel as history, scored after burn-in
            sigs = {f.expr: d.evaluate(f.expr, panel).iloc[burn_in:] for f in library}
            panel = tail_panel(panel, burn_in) if burn_in else panel
        else:
            sigs = {f.expr: _signal_on(f.expr, panel, hist, d) for f in library}
        m = ef(library.combine_signals(sigs, weights), panel, **bt)
        v = var_train * (n_train / len(panel["close"])) if (n_train and math.isfinite(var_train)) else var_train
        combined[name] = {**(scalar_metrics(m) or {}), **_ret_stats(m, n_trials, v, mean_train, basis, 0, seed)}
    sr_test = combined["test"].get("sharpe", float("nan"))
    if "train" in combined:
        sr_tr = combined["train"].get("sharpe", float("nan"))
        combined["sharpe_haircut_train_to_test"] = (
            1.0 - sr_test / sr_tr if math.isfinite(sr_tr) and sr_tr > 0 and math.isfinite(sr_test) else float("nan"))
    report["combined"] = combined

    ct = combined["test"]
    ci = ct.get("sharpe_ci95", [float("nan"), float("nan")])
    b = report.get("best_in_sample_trial")
    report["verdict"] = (
        f"{n_trials} trials -> {len(library)} accepted. Combined ({method}-weight) TEST net Sharpe "
        f"{sr_test:.2f} (95% CI {ci[0]:.2f}..{ci[1]:.2f}), PSR[SR>0]={ct.get('psr', float('nan')):.3f} "
        f"(honest: test was not searched); {ct.get('dsr_basis', basis)} DSR as if test had been searched over "
        f"{n_trials} trials = {ct.get('dsr', float('nan')):.3f}. "
        f"In-sample ({basis} Sharpes of the {ledger.n_eligible} eligible trials), luck alone predicts a "
        f"best-of-{n_trials} Sharpe of {sr0_train:.2f}"
        + (f"; the best trial showed {b['train_sharpe']:.2f} (naive PSR {b['train_psr']:.3f}, "
           f"DSR {b['train_dsr']:.3f}). " if b else ". ") +
        f"Factors significant on test: {report['n_factors_test_significant']['raw']} raw, "
        f"{report['n_factors_test_significant']['bh']} after BH, "
        f"{report['n_factors_test_significant']['bonferroni']} after Bonferroni."
    )
    ledger.log_event("final_evaluation", n_accepted=len(library), test_sharpe=_num(sr_test),
                     test_psr=_num(ct.get("psr")), test_dsr=_num(ct.get("dsr")), verdict=report["verdict"])
    return report


def _num(x):
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def format_report(report: dict) -> str:
    """Human-readable 'raw vs deflated' table from :func:`final_evaluation`."""
    L = []
    L.append("=== Final evaluation: raw vs deflated ===")
    L.append(f"trials: {report['n_trials']} distinct ({report['n_records']} ledger rows), "
             f"backtested: {report['n_evaluated']}, validation looks: {report['n_valid_looks']}, "
             f"accepted: {report['n_accepted']}")
    dfl = report.get("deflation", {})
    L.append(f"eligible trials: {report.get('n_eligible', '?')}; signal duplicates (free): "
             f"{report.get('n_signal_duplicates', 0)}; distinct signals up to sign: "
             f"{report.get('n_distinct_signals_up_to_sign', '?')}")
    L.append(f"variance of eligible trial Sharpes (train, {dfl.get('basis', '?')} basis): "
             f"{report['var_trial_sharpes_train']:.3f}  ->  "
             f"expected best-of-N Sharpe from luck alone: {report['expected_max_sharpe_null_train']:.2f}")
    b = report.get("best_in_sample_trial")
    if b:
        L.append(f"best in-sample trial ({b.get('basis', '?')} Sharpe, eligible trials only): {b['expr']}")
        L.append(f"   train Sharpe {b['train_sharpe']:.2f} | naive PSR {b['train_psr']:.3f} | "
                 f"deflated (DSR, same basis) {b['train_dsr']:.3f}")
    mt = report.get("multiple_testing_train", {})
    if mt:
        L.append(f"train IC t-stats significant at {report['alpha']:.0%}: raw {mt['n_significant_raw']} "
                 f"(expected by chance {mt['expected_false_positives_raw']:.1f}) | BH {mt['n_significant_bh']} | "
                 f"Bonferroni {mt['n_significant_bonferroni']}  (of {mt['n_tests']} tests)")
    if "pbo_train" in report and report["pbo_train"] == report["pbo_train"]:
        L.append(f"PBO (CSCV on gross train returns of eligible trials; biased low for adaptive search): "
                 f"{report['pbo_train']:.2f}")
    if "effective_n_trials" in report:
        L.append(f"effective independent trials (eigenvalue participation ratio): {report['effective_n_trials']:.1f}")
    for f in report.get("factors", []):
        L.append(f" - {f['expr']}")
        L.append(f"     rank-IC t: train {f['train']['ic_tstat_nw']:+.2f} | valid {f['valid']['ic_tstat_nw']:+.2f} | "
                 f"test {metric(f['test'], 'ic_tstat_nw'):+.2f}   net Sharpe: train {f['train']['ls_sharpe']:+.2f} | "
                 f"test {metric(f['test'], 'ls_sharpe'):+.2f}   test sig: raw={f['test_significant_raw']} "
                 f"BH={f['test_significant_bh']} Bonf={f['test_significant_bonferroni']}")
    c = report.get("combined")
    if c:
        for split in ("train", "valid", "test"):
            if split in c:
                s = c[split]
                ci = s.get("sharpe_ci95")
                L.append(f"combined {split:5s}: net Sharpe {s.get('sharpe', float('nan')):+.2f} | "
                         f"PSR {s.get('psr', float('nan')):.3f} | gross Sharpe {s.get('sharpe_gross', float('nan')):+.2f} | "
                         f"DSR ({s.get('dsr_basis', '?')}) {s.get('dsr', float('nan')):.3f}"
                         + (f" | 95% CI [{ci[0]:+.2f}, {ci[1]:+.2f}]" if ci else ""))
        if "sharpe_haircut_train_to_test" in c and c["sharpe_haircut_train_to_test"] == c["sharpe_haircut_train_to_test"]:
            L.append(f"Sharpe haircut train -> test: {c['sharpe_haircut_train_to_test']:.0%}")
    L.append(report.get("verdict", ""))
    return "\n".join(L)
