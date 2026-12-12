#!/usr/bin/env python3
"""How much "alpha" from automated factor search survives an honest test?

    python experiments/run_experiment.py --source auto --budget 300 --seed 0 --out results

Design (one run = one panel, two "worlds", three arms, K extra null draws)
--------------------------------------------------------------------------
Panel     real S&P 500 daily OHLCV, or a synthetic panel with ONE planted signal.
Split     chronological train / valid / test (default 50 / 25 / 25 %).  The first
          252 train rows are warm-up only: every trial is scored on the SAME
          remaining train rows, and formulas needing more history are rejected
          unscored.  Validation and test signals get earlier rows as warm-up.
Worlds    "data" = the panel as loaded;
          "null" = the same panel after the close-to-close returns of every date
                   have been permuted across tickers (see make_null_panel).  In
                   the null world every factor has exactly zero expected IC and
                   zero expected gross long-short return, so whatever the search
                   "finds" there is pure selection bias.
Arms      every arm spends the SAME trial budget and every proposal is logged:
          random        RandomGrammarProposer, no critic
          evolutionary  EvolutionaryProposer (train fitness), no critic
          agentic       EvolutionaryProposer + Critic + FactorLibrary
                        (+ LLMProposer when ANTHROPIC_API_KEY is set)
          Proposers only ever see TRAIN information, so with the same seed the
          "evolutionary" and "agentic" arms see the identical trial sequence
          (verified and reported as paired_with_evolutionary): the only
          difference between them is the gate.
Search    scale-free formulas only (no raw price / volume level compared across
space     stocks: split-adjusted levels embed future split factors), lookback
          <= the burn-in.  Formulas whose train signal ranks stocks exactly like
          an earlier trial's are logged as duplicate_signal and cost no budget.
Selection random / evolutionary: naive = top-K eligible trials by TRAIN rank-IC
          t-stat (no redundancy check, no validation).  agentic: the critic
          (train t-stat, correlation with the library, validation t-stat).
Test      read in ONE session per arm, after the search has stopped and the
          selection is frozen and logged in the ledger.  That session produces
          (a) final_evaluation of the frozen library (guarded: a second call on
          the same ledger raises) and (b) valid/test diagnostics of every trial
          for the train-vs-test scatter.  Nothing computed there feeds back.

Deflation (all on ONE basis: gross returns, eligible trials only)
-----------------------------------------------------------------
The best in-sample trial is the eligible trial with the largest train GROSS
Sharpe.  Its gross return series is compared with the best-of-N Sharpe that luck
predicts, using N = the ledger's trial count and
  (emp)   V = cross-trial variance of the eligible trials' gross Sharpes
          (Bailey & Lopez de Prado's input; inflated when many trials carry the
          same real signal, which then deflates that signal), or
  (null)  V = 252 / scored days, the sampling variance of a zero-skill Sharpe.
Both assume N independent, NON-adaptive trials.  Neither is trusted on its own:
the calibration that needs no such assumption is the PERMUTATION distribution -
the same search is re-run on K further null draws (--null-draws) and the real
run's best-of-N Sharpe, best t-stat and discovery counts are ranked against it.
Every null-world number is reported as median [min, max] over those draws next
to the one fully evaluated null world.

PBO: CSCV on train returns is only interpretable for the random arm (an
adaptive search has seen every "out-of-sample" block).  pbo_holdout picks the
train-best trial and ranks it on the VALIDATION window, which no proposer sees.

Outputs (in --out): <tag>_results.json, <tag>_summary.txt, three PNGs and the
append-only ledgers of all six loops under ledgers/ (a re-run rotates the old
ledger to *.bak; nothing is deleted).  Results do not depend on --jobs.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")  # one thread per worker process; arms run in parallel instead

import argparse
import hashlib
import json
import math
import multiprocessing
import sys
import time
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aqr import data as D  # noqa: E402
from aqr import dsl  # noqa: E402
from aqr import stats as S  # noqa: E402
from aqr.agents import (CLASSIC_FACTORS, Critic, EvolutionaryProposer, FactorLibrary, LLMProposer,  # noqa: E402
                        RandomGrammarProposer, ResearchLoop, TrialLedger, Verdict, final_evaluation,
                        signal_correlation)
from aqr.agents.base import metric  # noqa: E402
from aqr.agents.orchestrator import resolve_burn_in, tail_panel  # noqa: E402
from aqr.backtest import evaluate_factor  # noqa: E402

ARMS = ("random", "evolutionary", "agentic")
WORLDS = ("data", "null")
SEQUENCES = ("random", "adaptive")       # the two distinct trial sequences (evolutionary == agentic)
SEQ_OF_ARM = {"random": "random", "evolutionary": "adaptive", "agentic": "adaptive"}
NULL_SEED_OFFSET = 7919                  # the fully evaluated null world; draw k of the calibration uses +1+k
ARM_LABEL = {"random": "random search", "evolutionary": "evolutionary", "agentic": "agentic (critic + library)"}
KEYS = ("rank_ic_mean", "ic_tstat_nw", "ls_sharpe", "ls_sharpe_gross", "turnover", "coverage", "n_days")

_STATE: dict = {}  # panels + config, inherited by forked workers (never pickled)


# --------------------------------------------------------------------------- #
# null control
# --------------------------------------------------------------------------- #
def make_null_panel(panel, seed: int = 0):
    """Permutation null: shuffle each date's close-to-close returns across tickers.

    For every pair of consecutive dates the vector of returns is permuted among
    the tickers that have a return on that date (so listing dates and missing
    cells stay where they are), and each close path is rebuilt from its first
    real close.  Open / high / low keep their own-day ratio to the close (bar
    shape stays with the ticker) and volume is untouched.

    What it preserves: each date's cross-sectional return distribution (hence
    the market return and dispersion, outliers included), every ticker's
    volume history and bar shapes, the calendar and the missingness pattern.
    What it destroys: any link between anything knowable about a ticker at
    date t and that ticker's later returns.  Given all data up to t, the
    assignment of the returns of t+1, t+2, ... to tickers is a fresh uniform
    permutation, so for ANY signal the expected IC and the expected gross
    return of a dollar-neutral book are exactly zero.  (Per-ticker volatility
    and beta persistence are destroyed too: price-derived features on the null
    panel are noise series.)
    """
    close = panel["close"]
    C = close.to_numpy(dtype=float)
    T, N = C.shape
    listed = np.isfinite(C)
    # causal forward fill so a gap inside a history does not break the path
    idx = np.where(listed, np.arange(T)[:, None], 0)
    np.maximum.accumulate(idx, axis=0, out=idx)
    Cff = np.take_along_axis(C, idx, axis=0)
    Cff[~np.take_along_axis(listed, idx, axis=0)] = np.nan
    with np.errstate(all="ignore"):
        R = Cff[1:] / Cff[:-1] - 1.0                       # (T-1, N); NaN before a listing
    ok = np.isfinite(R)
    rng = np.random.default_rng(seed)
    Rn = np.full_like(R, np.nan)
    for t in range(T - 1):
        j = np.flatnonzero(ok[t])
        if j.size:
            Rn[t, j] = R[t, rng.permutation(j)]
    growth = np.ones((T, N))
    growth[1:] = np.where(np.isfinite(Rn), 1.0 + Rn, 1.0)
    path = np.cumprod(growth, axis=0)
    has = listed.any(axis=0)
    first = np.argmax(listed, axis=0)
    cols = np.arange(N)
    base = np.where(has, C[first, cols] / path[first, cols], np.nan)
    Cn = path * base[None, :]
    Cn[~listed] = np.nan                                   # same missing cells as the source
    with np.errstate(all="ignore"):
        ratio = Cn / C
    meta = dict(getattr(panel, "meta", {}) or {})
    meta.update({"null_control": True, "null_seed": int(seed),
                 "null_method": "close-to-close returns permuted across tickers within each date"})
    out = D.Panel(meta=meta)
    for f in ("open", "high", "low"):
        out[f] = pd.DataFrame(panel[f].to_numpy(dtype=float) * ratio, index=close.index, columns=close.columns)
    out["close"] = pd.DataFrame(Cn, index=close.index, columns=close.columns)
    out["volume"] = panel["volume"].copy()
    out["returns"] = out["close"].pct_change(fill_method=None)
    return out


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
class NoGateCritic(Critic):
    """Arms without a critic: every admissible proposal (parsable, within the
    complexity limit, scale-free, lookback within the burn-in) is backtested on
    TRAIN and logged, and the loop accepts nothing.  The naive selection is made
    afterwards, from the ledger, on train only."""

    def __init__(self, max_complexity: int = 25, min_coverage: float = 0.5):
        super().__init__(max_complexity=max_complexity, min_coverage=min_coverage, max_corr=1.0,
                         min_tstat=0.0, min_valid_tstat=None)

    def config(self) -> dict:
        return {"gate": "none (naive post-hoc selection by train)", "max_complexity": self.max_complexity,
                "min_coverage": self.min_coverage, "require_scale_free": self.require_scale_free}

    def check_train(self, signal, metrics_train, library=None) -> Verdict:
        cov = metric(metrics_train, "coverage")
        if not math.isfinite(cov) or cov < self.min_coverage:
            return Verdict(False, "coverage", f"coverage {cov:.2f} < {self.min_coverage:.2f}")
        return Verdict(False, "ungated", "backtested on train; this arm has no critic")


class _Recorder:
    """evaluate_factor wrapper that remembers each call's full result."""

    def __init__(self):
        self.calls: list = []

    def __call__(self, signal, panel, **kw):
        m = evaluate_factor(signal, panel, **kw)
        self.calls.append((id(panel), m))
        return m


def _pick(m: dict | None) -> dict:
    return {k: metric(m, k) for k in KEYS}


def _spearman(x, y) -> float:
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 3:
        return float("nan")
    rx, ry = pd.Series(x[ok]).rank().to_numpy(), pd.Series(y[ok]).rank().to_numpy()
    if rx.std() == 0 or ry.std() == 0:
        return float("nan")
    return float(np.corrcoef(rx, ry)[0, 1])


def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_jsonable(v) for v in o]
    if isinstance(o, (np.ndarray, pd.Series, pd.Index)):
        return [_jsonable(v) for v in o.tolist()]
    if isinstance(o, (bool, np.bool_)):
        return bool(o)
    if isinstance(o, (int, np.integer)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        f = float(o)
        return f if math.isfinite(f) else None
    if isinstance(o, pd.Timestamp):
        return str(o.date())
    if isinstance(o, Path):
        return str(o)
    return o


def _split_signal(sig: pd.DataFrame, panel) -> pd.DataFrame:
    return sig.loc[panel["close"].index]


def _make_arm(arm: str, cfg: dict):
    """(proposers, critic) of one arm.  Proposer seeds depend on the arm only, so the
    evolutionary and agentic arms draw the same random numbers."""
    seed = int(cfg["seed"])
    gate = dict(max_complexity=cfg["max_complexity"], min_coverage=cfg["min_coverage"])
    if arm == "random":
        return [RandomGrammarProposer(seed=seed + 1, max_depth=cfg["max_depth"])], NoGateCritic(**gate)
    if arm == "evolutionary":
        return [EvolutionaryProposer(seed=seed + 2, max_depth=cfg["max_depth"])], NoGateCritic(**gate)
    if arm == "agentic":
        critic = Critic(max_corr=cfg["max_corr"], min_tstat=cfg["min_tstat"],
                        min_valid_tstat=cfg["min_valid_tstat"], **gate)
        proposers = [EvolutionaryProposer(seed=seed + 2, max_depth=cfg["max_depth"])]
        if cfg.get("use_llm"):
            llm = LLMProposer(critic_config=critic.config())
            if llm.available:
                proposers.insert(0, llm)
        return proposers, critic
    raise ValueError(f"unknown arm {arm!r}")


def _naive_library(loop: ResearchLoop, ledger: TrialLedger, top_k: int) -> FactorLibrary:
    """Top-K eligible trials by TRAIN rank-IC t-stat: no redundancy check, no validation."""
    library = FactorLibrary()
    top = sorted(ledger.eligible_trials(), key=lambda t: -t.train("ic_tstat_nw"))[:top_k]
    for t in top:
        library.add(t.canonical, loop.train_signal(t.canonical), t.metrics_train, None,
                    proposer=t.proposer, round=t.round, trial_id=t.trial_id)
    return library


def _combined_on(library: FactorLibrary, full, panel, bt: dict) -> dict | None:
    """Equal-weight combination of a library scored on ``panel`` (signals from the full causal history)."""
    if len(library) == 0:
        return None
    sigs = {f.expr: _split_signal(dsl.evaluate(f.expr, full), panel) for f in library}
    return evaluate_factor(FactorLibrary.combine_signals(sigs, library.weights("equal")), panel, **bt)


# --------------------------------------------------------------------------- #
# statistics of one search (train only) - shared by the arms and the null draws
# --------------------------------------------------------------------------- #
def search_stats(ledger: TrialLedger, res, alpha: float = 0.05, pbo_splits: int = 10) -> dict:
    """Everything the SEARCH produced, from train data alone, on one basis.

    Selection, PSR and the variance V are all gross and all over the ledger's
    eligible trials: the best trial is the eligible trial with the largest
    train gross Sharpe, its gross return series goes into PSR / DSR, and V is
    the variance of the eligible trials' gross Sharpes.
    """
    n_trials = max(int(ledger.n_trials), 1)
    elig = ledger.eligible_trials()
    sg = ledger.trial_sharpes("train", "ls_sharpe_gross")
    sn = ledger.trial_sharpes("train", "ls_sharpe")
    var_g = float(np.var(sg, ddof=1)) if sg.size >= 2 else float("nan")
    var_n = float(np.var(sn, ddof=1)) if sn.size >= 2 else float("nan")
    nd = [t.train("n_days") for t in elig]
    n_scored = float(np.median(nd)) if nd else float("nan")
    var_null = 252.0 / n_scored if nd else float("nan")     # zero-skill sampling variance of an annualised Sharpe
    out = {
        "n_trials": n_trials, "n_records": int(ledger.n_records), "n_evaluated": int(ledger.n_evaluated),
        "n_eligible": len(elig), "n_signal_duplicates": int(ledger.n_signal_duplicates),
        "n_mirrored_trials": int(ledger.n_mirrors), "n_distinct_signals_up_to_sign": int(ledger.n_distinct_signals),
        "train_scored_days_median": n_scored,
        "var_trial_sharpes_gross": var_g, "mean_trial_sharpes_gross": float(sg.mean()) if sg.size else float("nan"),
        "var_trial_sharpes_net": var_n, "mean_trial_sharpes_net": float(sn.mean()) if sn.size else float("nan"),
        "var_null_theory": var_null,
        "expected_max_sharpe_null": S.expected_max_sharpe(n_trials, var_g),
        "expected_max_sharpe_null_theory_var": S.expected_max_sharpe(n_trials, var_null),
    }
    best = ledger.best_trial("ls_sharpe_gross", "train")
    best_net = ledger.best_trial("ls_sharpe", "train")
    best_ic = ledger.best_trial("ic_tstat_nw", "train")
    out["best_gross_sharpe"] = best.train("ls_sharpe_gross") if best else float("nan")
    out["best_net_sharpe"] = best_net.train("ls_sharpe") if best_net else float("nan")
    out["best_ic_tstat"] = best_ic.train("ic_tstat_nw") if best_ic else float("nan")
    out["best_gross_trial_id"] = best.trial_id if best else None
    out["best_net_trial_id"] = best_net.trial_id if best_net else None
    out["best_ic_trial_id"] = best_ic.trial_id if best_ic else None
    if best is not None:
        r = best.metrics_train.get("ls_returns_gross")
        r = r.dropna() if isinstance(r, pd.Series) else pd.Series(dtype=float)
        if len(r) > 2:
            out["best_gross_psr"] = S.probabilistic_sharpe(r, 0.0)
            out["best_gross_dsr_emp_var"] = S.deflated_sharpe(r, n_trials, var_g)
            out["best_gross_dsr_null_var"] = S.deflated_sharpe(r, n_trials, var_null)

    # multiple testing on the train rank-IC t-stats of every counted trial (unscored trials get p = 1)
    counted = [t for t in ledger.trials if not t.is_duplicate]
    tstats = np.array([metric(t.metrics_train, "ic_tstat_nw") for t in counted])
    pv = S.tstat_to_pvalue(tstats, two_sided=False) if tstats.size else np.array([])
    raw = pv <= alpha
    out.update({"n_sig_raw": int(raw.sum()), "n_sig_bh": int(S.benjamini_hochberg(pv, alpha).sum()) if pv.size else 0,
                "n_sig_bonferroni": int(S.bonferroni(pv, alpha).sum()) if pv.size else 0})

    gross = res.trial_returns_train_gross
    cols = [t.trial_id for t in elig if gross is not None and t.trial_id in gross.columns]
    out["effective_n_trials"] = S.effective_n_trials(gross[cols], method="eigen") if len(cols) >= 2 else float("nan")
    sig_cols = [t.trial_id for t, r_ in zip(counted, raw) if r_ and t.trial_id in cols]
    # how many independent bets the raw-significant trials amount to (clones and near-clones collapse)
    out["n_sig_raw_effective"] = (S.effective_n_trials(gross[sig_cols], method="eigen") if len(sig_cols) >= 2
                                  else float(len(sig_cols)))
    pbo = S.pbo_cscv(gross[cols], n_splits=pbo_splits) if len(cols) >= 2 else None
    out["pbo_cscv_gross"] = None if pbo is None else float(pbo)
    out["pbo_cscv_prob_oos_loss"] = None if pbo is None else pbo.prob_oos_loss
    out["pbo_cscv_detail"] = None if pbo is None else {"n_combinations": pbo.n_combinations,
                                                       "n_strategies": pbo.n_strategies,
                                                       "is_oos_slope": pbo.is_oos_slope}
    return out


# --------------------------------------------------------------------------- #
# one arm
# --------------------------------------------------------------------------- #
def run_arm(arm: str, world: str, train, valid, test, full, cfg: dict, ledger_path=None,
            planted_expr: str | None = None) -> dict:
    """Run one search arm on (train, valid); then open the test set once."""
    t0 = time.time()
    seed = int(cfg["seed"])
    bt = dict(horizon=cfg["horizon"], n_quantiles=cfg["n_quantiles"], cost_bps=cfg["cost_bps"], delay=cfg["delay"])
    proposers, critic = _make_arm(arm, cfg)

    # ---------------- search: sees TRAIN and VALID only ----------------------
    ledger = TrialLedger(ledger_path, mode="fresh")
    loop = ResearchLoop(train, valid, proposers, critic=critic, budget=cfg["budget"], seed=seed, ledger=ledger,
                        round_size=cfg["round_size"], burn_in=cfg.get("burn_in"), **bt)
    res = loop.run()
    t_loop = time.time() - t0
    stats = search_stats(ledger, res, pbo_splits=cfg["pbo_splits"])
    elig = ledger.eligible_trials()
    by_id = {t.trial_id: t for t in elig}

    # ---------------- selection: frozen BEFORE any test access ---------------
    if arm == "agentic":
        library, selection = res.library, "critic: train t-stat, |corr| with library, validation t-stat"
    else:
        library = _naive_library(loop, ledger, cfg["top_k"])
        selection = (f"naive: top-{cfg['top_k']} eligible trials by train rank-IC t-stat "
                     "(no redundancy or validation check)")
    best_sr = by_id.get(stats["best_gross_trial_id"])      # THE best in-sample trial (gross, eligible)
    best_net = by_id.get(stats["best_net_trial_id"])
    best_ic = by_id.get(stats["best_ic_trial_id"])
    lib_ids = {f.trial_id for f in library}
    ledger.log_event("selection_frozen", arm=arm, world=world, rule=selection, library=library.exprs,
                     best_train_gross_sharpe_trial=None if best_sr is None else best_sr.trial_id,
                     best_train_ic_trial=None if best_ic is None else best_ic.trial_id)

    # ---------------- the single test session --------------------------------
    t1 = time.time()
    ledger.log_event("test_session_start", arm=arm, world=world, n_trials_scored=len(elig),
                     note="valid/test diagnostics of every eligible trial + final_evaluation; no feedback")
    keep = {t.trial_id for t in (best_sr, best_net, best_ic) if t is not None} | lib_ids
    planted_train = None
    if planted_expr:
        planted_train = loop.train_signal(planted_expr)
    rows, kept, valid_gross = [], {}, {}
    for t in elig:
        sig = dsl.evaluate(t.canonical, full)       # causal: equals the loop's train / warm-up signals
        mv = evaluate_factor(_split_signal(sig, valid), valid, **bt)
        mt = evaluate_factor(_split_signal(sig, test), test, **bt)
        valid_gross[t.trial_id] = mv["ls_returns_gross"]
        row = {"trial_id": t.trial_id, "expr": t.canonical, "round": t.round, "complexity": t.complexity,
               "turnover": t.train("turnover"), "in_library": t.trial_id in lib_ids,
               "mirror_of": t.mirror_of}
        for split, m in (("train", t.metrics_train), ("valid", mv), ("test", mt)):
            row[f"{split}_net"] = metric(m, "ls_sharpe")
            row[f"{split}_gross"] = metric(m, "ls_sharpe_gross")
            row[f"{split}_ic"] = metric(m, "rank_ic_mean")
            row[f"{split}_t"] = metric(m, "ic_tstat_nw")
        if planted_train is not None:
            row["corr_planted"] = signal_correlation(_split_signal(sig, loop.panel_train_eval), planted_train)
        if t.trial_id in keep:
            kept[t.trial_id] = {"valid": mv, "test": mt}
        rows.append(row)
    cloud = pd.DataFrame(rows)

    for f in library:                               # naive arms: fill in the validation column (report only)
        if f.metrics_valid is None and f.trial_id in kept:
            f.metrics_valid = dict(kept[f.trial_id]["valid"])
    rec = _Recorder()
    report = final_evaluation(library, test, ledger, panel_train=train, panel_valid=valid, loop_result=res,
                              method="equal", n_boot=cfg["n_boot"], seed=seed, evaluate_factor=rec,
                              basis="gross", **bt)
    comb_test = None
    for pid, m in rec.calls:                        # last call on the test panel = the combined library
        if pid == id(test):
            comb_test = m

    # ---------------- numbers --------------------------------------------------
    n_trials = stats["n_trials"]

    def trial_block(t, deflate: bool = False) -> dict | None:
        if t is None:
            return None
        k = kept.get(t.trial_id, {})
        out = {"expr": t.canonical, "trial_id": t.trial_id, "complexity": t.complexity,
               "in_library": t.trial_id in lib_ids,
               "train": _pick(t.metrics_train), "valid": _pick(k.get("valid")), "test": _pick(k.get("test"))}
        if deflate:
            # one basis throughout: chosen by gross Sharpe, gross returns, variance of gross trial Sharpes
            out["basis"] = "gross"
            out["train_psr"] = stats.get("best_gross_psr")
            out["train_dsr"] = stats.get("best_gross_dsr_emp_var")
            out["train_dsr_null_var"] = stats.get("best_gross_dsr_null_var")
            rt = (k.get("test") or {}).get("ls_returns_gross")
            if isinstance(rt, pd.Series) and len(rt) >= 20 and cfg["n_boot"]:
                ci = S.stationary_block_bootstrap_ci(rt, S.sharpe, n_boot=cfg["n_boot"], seed=seed)
                out["test_gross_sharpe_ci95"] = [ci.lo, ci.hi]
        return out

    top_decile, cloud_stats = {}, {}
    if len(cloud):
        n_top = max(1, int(round(0.1 * len(cloud))))
        td = cloud.nlargest(n_top, "train_t")
        top_decile = {"n": n_top, "ranked_by": "train rank-IC t-stat",
                      **{c: float(td[c].mean()) for c in cloud.columns
                         if c.split("_")[0] in ("train", "valid", "test")}}
        cloud_stats = {
            "n": int(len(cloud)),
            "spearman_train_test_gross": _spearman(cloud["train_gross"], cloud["test_gross"]),
            "spearman_train_test_tstat": _spearman(cloud["train_t"], cloud["test_t"]),
            "spearman_train_valid_tstat": _spearman(cloud["train_t"], cloud["valid_t"]),
            "max_train_gross": float(cloud["train_gross"].max()),
            "max_train_net": float(cloud["train_net"].max()),
            "std_train_gross": float(cloud["train_gross"].std()),
            "std_test_gross": float(cloud["test_gross"].std()),
            "mean_train_gross": float(cloud["train_gross"].mean()),
            "mean_test_gross": float(cloud["test_gross"].mean()),
            "share_test_gross_positive": float((cloud["test_gross"] > 0).mean()),
            # calibration of the rank-IC t-stat (under a true null: mean 0, sd 1, 5% above 1.645)
            "mean_train_tstat": float(cloud["train_t"].mean()), "std_train_tstat": float(cloud["train_t"].std()),
            "mean_test_tstat": float(cloud["test_t"].mean()), "std_test_tstat": float(cloud["test_t"].std()),
            "share_train_tstat_gt_1.645": float((cloud["train_t"] > 1.645).mean()),
            "share_valid_tstat_gt_1.645": float((cloud["valid_t"] > 1.645).mean()),
            "share_test_tstat_gt_1.645": float((cloud["test_t"] > 1.645).mean()),
        }

    # PBO on a window the search never saw: pick on train, rank on validation
    ids = [t.trial_id for t in elig]
    pbo_h = None
    if len(ids) >= 2:
        is_m = pd.DataFrame({i: by_id[i].metrics_train["ls_returns_gross"] for i in ids})
        oos_m = pd.DataFrame({i: valid_gross[i] for i in ids})
        pbo_h = S.pbo_holdout(is_m, oos_m, n_blocks=cfg["pbo_splits"])

    comb = report.get("combined") or {}
    ct = comb.get("test") or {}
    corr = library.correlation_matrix().to_numpy() if len(library) >= 2 else None
    rt_lib = None if comb_test is None else comb_test["ls_returns_gross"].dropna()
    n_test_ret = 0 if rt_lib is None else int(len(rt_lib))
    lib = {
        "selection": selection, "size": len(library), "exprs": library.exprs,
        "mean_abs_pairwise_corr": (float(np.nanmean(np.abs(corr[np.triu_indices(len(library), 1)])))
                                   if corr is not None else None),
        # participation ratio of the signal-correlation matrix: k for k unrelated factors, 1 for k clones
        "effective_n_factors": (float(len(library) ** 2 / np.nansum(np.nan_to_num(corr) ** 2))
                                if corr is not None else float(len(library))),
        # gross returns, "as if all N trials had been searched on the test window itself", zero-skill V = 252 / T_test
        "test_dsr_null_var": (S.deflated_sharpe(rt_lib, n_trials, 252.0 / n_test_ret) if n_test_ret > 2 else None),
        "test_sharpe_net": ct.get("sharpe"), "test_sharpe_gross": ct.get("ls_sharpe_gross"),
        "test_sharpe_ci95": ct.get("sharpe_ci95"), "test_psr": ct.get("psr"), "test_psr_gross": ct.get("psr_gross"),
        "test_dsr_emp_var": ct.get("dsr"), "test_rank_ic": ct.get("rank_ic_mean"),
        "test_ic_tstat": ct.get("ic_tstat_nw"), "test_turnover": ct.get("turnover"),
        "test_boot_p_sharpe_le_0": ct.get("boot_p_sharpe_le_0"),
        "train_sharpe_net": (comb.get("train") or {}).get("sharpe"),
        "train_sharpe_gross": (comb.get("train") or {}).get("sharpe_gross"),
        "valid_sharpe_net": (comb.get("valid") or {}).get("sharpe"),
        "valid_sharpe_gross": (comb.get("valid") or {}).get("sharpe_gross"),
        "haircut_train_to_test": comb.get("sharpe_haircut_train_to_test"),
        "n_factors_test_significant": report.get("n_factors_test_significant"),
    }

    # consistency: the loop's own validation numbers must equal the recomputed ones
    diffs = [abs(t.valid("ic_tstat_nw") - cloud.loc[cloud["trial_id"] == t.trial_id, "valid_t"].iloc[0])
             for t in elig if t.metrics_valid is not None and math.isfinite(t.valid("ic_tstat_nw"))]
    planted = None
    if planted_expr and len(cloud):
        # Everything in the synthetic panel except the planted signal is noise, so a factor's true IC is
        # (its correlation with the planted signal) x (planted IC).  Buckets by SIGNED correlation:
        #   strong  >= 0.5 | partial 0.1 .. 0.5 (a real but diluted copy) | unrelated < 0.1 = false discovery
        #   (true IC below a tenth of the planted one, or wrong-signed).
        cp = cloud["corr_planted"].astype(float)
        proxies = cloud[cp.abs() >= 0.5]
        lib_rows = cloud[cloud["in_library"]]
        lc = lib_rows["corr_planted"].astype(float)
        planted = {
            "n_trials_proxy_abs_corr_ge_0.5": int(len(proxies)),
            "first_proxy_trial_number": int(proxies["trial_id"].min()) + 1 if len(proxies) else None,
            "library_corr_with_planted": {r.expr: r.corr_planted for r in lib_rows.itertuples()},
            "library_n_strong_corr_ge_0.5": int((lc >= 0.5).sum()),
            "library_n_partial_corr_0.1_to_0.5": int(((lc >= 0.1) & (lc < 0.5)).sum()),
            "library_n_false_discoveries_corr_lt_0.1": int((~(lc >= 0.1)).sum()),
            "recovered": bool((lc >= 0.5).any()),
        }
    summ = ledger.summary()
    ledger.log_event("test_session_end", arm=arm, world=world)
    ledger.close()
    mt = report.get("multiple_testing_train") or {}
    return {
        "arm": arm, "world": world,
        "proposers": [getattr(p, "name", type(p).__name__) for p in proposers],
        "critic": critic.config(),
        "burn_in": loop.burn_in, "train_scored_days": loop.n_train_eval,
        "n_trials": int(ledger.n_trials), "n_records": int(ledger.n_records),
        "n_evaluated": int(ledger.n_evaluated), "n_eligible": len(elig),
        "n_signal_duplicates": stats["n_signal_duplicates"], "n_mirrored_trials": stats["n_mirrored_trials"],
        "n_distinct_signals_up_to_sign": stats["n_distinct_signals_up_to_sign"],
        "n_valid_looks_in_loop": int(ledger.n_valid_looks),
        "stage_counts": summ["by_stage"], "stopped": res.stopped,
        "trial_exprs_digest": hashlib.sha1("\n".join(t.canonical or t.expr for t in ledger.trials)
                                           .encode()).hexdigest()[:16],
        "elapsed_loop_sec": round(t_loop, 1), "elapsed_test_session_sec": round(time.time() - t1, 1),
        "search": {k: v for k, v in stats.items() if k != "pbo_cscv_detail"},
        "deflation": {"basis": "gross returns, gross Sharpes of eligible trials", "n_trials": n_trials,
                      "n_eligible": len(elig),
                      "var_trial_sharpes_gross": stats["var_trial_sharpes_gross"],
                      "mean_trial_sharpes_gross": stats["mean_trial_sharpes_gross"],
                      "var_trial_sharpes_net": stats["var_trial_sharpes_net"],
                      "mean_trial_sharpes_net": stats["mean_trial_sharpes_net"],
                      "var_null_theory": stats["var_null_theory"],
                      "expected_max_sharpe_null": stats["expected_max_sharpe_null"],
                      "expected_max_sharpe_null_theory_var": stats["expected_max_sharpe_null_theory_var"],
                      "effective_n_trials": stats["effective_n_trials"]},
        "best_train_sharpe_trial": trial_block(best_sr, True),
        "best_train_net_sharpe_trial": trial_block(best_net),
        "best_train_ic_trial": trial_block(best_ic),
        "top_decile_by_train": top_decile,
        "cloud_stats": cloud_stats,
        "pbo_train_gross": stats["pbo_cscv_gross"],
        "pbo_gross_detail": None if stats["pbo_cscv_detail"] is None else {
            **stats["pbo_cscv_detail"], "prob_oos_loss": stats["pbo_cscv_prob_oos_loss"],
            "interpretable": arm == "random",
            "note": ("fixed list of formulas: interpretable" if arm == "random" else
                     "adaptive search: the CSCV out-of-sample blocks were seen by the search; biased "
                     "towards 'not overfit' - read pbo_holdout and the null-draw distribution instead")},
        "pbo_holdout": None if pbo_h is None else {
            "pbo": float(pbo_h), "prob_oos_loss": pbo_h.prob_oos_loss, "n_blocks": pbo_h.n_splits,
            "oos_rank_full": pbo_h.oos_rank_full, "oos_sharpe_full": pbo_h.oos_sharpe_full,
            "is_sharpe": pbo_h.is_sharpe, "is_best_trial_id": ids[pbo_h.is_best] if pbo_h.is_best >= 0 else None,
            "window": "pick = best train gross Sharpe; ranked on validation (never shown to proposers)"},
        "multiple_testing_train": {**mt, "n_significant_raw_effective": stats["n_sig_raw_effective"]},
        "library": lib,
        "planted": planted,
        "consistency_max_abs_diff_valid_tstat": float(max(diffs)) if diffs else None,
        "final_evaluation": report,
        "cloud": {c: cloud[c].tolist() for c in cloud.columns} if len(cloud) else {},
        "test_pnl": (None if comb_test is None else
                     {"dates": [str(d.date()) for d in comb_test["ls_returns"].index],
                      "net": comb_test["ls_returns"].tolist(),
                      "gross": comb_test["ls_returns_gross"].tolist()}),
        "ledger_path": None if ledger_path is None else str(ledger_path),
    }


def _job(job):
    warnings.simplefilter("ignore", RuntimeWarning)
    if job[0] == "null_draw":
        return run_null_draw(job[1], job[2], _STATE["panel"], _STATE["cfg"])
    world, arm = job
    p, cfg = _STATE["panels"][world], _STATE["cfg"]
    path = Path(cfg["out"]) / "ledgers" / f"{cfg['tag']}_{world}_{arm}.jsonl"
    return run_arm(arm, world, p["train"], p["valid"], p["test"], p["full"], cfg, ledger_path=path,
                   planted_expr=cfg.get("planted_expr"))


# --------------------------------------------------------------------------- #
# null calibration: the same search on K further permutation draws
# --------------------------------------------------------------------------- #
NULL_KEYS = ("best_gross_sharpe", "best_net_sharpe", "best_ic_tstat", "n_sig_raw", "n_sig_bh", "n_sig_bonferroni",
             "n_sig_raw_effective", "var_trial_sharpes_gross", "mean_trial_sharpes_gross", "pbo_cscv_gross",
             "pbo_cscv_prob_oos_loss", "best_gross_psr", "best_gross_dsr_emp_var", "best_gross_dsr_null_var",
             "effective_n_trials", "n_signal_duplicates", "n_eligible",
             "naive_lib_test_gross", "naive_lib_test_net", "naive_lib_test_ic_t",
             "agentic_lib_size", "agentic_lib_test_gross", "agentic_lib_test_net", "agentic_n_valid_looks",
             "best_gross_valid_gross", "best_gross_test_gross",
             "textbook_test_gross", "textbook_n_test_sig_raw")


def run_null_draw(k: int, seq: str, panel, cfg: dict) -> dict:
    """One further null world: shuffle, split, run the SAME search, keep its summary statistics.

    ``seq`` = "random" (the random arm) or "adaptive" (the evolutionary proposer; run with the agentic
    critic, which changes nothing about the trial sequence, so the ledger also yields the evolutionary
    arm's naive selection and the agentic arm's library).  The test window of the draw is read once, for
    the frozen libraries and the best trial only.
    """
    bt = dict(horizon=cfg["horizon"], n_quantiles=cfg["n_quantiles"], cost_bps=cfg["cost_bps"], delay=cfg["delay"])
    null_seed = int(cfg["seed"]) + NULL_SEED_OFFSET + 1 + int(k)
    null = make_null_panel(panel, seed=null_seed)
    train, valid, test = D.split_panel(null, cfg["train_frac"], cfg["train_frac"] + cfg["valid_frac"])
    proposers, critic = _make_arm("random" if seq == "random" else "agentic", {**cfg, "use_llm": False})
    ledger = TrialLedger(None)
    loop = ResearchLoop(train, valid, proposers, critic=critic, budget=cfg["budget"], seed=int(cfg["seed"]),
                        ledger=ledger, round_size=cfg["round_size"], burn_in=cfg.get("burn_in"), **bt)
    res = loop.run()
    out = search_stats(ledger, res, pbo_splits=cfg["pbo_splits"])
    out.pop("pbo_cscv_detail", None)
    out.update({"draw": int(k), "sequence": seq, "null_seed": null_seed})
    naive = _naive_library(loop, ledger, cfg["top_k"])               # frozen before the test window is read
    best = ledger.best_trial("ls_sharpe_gross", "train")
    m = _combined_on(naive, null, test, bt)
    out.update({"naive_lib_test_gross": metric(m, "ls_sharpe_gross"), "naive_lib_test_net": metric(m, "ls_sharpe"),
                "naive_lib_test_ic_t": metric(m, "ic_tstat_nw")})
    if best is not None:
        sig = dsl.evaluate(best.canonical, null)
        out["best_gross_valid_gross"] = metric(evaluate_factor(_split_signal(sig, valid), valid, **bt), "ls_sharpe_gross")
        out["best_gross_test_gross"] = metric(evaluate_factor(_split_signal(sig, test), test, **bt), "ls_sharpe_gross")
    if seq == "adaptive":
        m = _combined_on(res.library, null, test, bt)
        out.update({"agentic_lib_size": len(res.library), "agentic_n_valid_looks": int(ledger.n_valid_looks),
                    "agentic_lib_test_gross": metric(m, "ls_sharpe_gross"),
                    "agentic_lib_test_net": metric(m, "ls_sharpe")})
    else:                                                            # the no-search baseline, once per draw
        sigs, ts = {}, []
        for name, (expr, _) in CLASSIC_FACTORS.items():
            sg = _split_signal(dsl.evaluate(expr, null), test)
            sigs[expr] = sg
            ts.append(metric(evaluate_factor(sg, test, **bt), "ic_tstat_nw"))
        w = {e: 1.0 / len(sigs) for e in sigs}
        m = evaluate_factor(FactorLibrary.combine_signals(sigs, w), test, **bt)
        pv = S.tstat_to_pvalue(np.array(ts, dtype=float), two_sided=False)
        out.update({"textbook_test_gross": metric(m, "ls_sharpe_gross"), "textbook_n_test_sig_raw": int(np.sum(pv <= 0.05))})
    return {k_: (None if isinstance(v, float) and not math.isfinite(v) else v) for k_, v in out.items()}


def summarise_null_draws(draws: list[dict], arms: dict, baselines: dict | None = None) -> dict:
    """Per trial sequence: the distribution of each search statistic over the null draws, and where the
    fully evaluated worlds fall in it.

    Permutation p-value = (1 + #{null draws with statistic >= observed}) / (K + 1): the share of skill-less
    worlds in which the SAME search does at least as well.  It needs no assumption about independence or
    adaptivity of the trials.  A null draw in which the agentic critic accepted nothing has no library
    Sharpe; it counts as "not at least as good" (the rule made no claim there), so the agentic library
    p-value is the unconditional chance that the whole pipeline produces a library this good from noise.
    """
    out: dict = {"n_draws": 0, "sequences": {}, "p_values": {}}
    by_seq = {seq: [d for d in draws if d["sequence"] == seq] for seq in SEQUENCES}
    for seq, rows in by_seq.items():
        out["n_draws"] = max(out["n_draws"], len(rows))
        dist = {}
        for key in NULL_KEYS:
            v = np.array([np.nan if d.get(key) is None else float(d[key]) for d in rows], dtype=float)
            v = v[np.isfinite(v)]
            if not v.size:
                continue
            dist[key] = {"n": int(v.size), "median": float(np.median(v)), "mean": float(v.mean()),
                         "min": float(v.min()), "max": float(v.max()),
                         "q05": float(np.quantile(v, 0.05)), "q25": float(np.quantile(v, 0.25)),
                         "q75": float(np.quantile(v, 0.75)), "q95": float(np.quantile(v, 0.95)),
                         "share_gt_0": float(np.mean(v > 0)), "values": v.tolist()}
        for key, name in (("best_gross_dsr_emp_var", "share_dsr_emp_var_gt_0.95"),
                          ("best_gross_dsr_null_var", "share_dsr_null_var_gt_0.95"),
                          ("best_gross_psr", "share_psr_gt_0.95")):
            if key in dist:
                dist[key][name] = float(np.mean(np.array(dist[key]["values"]) > 0.95))
        out["sequences"][seq] = dist

    def p_right(seq, key, obs, missing_counts=False):
        rows = by_seq.get(seq) or []
        vals = [d.get(key) for d in rows]
        if not missing_counts:
            vals = [v for v in vals if v is not None]
        if not vals or obs is None or not math.isfinite(float(obs)):
            return None
        return float((1 + sum(1 for x in vals if x is not None and x >= float(obs))) / (len(vals) + 1))

    for world in WORLDS:
        out["p_values"][world] = {}
        for arm in ARMS:
            a, seq = arms[world][arm], SEQ_OF_ARM[arm]
            st, lib = a["search"], a["library"]
            best = a.get("best_train_sharpe_trial") or {}
            ag = arm == "agentic"
            out["p_values"][world][arm] = {
                "best_gross_sharpe": p_right(seq, "best_gross_sharpe", st.get("best_gross_sharpe")),
                "best_net_sharpe": p_right(seq, "best_net_sharpe", st.get("best_net_sharpe")),
                "best_ic_tstat": p_right(seq, "best_ic_tstat", st.get("best_ic_tstat")),
                "n_sig_raw": p_right(seq, "n_sig_raw", st.get("n_sig_raw")),
                "n_sig_bh": p_right(seq, "n_sig_bh", st.get("n_sig_bh")),
                "n_sig_bonferroni": p_right(seq, "n_sig_bonferroni", st.get("n_sig_bonferroni")),
                "var_trial_sharpes_gross": p_right(seq, "var_trial_sharpes_gross", st.get("var_trial_sharpes_gross")),
                "best_gross_trial_test_gross_sharpe": p_right(seq, "best_gross_test_gross",
                                                              (best.get("test") or {}).get("ls_sharpe_gross")),
                "library_test_gross_sharpe": p_right(seq, "agentic_lib_test_gross" if ag else "naive_lib_test_gross",
                                                     lib.get("test_sharpe_gross"), missing_counts=ag),
                "library_test_net_sharpe": p_right(seq, "agentic_lib_test_net" if ag else "naive_lib_test_net",
                                                   lib.get("test_sharpe_net"), missing_counts=ag),
            }
        if baselines is not None:
            ew = (baselines.get(world) or {}).get("equal_weight_all") or {}
            out["p_values"][world]["textbook"] = {
                "equal_weight_test_gross_sharpe": p_right("random", "textbook_test_gross",
                                                          (ew.get("test") or {}).get("ls_sharpe_gross")),
                "n_test_significant_raw": p_right("random", "textbook_n_test_sig_raw",
                                                  ((baselines.get(world) or {}).get("n_test_significant") or {}).get("raw")),
            }
    return out


# --------------------------------------------------------------------------- #
# baselines (no search): the textbook factors
# --------------------------------------------------------------------------- #
def evaluate_baselines(train, valid, test, full, bt: dict, alpha: float = 0.05, n_boot: int = 500,
                       seed: int = 0, burn_in: int | None = None) -> dict:
    """Textbook factors scored like the trials: train on the rows after the burn-in, valid / test whole."""
    b = resolve_burn_in(len(train["close"]), burn_in)
    scored = {"train": tail_panel(train, b), "valid": valid, "test": test}
    rows, test_sigs = [], {}
    for name, (expr, why) in CLASSIC_FACTORS.items():
        sig = dsl.evaluate(expr, full)
        row = {"name": name, "expr": expr, "rationale": why, "lookback": dsl.lookback(expr),
               "scale_free": dsl.is_scale_free(expr)}
        for split, p in scored.items():
            row[split] = _pick(evaluate_factor(_split_signal(sig, p), p, **bt))
        test_sigs[expr] = _split_signal(sig, test)
        rows.append(row)
    t = np.array([r["test"]["ic_tstat_nw"] for r in rows], dtype=float)
    pv = S.tstat_to_pvalue(t, two_sided=False)
    bh, bonf = S.benjamini_hochberg(pv, alpha), S.bonferroni(pv, alpha)
    for r, p, a, b_ in zip(rows, pv, bh, bonf):
        r["test_pvalue_one_sided"] = float(p)
        r["test_significant_bh"], r["test_significant_bonferroni"] = bool(a), bool(b_)
    w = {e: 1.0 / len(test_sigs) for e in test_sigs}
    m = evaluate_factor(FactorLibrary.combine_signals(test_sigs, w), test, **bt)
    ci = S.stationary_block_bootstrap_ci(m["ls_returns"], S.sharpe, n_boot=n_boot, seed=seed) if n_boot else None
    return {"factors": rows,
            "n_test_significant": {"raw": int(np.sum(pv <= alpha)), "bh": int(bh.sum()), "bonferroni": int(bonf.sum())},
            "equal_weight_all": {"test": _pick(m), "test_sharpe_ci95": None if ci is None else [ci.lo, ci.hi],
                                 "test_pnl": {"dates": [str(d.date()) for d in m["ls_returns"].index],
                                              "net": m["ls_returns"].tolist()}}}


def planted_report(expr: str, panels: dict, bt: dict, burn_in: int | None = None) -> dict:
    out = {"expr": expr}
    for world in WORLDS:
        p = panels[world]
        sig = dsl.evaluate(expr, p["full"])
        scored = {"train": tail_panel(p["train"], resolve_burn_in(len(p["train"]["close"]), burn_in)),
                  "valid": p["valid"], "test": p["test"]}
        out[world] = {s_: _pick(evaluate_factor(_split_signal(sig, q), q, **bt)) for s_, q in scored.items()}
    return out


# --------------------------------------------------------------------------- #
# text summary
# --------------------------------------------------------------------------- #
def _f(x, nd=2, w=6):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return " " * (w - 2) + "--"
    return f"{x:{w}.{nd}f}"


def _i(x, w=4):
    return f"{'--' if x is None else int(x):>{w}}"


def summary_rows(results: dict) -> list[dict]:
    rows = []
    pvals = (results.get("null_calibration") or {}).get("p_values") or {}
    for world in WORLDS:
        for arm in ARMS:
            a = results["arms"][world][arm]
            b, i, lib, mt = a["best_train_sharpe_trial"] or {}, a["best_train_ic_trial"] or {}, a["library"], \
                a["multiple_testing_train"] or {}
            ci = lib.get("test_sharpe_ci95") or [None, None]
            nts = lib.get("n_factors_test_significant") or {}
            pv = (pvals.get(world) or {}).get(arm) or {}
            ph, pg = a.get("pbo_holdout") or {}, a.get("pbo_gross_detail") or {}
            rows.append({
                "world": world, "arm": arm, "n_trials": a["n_trials"], "n_eligible": a["n_eligible"],
                "n_signal_duplicates": a["n_signal_duplicates"],
                "n_distinct_signals_up_to_sign": a["n_distinct_signals_up_to_sign"],
                "effective_n_trials": a["deflation"]["effective_n_trials"],
                # best in-sample trial: largest train GROSS Sharpe among eligible trials; one basis throughout
                "best_gross_train": (b.get("train") or {}).get("ls_sharpe_gross"),
                "best_gross_valid": (b.get("valid") or {}).get("ls_sharpe_gross"),
                "best_gross_test": (b.get("test") or {}).get("ls_sharpe_gross"),
                "best_net_train": (b.get("train") or {}).get("ls_sharpe"),
                "best_net_test": (b.get("test") or {}).get("ls_sharpe"),
                "best_train_psr": b.get("train_psr"), "best_train_dsr_emp_var": b.get("train_dsr"),
                "best_train_dsr_null_var": b.get("train_dsr_null_var"),
                "exp_max_sr_luck_emp_var": a["deflation"]["expected_max_sharpe_null"],
                "exp_max_sr_luck_null_var": a["deflation"]["expected_max_sharpe_null_theory_var"],
                "perm_p_best_gross": pv.get("best_gross_sharpe"),
                "perm_p_best_gross_test": pv.get("best_gross_trial_test_gross_sharpe"),
                "best_ic_t_train": (i.get("train") or {}).get("ic_tstat_nw"),
                "best_ic_t_valid": (i.get("valid") or {}).get("ic_tstat_nw"),
                "best_ic_t_test": (i.get("test") or {}).get("ic_tstat_nw"),
                "perm_p_best_ic_t": pv.get("best_ic_tstat"),
                "top_decile_ic_train": a["top_decile_by_train"].get("train_ic"),
                "top_decile_ic_test": a["top_decile_by_train"].get("test_ic"),
                "spearman_train_test_gross": a["cloud_stats"].get("spearman_train_test_gross"),
                "lib_size": lib["size"], "lib_test_sr_gross": lib.get("test_sharpe_gross"),
                "lib_test_sr_net": lib.get("test_sharpe_net"), "lib_test_ci_lo": ci[0], "lib_test_ci_hi": ci[1],
                "lib_test_psr": lib.get("test_psr"), "lib_test_dsr_null_var": lib.get("test_dsr_null_var"),
                "lib_eff_n": lib.get("effective_n_factors"), "lib_test_ic_t": lib.get("test_ic_tstat"),
                "perm_p_lib_test_gross": pv.get("library_test_gross_sharpe"),
                "perm_p_lib_test_net": pv.get("library_test_net_sharpe"),
                "pbo_cscv": a["pbo_train_gross"], "pbo_cscv_prob_oos_loss": pg.get("prob_oos_loss"),
                "pbo_cscv_interpretable": pg.get("interpretable"),
                "pbo_holdout": ph.get("pbo"), "pbo_holdout_rank": ph.get("oos_rank_full"),
                "raw_train": mt.get("n_significant_raw"), "raw_train_effective": mt.get("n_significant_raw_effective"),
                "bh_train": mt.get("n_significant_bh"), "bonf_train": mt.get("n_significant_bonferroni"),
                "perm_p_raw_train": pv.get("n_sig_raw"), "perm_p_bh_train": pv.get("n_sig_bh"),
                "bh_test_lib": nts.get("bh"),
            })
    return rows


def _dist(d: dict | None, nd=2) -> str:
    if not d:
        return "--"
    return f"{d['median']:.{nd}f} [{d['min']:.{nd}f}, {d['max']:.{nd}f}]"


def format_summary(results: dict) -> str:
    m = results["meta"]
    L = [f"=== {m['tag']}: {m['panel']['source']} | {m['panel']['n_days']} days x {m['panel']['n_tickers']} tickers | "
         f"budget {m['config']['budget']} trials/arm | cost {m['config']['cost_bps']} bps | seed {m['config']['seed']} ===",
         "splits: " + ", ".join(f"{k} {v['start']}..{v['end']} ({v['n_days']}d)" for k, v in m["splits"].items()),
         f"train scoring: first {m['burn_in']} train days are warm-up only; every trial is scored on the same "
         f"{m['train_scored_days']} days; formulas needing more than {m['burn_in']} days of history are rejected unscored"]
    if m["panel"].get("fallback"):
        L.append("!!! REAL DATA WAS UNAVAILABLE: this is the SYNTHETIC FALLBACK panel; it says nothing about real markets "
                 f"({m['panel'].get('fallback_reason')})")
    if m["panel"].get("survivorship_bias"):
        L.append("data caveat: " + m["panel"]["survivorship_bias"])
    L.append(f"null world: {m['null_control']}.  LLM proposer in the agentic arm: "
             f"{'ACTIVE' if m.get('llm_in_agentic_arm') else 'inactive (no ANTHROPIC_API_KEY / SDK)'}")
    nc = results.get("null_calibration") or {}
    K = nc.get("n_draws", 0)
    pvals_all = nc.get("p_values") or {}
    L.append(f"null calibration: the random and the adaptive search were re-run on {K} further null draws; "
             "'perm p' = share of null draws at least as extreme as the row's value, (1 + #)/(K + 1)")
    L.append("")
    L.append("A. Best in-sample trial = the ELIGIBLE trial with the largest TRAIN GROSS Sharpe, and what happened to it")
    L.append("   One basis throughout: picked by gross Sharpe, PSR / DSR on its gross returns, V = variance of the gross")
    L.append("   Sharpes of the eligible trials.  PSR = P[true SR > 0], no correction.  DSR deflates for the N counted")
    L.append("   trials with (emp) that V or (null) V = 252 / scored days; 'luck' = the best-of-N Sharpe each predicts")
    L.append("   for skill-less, independent, non-adaptive trials.  perm p needs none of those assumptions.")
    L.append("   perm p: train = best-of-N train Sharpe vs the null draws; test = that trial's test Sharpe vs theirs.")
    L.append("world arm           N  elig | gross SR train  valid   test | net SR train   test | PSR(tr) | "
             "DSR emp-V  luck | DSR null-V  luck | perm p train   test")
    for r in results["summary_table"]:
        L.append(f"{r['world']:5s} {r['arm']:12s} {r['n_trials']:4d} {r['n_eligible']:4d} |         "
                 f"{_f(r['best_gross_train'])} {_f(r['best_gross_valid'])} {_f(r['best_gross_test'])} |       "
                 f"{_f(r['best_net_train'])} {_f(r['best_net_test'])} |  {_f(r['best_train_psr'], 3)} |    "
                 f"{_f(r['best_train_dsr_emp_var'], 3)} {_f(r['exp_max_sr_luck_emp_var'])} |     "
                 f"{_f(r['best_train_dsr_null_var'], 3)} {_f(r['exp_max_sr_luck_null_var'])} |       "
                 f"{_f(r['perm_p_best_gross'], 3)} {_f(r['perm_p_best_gross_test'], 3)}")
    L += ["", "B. Search objective (rank-IC t-stat): best trial and top decile, train -> test",
          "world arm          | best t: train  valid   test  perm p | top-decile mean IC: train    test | "
          "rho(train,test) gross SR"]
    for r in results["summary_table"]:
        L.append(f"{r['world']:5s} {r['arm']:12s} |        {_f(r['best_ic_t_train'])} {_f(r['best_ic_t_valid'])} "
                 f"{_f(r['best_ic_t_test'])}  {_f(r['perm_p_best_ic_t'], 3)} |                  "
                 f"{_f(r['top_decile_ic_train'], 4, 7)} {_f(r['top_decile_ic_test'], 4, 7)} | "
                 f"{_f(r['spearman_train_test_gross'])}")
    L += ["", "C. Selected library on TEST (equal-weight combination)",
          "   k = factors selected (eff = participation ratio of their correlation matrix).  CI = stationary block",
          "   bootstrap of the NET Sharpe; PSR on net returns (honest: test was not searched).  DSR = gross returns, as if",
          "   all N trials had been searched on the test window (null V).  perm p = test Sharpe vs the same",
          "   selection rule on the null draws (agentic: a null draw with an empty library counts as 'not as good').",
          "world arm           k  eff | SR gross    net  [95% CI net]    PSR    DSR   IC t | perm p gross    net"]
    for r in results["summary_table"]:
        L.append(f"{r['world']:5s} {r['arm']:12s} {r['lib_size']:3d} {_f(r.get('lib_eff_n'), 1, 4)} |   "
                 f"{_f(r['lib_test_sr_gross'])} {_f(r['lib_test_sr_net'])} "
                 f" [{_f(r['lib_test_ci_lo'])},{_f(r['lib_test_ci_hi'])}] {_f(r['lib_test_psr'], 3)} "
                 f"{_f(r.get('lib_test_dsr_null_var'), 3)} {_f(r['lib_test_ic_t'])} |       "
                 f"{_f(r['perm_p_lib_test_gross'], 3)} {_f(r['perm_p_lib_test_net'], 3)}")
    L += ["", "D. Overfitting diagnostics and multiple testing on TRAIN",
          "   PBO CSCV = combinatorial cross-validation inside the train window; only interpretable for the random arm",
          "   (marked *: an adaptive search has seen every 'out-of-sample' block).  PBO hold = the train-best trial ranked",
          "   on blocks of the VALIDATION window (rank = its relative rank over the whole window; 0.5 = median).",
          "   'sig' = counted trials with one-sided train IC p <= 5%: raw (eff = independent bets among them) / BH /",
          "   Bonferroni.  dup = rank-identical signals (logged, free, not in N).  distinct = signals up to sign.",
          "world arm          | PBO CSCV  P(loss) | PBO hold  rank | sig raw   eff    BH  Bonf  perm p(raw) | "
          "test sig BH | dup distinct  N_eff"]
    for r in results["summary_table"]:
        star = " " if r.get("pbo_cscv_interpretable") else "*"
        L.append(f"{r['world']:5s} {r['arm']:12s} |   {_f(r['pbo_cscv'])}{star}  {_f(r['pbo_cscv_prob_oos_loss'])} |   "
                 f"{_f(r['pbo_holdout'])} {_f(r['pbo_holdout_rank'])} |    {_i(r['raw_train'])} {_f(r['raw_train_effective'], 1, 5)} "
                 f" {_i(r['bh_train'])}  {_i(r['bonf_train'])}       {_f(r['perm_p_raw_train'], 3)} |        "
                 f"{_i(r['bh_test_lib'])} | {_i(r['n_signal_duplicates'], 3)}     {_i(r['n_distinct_signals_up_to_sign'])} "
                 f"{_f(r['effective_n_trials'], 1, 6)}")
    if K:
        L += ["", f"E. Null calibration: the same search on {K} further null draws, median [min, max]",
              "   (every number in a null row above is ONE draw; these are the distributions it comes from)"]
        lab = {"random": "random search", "adaptive": "adaptive search (evolutionary = agentic sequence)"}
        for seq in SEQUENCES:
            d = nc["sequences"].get(seq) or {}
            if not d:
                continue
            L.append(f"   {lab[seq]}:")
            L.append(f"     best-of-N train gross Sharpe   {_dist(d.get('best_gross_sharpe'))}   95th pct "
                     f"{_f((d.get('best_gross_sharpe') or {}).get('q95')).strip()}   "
                     f"-> on valid {_dist(d.get('best_gross_valid_gross'))}, on test {_dist(d.get('best_gross_test_gross'))}")
            L.append(f"     best train IC t-stat           {_dist(d.get('best_ic_tstat'))}   95th pct "
                     f"{_f((d.get('best_ic_tstat') or {}).get('q95')).strip()}")
            L.append(f"     train-significant trials       raw {_dist(d.get('n_sig_raw'), 0)} | BH {_dist(d.get('n_sig_bh'), 0)} "
                     f"(non-zero in {sum(1 for v in d['n_sig_bh']['values'] if v > 0)} of {d['n_sig_bh']['n']} draws) | "
                     f"Bonferroni {_dist(d.get('n_sig_bonferroni'), 0)} "
                     f"(non-zero in {sum(1 for v in d['n_sig_bonferroni']['values'] if v > 0)} of {d['n_sig_bonferroni']['n']})")
            L.append(f"     variance of gross trial Sharpes {_dist(d.get('var_trial_sharpes_gross'), 3)}   "
                     f"effective N {_dist(d.get('effective_n_trials'), 0)}")
            L.append(f"     PBO CSCV {_dist(d.get('pbo_cscv_gross'))}   P(OOS loss) {_dist(d.get('pbo_cscv_prob_oos_loss'))}")
            e, z = d.get("best_gross_dsr_emp_var") or {}, d.get("best_gross_dsr_null_var") or {}
            L.append(f"     DSR of the best trial: emp-V {_dist(e, 3)} (> 0.95 in "
                     f"{round(e.get('share_dsr_emp_var_gt_0.95', 0) * e.get('n', 0))} of {e.get('n', 0)}) | "
                     f"null-V {_dist(z, 3)} (> 0.95 in {round(z.get('share_dsr_null_var_gt_0.95', 0) * z.get('n', 0))} "
                     f"of {z.get('n', 0)})")
            L.append(f"     naive top-K library on test: gross SR {_dist(d.get('naive_lib_test_gross'))}, "
                     f"net SR {_dist(d.get('naive_lib_test_net'))}")
            if "agentic_lib_size" in d:
                L.append(f"     agentic critic: factors accepted {_dist(d.get('agentic_lib_size'), 0)} (non-empty library in "
                         f"{sum(1 for v in d['agentic_lib_size']['values'] if v > 0)} of {d['agentic_lib_size']['n']} draws); "
                         f"test gross SR of non-empty libraries {_dist(d.get('agentic_lib_test_gross'))}")
            if "textbook_test_gross" in d:
                L.append(f"     12 textbook factors (no search), equal weight: test gross SR {_dist(d.get('textbook_test_gross'))}; "
                         f"factors significant on test (raw) {_dist(d.get('textbook_n_test_sig_raw'), 0)}")
    for world in WORLDS:
        b = results["baselines"][world]
        ew = b["equal_weight_all"]
        ci = ew["test_sharpe_ci95"] or [None, None]
        L += ["", f"F. Textbook factors, no search ({world}): {b['n_test_significant']['raw']} of {len(b['factors'])} "
                  f"significant on test raw, {b['n_test_significant']['bh']} after BH; equal-weight of all: test net SR "
                  f"{_f(ew['test']['ls_sharpe']).strip()} [{_f(ci[0]).strip()}, {_f(ci[1]).strip()}], gross "
                  f"{_f(ew['test']['ls_sharpe_gross']).strip()}"
                  + (f" (perm p vs the same composite on {K} null draws: "
                     f"{_f(((pvals_all.get(world) or {}).get('textbook') or {}).get('equal_weight_test_gross_sharpe'), 3).strip()})"
                     if K else ""),
              "   factor                  | IC t: train  valid   test | net SR: train  valid   test | turnover"]
        for f in b["factors"]:
            L.append(f"   {f['name']:23s} |       {_f(f['train']['ic_tstat_nw'])} {_f(f['valid']['ic_tstat_nw'])} "
                     f"{_f(f['test']['ic_tstat_nw'])} |         {_f(f['train']['ls_sharpe'])} {_f(f['valid']['ls_sharpe'])} "
                     f"{_f(f['test']['ls_sharpe'])} | {_f(f['train']['turnover'])}")
    if results.get("planted"):
        p = results["planted"]
        L += ["", f"G. Planted signal: {p['expr']}"]
        for world in WORLDS:
            L.append(f"   {world:5s} IC t-stat train/valid/test: " + " / ".join(
                _f(p[world][s]["ic_tstat_nw"]).strip() for s in ("train", "valid", "test"))
                + "   net SR: " + " / ".join(_f(p[world][s]["ls_sharpe"]).strip() for s in ("train", "valid", "test"))
                + "   gross SR: " + " / ".join(_f(p[world][s]["ls_sharpe_gross"]).strip() for s in ("train", "valid", "test")))
        for arm in ARMS:
            r = results["arms"]["data"][arm]["planted"] or {}
            L.append(f"   {arm:12s} recovered={r.get('recovered')}  first proxy at trial "
                     f"{r.get('first_proxy_trial_number')}  proxy trials {r.get('n_trials_proxy_abs_corr_ge_0.5')}  "
                     f"library by corr with the planted signal: {r.get('library_n_strong_corr_ge_0.5')} strong (>=0.5), "
                     f"{r.get('library_n_partial_corr_0.1_to_0.5')} partial (0.1-0.5), "
                     f"{r.get('library_n_false_discoveries_corr_lt_0.1')} false (<0.1)")
    L += ["", f"paired arms (evolutionary == agentic trial sequence): "
              + ", ".join(f"{w}={results['meta']['paired_with_evolutionary'][w]}" for w in WORLDS),
          f"runtime {m['runtime_sec']:.0f}s"]
    return "\n".join(L)


# --------------------------------------------------------------------------- #
# figures
# --------------------------------------------------------------------------- #
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
ARM_COLOR = {"random": "#257de0", "evolutionary": "#f47230", "agentic": "#00b894"}  # validated all-pairs
NULL_GRAY = "#8a8a8a"
WORLD_LABEL = {"data": "DATA", "null": "NULL control (returns shuffled across tickers)"}


def _nan(x) -> float:
    return float("nan") if x is None else float(x)


def _style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color("#bdbdbd")
    ax.tick_params(colors=INK2, labelsize=8, length=3)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def make_figures(results: dict, out: Path, tag: str) -> list[str]:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.lines import Line2D
    except Exception as e:  # pragma: no cover
        print(f"[run_experiment] matplotlib unavailable ({e}); skipping figures", file=sys.stderr)
        return []
    plt.rcParams.update({"font.size": 9, "axes.titlesize": 10, "axes.labelcolor": INK2, "text.color": INK,
                         "axes.titlecolor": INK, "figure.dpi": 130, "savefig.bbox": "tight"})
    arms, files = results["arms"], []
    src = results["meta"]["panel"]["source"]
    n_tr = results["meta"].get("train_scored_days") or results["meta"]["splits"]["train"]["n_days"]

    # ---- 1. train vs test gross Sharpe of every trial ------------------------
    allv = np.concatenate([np.asarray(arms[w][a]["cloud"].get(k, []), dtype=float)
                           for w in WORLDS for a in ARMS for k in ("train_gross", "test_gross")] or [np.zeros(1)])
    allv = allv[np.isfinite(allv)]
    lim = max(2.0, float(np.percentile(np.abs(allv), 99.5)) * 1.1) if allv.size else 3.0
    fig, axes = plt.subplots(2, 3, figsize=(11.5, 7.6), sharex=True, sharey=True)
    for i, w in enumerate(WORLDS):
        for j, a in enumerate(ARMS):
            ax, c = axes[i, j], arms[w][a]["cloud"]
            _style(ax)
            ax.axhline(0, color="#bdbdbd", lw=1)
            ax.axvline(0, color="#bdbdbd", lw=1)
            ax.plot([-lim, lim], [-lim, lim], color="#bdbdbd", lw=1, ls=(0, (4, 3)))
            if c:
                x, y = np.clip(np.asarray(c["train_gross"], float), -lim, lim), \
                    np.clip(np.asarray(c["test_gross"], float), -lim, lim)
                inlib = np.asarray(c["in_library"], bool)
                ax.scatter(x[~inlib], y[~inlib], s=13, color=ARM_COLOR[a], alpha=0.45, linewidths=0)
                ax.scatter(x[inlib], y[inlib], s=60, color=ARM_COLOR[a], edgecolors=INK, linewidths=1.3, zorder=3)
                rho = _nan(arms[w][a]["cloud_stats"].get("spearman_train_test_gross"))
                ax.text(0.03, 0.97, f"{len(x)} trials\nrank corr {rho:+.2f}\nlibrary: {int(inlib.sum())}",
                        transform=ax.transAxes, va="top", ha="left", fontsize=8, color=INK2)
            ax.set_xlim(-lim, lim)
            ax.set_ylim(-lim, lim)
            if i == 0:
                ax.set_title(ARM_LABEL[a])
            if i == 1:
                ax.set_xlabel("TRAIN gross Sharpe (annualised)")
            if j == 0:
                ax.set_ylabel(f"{WORLD_LABEL[w].split(' (')[0]}\nTEST gross Sharpe")
    axes[0, 2].text(0.97, 0.03, "dashed line: test = train", transform=axes[0, 2].transAxes, ha="right",
                    va="bottom", fontsize=8, color=INK2)
    fig.legend(handles=[Line2D([], [], marker="o", ls="", color="#9a9a9a", alpha=0.6, markersize=5, label="one trial"),
                        Line2D([], [], marker="o", ls="", markerfacecolor="#9a9a9a", markeredgecolor=INK,
                               markersize=8, label="selected into the library (ringed)")],
               loc="lower center", ncol=2, frameon=False, fontsize=8, bbox_to_anchor=(0.5, -0.01))
    fig.suptitle(f"Does a trial's in-sample Sharpe predict its out-of-sample Sharpe?  ({src}; top row data, "
                 f"bottom row null control)", fontsize=11, y=0.98)
    fig.tight_layout(rect=(0, 0.03, 1, 0.96))
    p = out / f"{tag}_train_vs_test.png"
    fig.savefig(p)
    plt.close(fig)
    files.append(str(p))

    # ---- 2. cumulative test P&L of the selected libraries ----------------------
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.9), sharey=True)
    for i, w in enumerate(WORLDS):
        ax = axes[i]
        _style(ax)
        ax.axhline(0, color="#bdbdbd", lw=1)
        ends = []
        base = results["baselines"][w]["equal_weight_all"]
        d = pd.to_datetime(base["test_pnl"]["dates"])
        yb = np.cumsum(base["test_pnl"]["net"]) * 100
        ax.plot(d, yb, color=NULL_GRAY, lw=1.4, ls=(0, (4, 3)),
                label=f"12 textbook factors, no search (SR {_nan(base['test']['ls_sharpe']):+.2f})")
        for a in ARMS:
            pn, lib = arms[w][a]["test_pnl"], arms[w][a]["library"]
            if pn is None:
                ax.plot([], [], color=ARM_COLOR[a], lw=2, label=f"{ARM_LABEL[a]}: empty library (no position)")
                continue
            y = np.cumsum(pn["net"]) * 100
            ax.plot(pd.to_datetime(pn["dates"]), y, color=ARM_COLOR[a], lw=2,
                    label=f"{ARM_LABEL[a]}: {lib['size']} factor{'s' if lib['size'] != 1 else ''} "
                          f"(SR {_nan(lib['test_sharpe_net']):+.2f})")
            ends.append((y[-1], a, pd.to_datetime(pn["dates"])[-1]))
        gap = 0.045 * (ax.get_ylim()[1] - ax.get_ylim()[0])      # keep end labels from overprinting
        ylab = None
        for yv, a, xd in sorted(ends):
            ylab = yv if ylab is None else max(yv, ylab + gap)
            ax.annotate(a, (xd, yv), xytext=(xd + pd.Timedelta(days=4), ylab), textcoords="data", va="center",
                        fontsize=8, color=INK)
        ax.set_title(WORLD_LABEL[w])
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=2, frameon=False, fontsize=8)
        ax.margins(x=0.12)
        ax.tick_params(axis="x", rotation=20)
        if i == 0:
            ax.set_ylabel("cumulative net long-short return on TEST, %\n(sum of daily returns)")
    fig.suptitle(f"Held-out test P&L of each arm's selected library, net of {results['meta']['config']['cost_bps']:g} "
                 f"bps costs  ({src})", fontsize=11, y=1.0)
    fig.tight_layout()
    p = out / f"{tag}_test_pnl.png"
    fig.savefig(p)
    plt.close(fig)
    files.append(str(p))

    # ---- 3. distribution of trial Sharpes: data vs null ------------------------
    fig, axes = plt.subplots(1, 3, figsize=(11.5, 3.9), sharex=True, sharey=True)
    tr = np.concatenate([np.asarray(arms[w][a]["cloud"].get("train_gross", []), dtype=float)
                         for w in WORLDS for a in ARMS] or [np.zeros(1)])
    tr = tr[np.isfinite(tr)]
    seqs = (results.get("null_calibration") or {}).get("sequences") or {}
    draw_max = [v for q in seqs.values() for v in ((q.get("best_gross_sharpe") or {}).get("values") or [])]
    # the axis must contain every best-of-N marker (null draws included); only the far LEFT tail is clipped
    top = max([float(tr.max())] + draw_max) if tr.size else 3.0 / 1.08
    hi = max(2.0, top * 1.08)
    bins = np.linspace(-hi, hi, 33)
    for j, a in enumerate(ARMS):
        ax = axes[j]
        _style(ax)
        xd = np.asarray(arms["data"][a]["cloud"].get("train_gross", []), float)
        xn = np.asarray(arms["null"][a]["cloud"].get("train_gross", []), float)
        xd, xn = xd[np.isfinite(xd)], xn[np.isfinite(xn)]
        ax.hist(np.clip(xd, -hi, hi), bins=bins, color=ARM_COLOR[a], alpha=0.6)
        ax.hist(np.clip(xn, -hi, hi), bins=bins, histtype="step", color=INK, lw=1.6)
        g = np.linspace(-hi, hi, 200)
        sd = math.sqrt(252.0 / n_tr)
        ax.plot(g, len(xn) * (bins[1] - bins[0]) * np.exp(-0.5 * (g / sd) ** 2) / (sd * math.sqrt(2 * math.pi)),
                color=NULL_GRAY, lw=1.2, ls=(0, (4, 3)))
        for arr, col, ls, nm in ((xd, ARM_COLOR[a], "-", "data"), (xn, INK, (0, (2, 2)), "null")):
            if len(arr):
                ax.axvline(float(np.max(arr)), color=col, lw=1.5, ls=ls)
        draws = ((seqs.get(SEQ_OF_ARM[a]) or {}).get("best_gross_sharpe") or {}).get("values") or []
        if draws:                                   # best-of-N of every further null draw, as a rug under the axis
            ax.plot(draws, np.zeros(len(draws)), "|", color=INK, markersize=11, markeredgewidth=1.2,
                    clip_on=False, zorder=4)
        if len(xd) and len(xn):
            txt = f"{len(xd)} / {len(xn)} trials\nbest of N\ndata {np.max(xd):+.2f}\nnull {np.max(xn):+.2f}"
            if draws:
                pv = (1 + sum(1 for v in draws if v >= np.max(xd))) / (len(draws) + 1)
                txt += f"\n{len(draws)} null draws:\nmedian {np.median(draws):+.2f}\nperm p {pv:.2f}"
            ax.text(0.03, 0.97, txt, transform=ax.transAxes, va="top", ha="left", fontsize=8, color=INK2)
        ax.set_title(ARM_LABEL[a])
        ax.set_xlabel("TRAIN gross Sharpe of an eligible trial (annualised)")
        if j == 0:
            ax.set_ylabel("number of trials")
    from matplotlib.patches import Patch
    fig.legend(handles=[Patch(facecolor="#9a9a9a", alpha=0.6, label="data (filled, in the arm's colour)"),
                        Patch(facecolor="none", edgecolor=INK, linewidth=1.6, label="null control (outline)"),
                        Line2D([], [], color=NULL_GRAY, lw=1.2, ls=(0, (4, 3)), label="theory, zero skill: N(0, 252/T)"),
                        Line2D([], [], color=INK2, lw=1.5, label="best of N: data (solid)"),
                        Line2D([], [], color=INK, lw=1.5, ls=(0, (2, 2)), label="best of N: null (dotted)"),
                        Line2D([], [], color=INK, marker="|", ls="", markersize=9, markeredgewidth=1.2,
                               label="best of N in each further null draw")],
               loc="lower center", ncol=3, frameon=False, fontsize=8, bbox_to_anchor=(0.5, -0.1))
    fig.suptitle(f"In-sample Sharpe of every trial: data vs the no-signal control  ({src})", fontsize=11, y=1.0)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    p = out / f"{tag}_null_vs_real.png"
    fig.savefig(p)
    plt.close(fig)
    files.append(str(p))
    return files


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("--source", choices=("auto", "synthetic", "real"), default="auto")
    ap.add_argument("--budget", type=int, default=300, help="trials per arm (same for every arm and world)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default=str(ROOT / "results"), help="output directory")
    ap.add_argument("--tag", default=None, help="file prefix (default: <source>_seed<seed>)")
    ap.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1),
                    help="worker processes for the six independent (world, arm) loops; more workers than "
                         "cores is slower (measured), results do not depend on it")
    ap.add_argument("--train-frac", type=float, default=0.50)
    ap.add_argument("--valid-frac", type=float, default=0.25)
    ap.add_argument("--cost-bps", type=float, default=5.0)
    ap.add_argument("--horizon", type=int, default=1)
    ap.add_argument("--delay", type=int, default=1)
    ap.add_argument("--n-quantiles", type=int, default=5)
    ap.add_argument("--round-size", type=int, default=20)
    ap.add_argument("--max-depth", type=int, default=3)
    ap.add_argument("--max-complexity", type=int, default=25)
    ap.add_argument("--min-coverage", type=float, default=0.5)
    ap.add_argument("--min-tstat", type=float, default=2.0, help="critic: train rank-IC t-stat")
    ap.add_argument("--min-valid-tstat", type=float, default=1.0, help="critic: validation rank-IC t-stat")
    ap.add_argument("--max-corr", type=float, default=0.7, help="critic: |rank corr| with library members")
    ap.add_argument("--top-k", type=int, default=5, help="naive arms: library = top-K trials by train t-stat")
    ap.add_argument("--n-boot", type=int, default=1000)
    ap.add_argument("--pbo-splits", type=int, default=10)
    ap.add_argument("--null-draws", type=int, default=20,
                    help="further permutation-null draws on which the random and the adaptive search are re-run "
                         "(calibrates best-of-N, discovery counts and PBO; 0 = skip)")
    ap.add_argument("--burn-in", type=int, default=None,
                    help="train rows used as warm-up only (default: 252, at most half the train panel)")
    ap.add_argument("--llm", choices=("auto", "off"), default="auto", help="LLMProposer in the agentic arm")
    ap.add_argument("--n-assets", type=int, default=200, help="synthetic only")
    ap.add_argument("--n-days", type=int, default=2500, help="synthetic only")
    ap.add_argument("--planted-ic", type=float, default=0.03, help="synthetic only")
    ap.add_argument("--no-plots", action="store_true")
    ap.add_argument("--replot", default=None, metavar="RESULTS_JSON",
                    help="only redraw the figures from an existing results file (no computation)")
    return ap.parse_args(argv)


def main(argv=None) -> dict:
    args = parse_args(argv)
    t_start = time.time()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.replot:
        results = json.loads(Path(args.replot).read_text())
        files = make_figures(results, out, results["meta"]["tag"])
        print(f"[run_experiment] redrew {len(files)} figure(s) from {args.replot}")
        return results

    if args.source == "real":
        panel = D.load_panel("real")
    else:  # 'auto' falls back to synthetic, loudly, when the real file cannot be had
        panel = D.load_panel(args.source, seed=args.seed, n_assets=args.n_assets, n_days=args.n_days,
                             planted_ic=args.planted_ic)
    synthetic = bool(panel.meta.get("synthetic"))
    tag = args.tag or f"{'synthetic' if synthetic else 'real'}_seed{args.seed}"
    planted = panel.meta.get("planted") if synthetic else None
    null = make_null_panel(panel, seed=args.seed + NULL_SEED_OFFSET)

    cut1, cut2 = args.train_frac, args.train_frac + args.valid_frac
    panels = {}
    for world, p in (("data", panel), ("null", null)):
        tr, va, te = D.split_panel(p, cut1, cut2)
        panels[world] = {"full": p, "train": tr, "valid": va, "test": te}
    bt = dict(horizon=args.horizon, n_quantiles=args.n_quantiles, cost_bps=args.cost_bps, delay=args.delay)
    n_train = int(len(panels["data"]["train"]["close"]))
    burn_in = resolve_burn_in(n_train, args.burn_in)
    cfg = dict(vars(args))
    cfg.update({"out": str(out), "tag": tag, "use_llm": args.llm == "auto", "burn_in": burn_in,
                "planted_expr": None if planted is None else planted["expr"]})
    _STATE.update({"panels": panels, "cfg": cfg, "panel": panel})

    print(f"[run_experiment] {tag}: {panel!r}; splits train/valid/test = "
          + "/".join(str(len(panels['data'][s]['close'])) for s in ("train", "valid", "test"))
          + f" days (train: {burn_in} warm-up + {n_train - burn_in} scored); {len(ARMS)} arms x {len(WORLDS)} worlds "
          + f"x {args.budget} trials + {args.null_draws} null draws x {len(SEQUENCES)} searches on {args.jobs} process(es)",
          flush=True)
    jobs = [(w, a) for w in WORLDS for a in ARMS]
    null_jobs = [("null_draw", k, seq) for k in range(max(args.null_draws, 0)) for seq in SEQUENCES]

    def _baselines():
        return {w: evaluate_baselines(panels[w]["train"], panels[w]["valid"], panels[w]["test"], panels[w]["full"],
                                      bt, n_boot=args.n_boot, seed=args.seed, burn_in=burn_in) for w in WORLDS}

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        if args.jobs > 1 and "fork" not in multiprocessing.get_all_start_methods():
            print("[run_experiment] no fork start method on this platform; running the arms serially", file=sys.stderr)
            args.jobs = 1
        if args.jobs > 1:
            ctx = multiprocessing.get_context("fork")   # workers inherit the panels; nothing is pickled
            with ProcessPoolExecutor(max_workers=args.jobs, mp_context=ctx) as ex:
                futs = [ex.submit(_job, j) for j in jobs]
                nfuts = [ex.submit(_job, j) for j in null_jobs]
                baselines = _baselines()
                arm_results = [f.result() for f in futs]
                null_draws = []
                for i, f in enumerate(nfuts):
                    null_draws.append(f.result())
                    if (i + 1) % 10 == 0:
                        print(f"[run_experiment]   null draws: {i + 1}/{len(nfuts)} searches done "
                              f"({time.time() - t_start:.0f}s)", flush=True)
        else:
            baselines = _baselines()
            arm_results = [_job(j) for j in jobs]
            null_draws = [_job(j) for j in null_jobs]

    arms: dict = {w: {} for w in WORLDS}
    for (w, a), r in zip(jobs, arm_results):
        arms[w][a] = r
        print(f"[run_experiment]   {w:4s} {a:12s} {r['n_trials']} trials, library {r['library']['size']}, "
              f"loop {r['elapsed_loop_sec']}s + test session {r['elapsed_test_session_sec']}s", flush=True)

    meta_panel = {k: v for k, v in panel.meta.items() if k not in ("suspect_returns", "planted")}
    meta_panel.setdefault("n_days", int(len(panel["close"])))
    meta_panel["n_tickers"] = int(panel["close"].shape[1])
    results = {
        "meta": {
            "tag": tag, "argv": list(sys.argv[1:] if argv is None else argv), "panel": meta_panel,
            "n_suspect_returns": len(panel.meta.get("suspect_returns", []) or []),
            "splits": {s: {"start": str(panels["data"][s]["close"].index[0].date()),
                           "end": str(panels["data"][s]["close"].index[-1].date()),
                           "n_days": int(len(panels["data"][s]["close"]))} for s in ("train", "valid", "test")},
            "config": {k: v for k, v in cfg.items() if k not in ("out",)},
            "burn_in": burn_in, "train_scored_days": n_train - burn_in,
            "search_space": {"scale_free_only": True, "max_lookback": burn_in,
                             "signal_duplicates": "logged as duplicate_signal, not counted, no budget"},
            "null_control": null.meta.get("null_method"),
            "null_seed": args.seed + NULL_SEED_OFFSET, "n_null_draws": max(args.null_draws, 0),
            "paired_with_evolutionary": {w: arms[w]["evolutionary"]["trial_exprs_digest"]
                                         == arms[w]["agentic"]["trial_exprs_digest"] for w in WORLDS},
            "llm_in_agentic_arm": any("llm" in arms[w]["agentic"]["proposers"] for w in WORLDS),
            "versions": {"python": sys.version.split()[0], "numpy": np.__version__, "pandas": pd.__version__},
        },
        "baselines": baselines,
        "arms": arms,
        "planted": None if planted is None else {**planted_report(planted["expr"], panels, bt, burn_in),
                                                 "info": planted},
    }
    results["null_calibration"] = {**summarise_null_draws(null_draws, arms, baselines), "draws": null_draws}
    results["summary_table"] = summary_rows(results)
    results["meta"]["runtime_sec"] = round(time.time() - t_start, 1)
    text = format_summary(results)
    print("\n" + text, flush=True)
    files = [] if args.no_plots else make_figures(_jsonable(results), out, tag)
    results["meta"]["figures"] = files
    results["meta"]["runtime_sec"] = round(time.time() - t_start, 1)
    (out / f"{tag}_results.json").write_text(json.dumps(_jsonable(results), indent=1, allow_nan=False))
    (out / f"{tag}_summary.txt").write_text(text + "\n")
    print(f"\n[run_experiment] wrote {out / (tag + '_results.json')} and {len(files)} figure(s) in "
          f"{time.time() - t_start:.0f}s", flush=True)
    return results


if __name__ == "__main__":
    main()
