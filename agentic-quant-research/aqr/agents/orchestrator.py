"""The research loop and the one-shot final evaluation.

Data discipline
---------------
* ``ResearchLoop`` receives the TRAIN and VALIDATION panels only.  There is no
  parameter through which a test panel could reach it.
* Proposers search against TRAIN metrics.  VALIDATION is consulted only for
  trials that already passed every train gate (each look is counted).
* ``final_evaluation`` is the only function that takes the TEST panel.  It
  writes a ``test_touched`` event to the ledger and refuses to run a second
  time on the same ledger (unless ``force=True``, which is also logged).

Signals for validation / test dates are computed with *warm-up history*
(train rows are prepended before evaluating the DSL, then the signal is cut
back to the evaluation dates).  All DSL ops are causal, so this leaks nothing;
it only avoids throwing away the first ~252 days of every evaluation window.
Returns/labels never cross a split boundary: the backtest of a split only
sees that split's prices.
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

__all__ = ["ResearchLoop", "LoopResult", "final_evaluation", "concat_panels", "format_report"]

log = logging.getLogger("aqr.agents")

_PRICE_KEYS = ("open", "high", "low", "close", "volume")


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


def _signal_on(expr: str, panel, history_panel, dsl) -> pd.DataFrame:
    """Signal on ``panel`` dates, using ``history_panel`` rows as warm-up."""
    if history_panel is None:
        return dsl.evaluate(expr, panel)
    full = dsl.evaluate(expr, concat_panels(history_panel, panel))
    return full.reindex(panel["close"].index)


@dataclass
class LoopResult:
    library: FactorLibrary
    ledger: TrialLedger
    rounds: list = field(default_factory=list)
    trial_returns_train: Optional[pd.DataFrame] = None   # columns = trial_id, every evaluated trial
    budget: int = 0
    stopped: str = ""
    elapsed: float = 0.0
    pbo_train: float = float("nan")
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
    warmup : compute validation signals with train history as warm-up (causal).
    evaluate_factor / dsl : dependency injection (defaults: aqr.backtest / aqr.dsl).
    """

    def __init__(self, panel_train, panel_valid, proposers: Sequence, critic: Optional[Critic] = None,
                 budget: int = 200, seed: int = 0, *, ledger: Optional[TrialLedger] = None,
                 library: Optional[FactorLibrary] = None, round_size: int = 20, horizon: int = 1,
                 n_quantiles: int = 5, cost_bps: float = 5.0, delay: int = 1, warmup: bool = True,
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
        self.max_stale_rounds = int(max_stale_rounds)
        self.max_rounds = max_rounds
        self.verbose = verbose
        self._evaluate_factor = evaluate_factor
        self._dsl = dsl
        self.on_trial = on_trial
        self._trial_returns: dict[int, pd.Series] = {}
        self._n_new = 0  # distinct trials recorded by THIS loop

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

        # gates 1-2: parse + complexity (no data touched)
        verdict, node, canonical, cx = self.critic.check_syntax(expr, dsl=dsl)
        trial.canonical, trial.complexity = canonical, cx
        if canonical is not None and self.ledger.seen(canonical):
            return done("duplicate", "duplicate of an earlier trial")
        if not verdict.accepted:
            return done(verdict.stage, verdict.reason)

        # train backtest
        try:
            signal = dsl.evaluate(node, self.panel_train)
            m_train = ef(signal, self.panel_train, **self.bt_kwargs)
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
        self.ledger.append(trial)
        if not trial.is_duplicate:
            self._n_new += 1
        ls = (trial.metrics_train or {}).get("ls_returns")
        if isinstance(ls, pd.Series):
            self._trial_returns[trial.trial_id] = ls
        if trial.accepted:
            self.library.add(trial.canonical or trial.expr, signal, trial.metrics_train, trial.metrics_valid,
                             proposer=trial.proposer, round=trial.round, trial_id=trial.trial_id)
        if self.on_trial is not None:
            self.on_trial(trial)
        if self.verbose:
            log.info("[r%d %s] %s %s | t=%.2f | %s", trial.round, trial.proposer,
                     "ACCEPT" if trial.accepted else "reject", trial.expr[:80],
                     trial.train(self.critic.tstat_key), trial.reason)

    # ----------------------------------------------------------------- run --
    def run(self) -> LoopResult:
        t0 = time.time()
        config = {"budget": self.budget, "seed": self.seed, "round_size": self.round_size,
                  "backtest": self.bt_kwargs, "critic": self.critic.config(), "warmup": self.warmup,
                  "proposers": [getattr(p, "name", type(p).__name__) for p in self.proposers],
                  "train_days": int(len(self.panel_train["close"])),
                  "valid_days": int(len(self.panel_valid["close"]))}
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
                    exprs = list(prop.propose(list(self.ledger.trials), ask) or [])[:ask]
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
        pbo = float("nan")
        if returns.shape[1] >= 2:
            try:
                pbo = float(S.pbo_cscv(returns, n_splits=10))
            except Exception:  # pragma: no cover
                pbo = float("nan")
        result = LoopResult(library=self.library, ledger=self.ledger, rounds=rounds, trial_returns_train=returns,
                            budget=self.budget, stopped=stopped, elapsed=time.time() - t0, pbo_train=pbo,
                            config=config)
        self.ledger.log_event("loop_end", stopped=stopped, n_trials=self.ledger.n_trials,
                              n_accepted=len(self.library), elapsed=round(result.elapsed, 3),
                              pbo_train=None if not math.isfinite(pbo) else pbo)
        return result


# --------------------------------------------------------------------------- #
# final evaluation: the single look at the test set
# --------------------------------------------------------------------------- #
def _ret_stats(ls: Optional[pd.Series], n_trials: int, var_sr: float, n_boot: int, seed: int) -> dict:
    """Raw + deflated statistics of one return series."""
    if ls is None or len(ls) == 0:
        return {"sharpe": float("nan"), "n_days": 0}
    r = np.asarray(ls, dtype=float)
    r = r[np.isfinite(r)]
    out = {
        "sharpe": S.sharpe(r),
        "sharpe_se": S.sharpe_std_error(r),
        "psr": S.probabilistic_sharpe(r, 0.0),
        "tstat_nw": S.newey_west_tstat(r),
        "n_days": int(r.size),
        "ann_return": float(np.mean(r) * 252) if r.size else float("nan"),
        "ann_vol": float(np.std(r, ddof=1) * math.sqrt(252)) if r.size > 1 else float("nan"),
        "expected_max_sharpe_null": S.expected_max_sharpe(n_trials, var_sr),
        "dsr": S.deflated_sharpe(r, n_trials, var_sr),
    }
    if n_boot and r.size >= 20:
        ci = S.stationary_block_bootstrap_ci(r, S.sharpe, n_boot=n_boot, seed=seed)
        out["sharpe_ci95"] = [ci.lo, ci.hi]
        out["boot_p_sharpe_le_0"] = ci.p_le_zero
    return out


def final_evaluation(library: FactorLibrary, panel_test, ledger: TrialLedger, *,
                     panel_history=None, panel_train=None, panel_valid=None, loop_result: Optional[LoopResult] = None,
                     method: str = "equal", horizon: int = 1, n_quantiles: int = 5, cost_bps: float = 5.0,
                     delay: int = 1, n_boot: int = 1000, seed: int = 0, alpha: float = 0.05,
                     sharpe_key: str = "ls_sharpe_gross", force: bool = False,
                     evaluate_factor: Optional[Callable] = None, dsl=None) -> dict:
    """Touch the TEST panel exactly once and report raw vs deflated performance.

    Parameters
    ----------
    library, ledger : outputs of the research loop.  The ledger supplies
        N = ``ledger.n_trials`` and V = variance of trial (train) Sharpes.
    panel_test : held-out panel.  A second call on the same ledger raises
        ``RuntimeError`` unless ``force=True`` (logged in the ledger).
    panel_history : optional panel that ends right before the test period
        (train+valid); used ONLY as causal warm-up for rolling windows.
        If omitted but ``panel_train``/``panel_valid`` are given they are used.
    panel_train, panel_valid : optional; enable the in-sample columns of the
        report (combined-library Sharpe in-sample, its DSR, and the haircut).
    loop_result : optional; supplies trial return series (PBO, exact DSR of the
        best in-sample trial).

    What "deflated" means here
    --------------------------
    * In-sample numbers (train) ARE selected: the best trial's train Sharpe is
      deflated with DSR(N, V_train).  That is the headline correction.
    * The test set was not used for selection, so its PSR (P[SR>0]) is an
      honest single-trial statistic.  ``dsr`` on test is additionally reported
      as a conservative bound (as if test had been searched over N trials,
      with V rescaled to the test sample length).
    * V (``sharpe_key``): by default the cross-trial variance of GROSS train
      Sharpes.  Net Sharpes of random formulas are dragged far below zero by
      turnover costs, which inflates their variance with something that is not
      luck; gross Sharpes are centred near zero under the no-skill null, which
      is what the DSR formula assumes.  The DSR itself is always computed on
      NET returns.  Net / gross / theoretical-null variances are all reported
      under ``report["deflation"]``.
    * Per-factor test significance is corrected across library members with
      Benjamini-Hochberg and Bonferroni; the in-sample t-stats of ALL trials
      are corrected the same way to show how many "discoveries" survive.
    """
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

    n_trials = max(int(ledger.n_trials), 1)
    var_net = ledger.sharpe_variance("train", "ls_sharpe")
    var_gross = ledger.sharpe_variance("train", "ls_sharpe_gross")
    var_train = ledger.sharpe_variance("train", sharpe_key)
    used_key = sharpe_key
    if not math.isfinite(var_train):
        var_train, used_key = var_net, "ls_sharpe"
    n_test = int(len(panel_test["close"]))
    n_train = int(len(panel_train["close"])) if panel_train is not None else None
    if n_train is None:
        nd = [metric(t.metrics_train, "n_days") for t in ledger.trials if t.evaluated]
        nd = [x for x in nd if math.isfinite(x) and x > 0]
        n_train = int(np.median(nd)) if nd else None
    # sampling variance of a Sharpe estimate scales ~ 1/T: rescale V to the test length
    scale = (n_train / n_test) if (n_train and n_test) else 1.0
    var_test = var_train * scale if math.isfinite(var_train) else float("nan")

    report: dict = {
        "n_trials": n_trials,
        "n_records": ledger.n_records,
        "n_evaluated": ledger.n_evaluated,
        "n_valid_looks": ledger.n_valid_looks,
        "n_accepted": len(library),
        "var_trial_sharpes_train": var_train,
        "var_trial_sharpes_test_scaled": var_test,
        "expected_max_sharpe_null_train": S.expected_max_sharpe(n_trials, var_train),
        "expected_max_sharpe_null_test": S.expected_max_sharpe(n_trials, var_test),
        "deflation": {
            "sharpe_key": used_key,
            "var_trial_sharpes_net": var_net,
            "var_trial_sharpes_gross": var_gross,
            # sampling variance of an annualized Sharpe estimate with zero true Sharpe
            "var_null_theory_train": (252.0 / n_train) if n_train else float("nan"),
            "test_var_scale": scale,
        },
        "combination_method": method,
        "backtest": bt,
        "alpha": alpha,
    }

    # ---- what a naive agent would report: the best in-sample trial ----------
    best = ledger.best_trial("ls_sharpe", "train")
    if best is not None:
        sr_best = best.train("ls_sharpe")
        nd = best.train("n_days")
        ls_best = None
        if loop_result is not None and loop_result.trial_returns_train is not None \
                and best.trial_id in loop_result.trial_returns_train.columns:
            ls_best = loop_result.trial_returns_train[best.trial_id].dropna()
        if ls_best is not None and len(ls_best) > 2:
            psr0 = S.probabilistic_sharpe(ls_best, 0.0)
            dsr = S.deflated_sharpe(ls_best, n_trials, var_train)
        elif math.isfinite(nd) and nd > 2:  # normal-returns approximation from (SR, n)
            sr_d = sr_best / math.sqrt(252)
            den = math.sqrt(1.0 + 0.5 * sr_d * sr_d)
            psr0 = S.norm_cdf(sr_d * math.sqrt(nd - 1) / den)
            sr0 = S.expected_max_sharpe(n_trials, var_train) / math.sqrt(252)
            dsr = S.norm_cdf((sr_d - sr0) * math.sqrt(nd - 1) / den)
        else:
            psr0 = dsr = float("nan")
        report["best_in_sample_trial"] = {
            "expr": best.canonical or best.expr, "trial_id": best.trial_id, "accepted": best.accepted,
            "train_sharpe": sr_best, "train_psr": psr0, "train_dsr": dsr,
            "valid_sharpe": best.valid("ls_sharpe"),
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
        if loop_result.trial_returns_train is not None and loop_result.trial_returns_train.shape[1] >= 2:
            report["effective_n_trials"] = S.effective_n_trials(loop_result.trial_returns_train, n_trials)

    if len(library) == 0:
        report["factors"] = []
        report["combined"] = None
        report["verdict"] = (f"No factor survived the critic in {n_trials} trials; nothing to evaluate on test. "
                             f"(Best in-sample trial Sharpe would have looked like "
                             f"{report.get('best_in_sample_trial', {}).get('train_sharpe', float('nan')):.2f}; "
                             f"luck alone predicts {report['expected_max_sharpe_null_train']:.2f}.)")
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
            "train": {k: metric(f.metrics_train, k) for k in ("rank_ic_mean", "ic_tstat_nw", "ls_sharpe", "turnover")},
            "valid": {k: metric(f.metrics_valid, k) for k in ("rank_ic_mean", "ic_tstat_nw", "ls_sharpe")},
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
                               **_ret_stats(m_test.get("ls_returns"), n_trials, var_test, n_boot, seed)}}
    for name, panel, hist in (("train", panel_train, None), ("valid", panel_valid, panel_train)):
        if panel is None:
            continue
        sigs = {f.expr: _signal_on(f.expr, panel, hist, d) for f in library}
        m = ef(library.combine_signals(sigs, weights), panel, **bt)
        v = var_train * (n_train / len(panel["close"])) if (n_train and math.isfinite(var_train)) else var_train
        combined[name] = {**(scalar_metrics(m) or {}), **_ret_stats(m.get("ls_returns"), n_trials, v, 0, seed)}
    sr_test = combined["test"].get("sharpe", float("nan"))
    if "train" in combined:
        sr_tr = combined["train"].get("sharpe", float("nan"))
        combined["sharpe_haircut_train_to_test"] = (
            1.0 - sr_test / sr_tr if math.isfinite(sr_tr) and sr_tr > 0 and math.isfinite(sr_test) else float("nan"))
    report["combined"] = combined

    ct = combined["test"]
    ci = ct.get("sharpe_ci95", [float("nan"), float("nan")])
    report["verdict"] = (
        f"{n_trials} trials -> {len(library)} accepted. Combined ({method}-weight) TEST net Sharpe "
        f"{sr_test:.2f} (95% CI {ci[0]:.2f}..{ci[1]:.2f}), PSR[SR>0]={ct.get('psr', float('nan')):.3f} "
        f"(honest: test was not searched); conservative DSR as if test had been searched over "
        f"{n_trials} trials = {ct.get('dsr', float('nan')):.3f}. "
        f"In-sample, luck alone predicts a best-of-{n_trials} Sharpe of "
        f"{report['expected_max_sharpe_null_train']:.2f}"
        + (f"; the best trial showed {report['best_in_sample_trial']['train_sharpe']:.2f} "
           f"(naive PSR {report['best_in_sample_trial']['train_psr']:.3f}, "
           f"DSR {report['best_in_sample_trial']['train_dsr']:.3f}). "
           if "best_in_sample_trial" in report else ". ") +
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
    L.append(f"variance of trial Sharpes (train, {report.get('deflation', {}).get('sharpe_key', 'ls_sharpe')}): "
             f"{report['var_trial_sharpes_train']:.3f}  ->  "
             f"expected best-of-N Sharpe from luck alone: {report['expected_max_sharpe_null_train']:.2f}")
    b = report.get("best_in_sample_trial")
    if b:
        L.append(f"best in-sample trial: {b['expr']}")
        L.append(f"   train Sharpe {b['train_sharpe']:.2f} | naive PSR {b['train_psr']:.3f} | "
                 f"deflated (DSR) {b['train_dsr']:.3f}")
    mt = report.get("multiple_testing_train", {})
    if mt:
        L.append(f"train IC t-stats significant at {report['alpha']:.0%}: raw {mt['n_significant_raw']} "
                 f"(expected by chance {mt['expected_false_positives_raw']:.1f}) | BH {mt['n_significant_bh']} | "
                 f"Bonferroni {mt['n_significant_bonferroni']}  (of {mt['n_tests']} tests)")
    if "pbo_train" in report and report["pbo_train"] == report["pbo_train"]:
        L.append(f"PBO (CSCV on train returns of all trials): {report['pbo_train']:.2f}")
    if "effective_n_trials" in report:
        L.append(f"effective independent trials (avg-correlation adj.): {report['effective_n_trials']:.1f}")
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
                L.append(f"combined {split:5s}: Sharpe {s.get('sharpe', float('nan')):+.2f} | "
                         f"PSR {s.get('psr', float('nan')):.3f} | DSR {s.get('dsr', float('nan')):.3f}"
                         + (f" | 95% CI [{ci[0]:+.2f}, {ci[1]:+.2f}]" if ci else ""))
        if "sharpe_haircut_train_to_test" in c and c["sharpe_haircut_train_to_test"] == c["sharpe_haircut_train_to_test"]:
            L.append(f"Sharpe haircut train -> test: {c['sharpe_haircut_train_to_test']:.0%}")
    L.append(report.get("verdict", ""))
    return "\n".join(L)
