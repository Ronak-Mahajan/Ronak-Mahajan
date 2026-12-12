#!/usr/bin/env python3
"""How much "alpha" from automated factor search survives an honest test?

    python experiments/run_experiment.py --source auto --budget 300 --seed 0 --out results

Design (one run = one panel, two "worlds", three arms)
------------------------------------------------------
Panel     real S&P 500 daily OHLCV, or a synthetic panel with ONE planted signal.
Split     chronological train / valid / test (default 50 / 25 / 25 %).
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
          The evolutionary proposer only reads TRAIN metrics, so with the same
          seed the "evolutionary" and "agentic" arms see the identical trial
          sequence (verified and reported as paired_with_evolutionary): the only
          difference between them is the gate.
Selection random / evolutionary: naive = top-K trials by TRAIN rank-IC t-stat
          (no redundancy check, no validation).  agentic: the critic (train
          t-stat, correlation with the library, validation t-stat).
Test      read in ONE session per arm, after the search has stopped and the
          selection is frozen and logged in the ledger.  That session produces
          (a) final_evaluation of the frozen library (guarded: a second call on
          the same ledger raises) and (b) valid/test diagnostics of every trial
          for the train-vs-test scatter.  Nothing computed there feeds back.

Deflation reported for the best in-sample trial uses N = the ledger's trial
count and two variances: the cross-trial variance of trial Sharpes (the literal
Bailey & Lopez de Prado input, inflated when some trials carry real signal) and
the zero-skill sampling variance 252 / days.  Both are in the output.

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
from aqr.backtest import evaluate_factor  # noqa: E402

ARMS = ("random", "evolutionary", "agentic")
WORLDS = ("data", "null")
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
    """Arms without a critic: every parsable proposal within the complexity
    limit is backtested on TRAIN and logged, and the loop accepts nothing.
    The naive selection is made afterwards, from the ledger, on train only."""

    def __init__(self, max_complexity: int = 25, min_coverage: float = 0.5):
        super().__init__(max_complexity=max_complexity, min_coverage=min_coverage, max_corr=1.0,
                         min_tstat=0.0, min_valid_tstat=None)

    def config(self) -> dict:
        return {"gate": "none (naive post-hoc selection by train)", "max_complexity": self.max_complexity,
                "min_coverage": self.min_coverage}

    def check_train(self, signal, metrics_train, library=None) -> Verdict:
        cov = metric(metrics_train, "coverage")
        if not math.isfinite(cov) or cov < self.min_coverage:
            return Verdict(False, "coverage", f"coverage {cov:.2f} < {self.min_coverage:.2f}")
        return Verdict(False, "ungated", "backtested on train; this arm has no critic")


def _bt_series(signal, panel, **kw):
    """evaluate_factor that also returns the gross return series (for gross PBO)."""
    return evaluate_factor(signal, panel, return_series=True, **kw)


class _Recorder:
    """evaluate_factor wrapper that remembers each call's full result."""

    def __init__(self):
        self.calls: list = []

    def __call__(self, signal, panel, **kw):
        m = evaluate_factor(signal, panel, return_series=True, **kw)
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


def _eligible(t, min_coverage: float) -> bool:
    return (t.evaluated and not t.is_duplicate and t.canonical is not None
            and t.train("coverage", 0.0) >= min_coverage
            and math.isfinite(t.train("ls_sharpe")) and math.isfinite(t.train("ic_tstat_nw")))


def _split_signal(sig: pd.DataFrame, panel) -> pd.DataFrame:
    return sig.loc[panel["close"].index]


# --------------------------------------------------------------------------- #
# one arm
# --------------------------------------------------------------------------- #
def run_arm(arm: str, world: str, train, valid, test, full, cfg: dict, ledger_path=None,
            planted_expr: str | None = None) -> dict:
    """Run one search arm on (train, valid); then open the test set once."""
    t0 = time.time()
    seed = int(cfg["seed"])
    bt = dict(horizon=cfg["horizon"], n_quantiles=cfg["n_quantiles"], cost_bps=cfg["cost_bps"], delay=cfg["delay"])
    gate = dict(max_complexity=cfg["max_complexity"], min_coverage=cfg["min_coverage"])
    if arm == "random":
        proposers, critic = [RandomGrammarProposer(seed=seed + 1, max_depth=cfg["max_depth"])], NoGateCritic(**gate)
    elif arm == "evolutionary":
        proposers, critic = [EvolutionaryProposer(seed=seed + 2, max_depth=cfg["max_depth"])], NoGateCritic(**gate)
    elif arm == "agentic":
        critic = Critic(max_corr=cfg["max_corr"], min_tstat=cfg["min_tstat"],
                        min_valid_tstat=cfg["min_valid_tstat"], **gate)
        proposers = [EvolutionaryProposer(seed=seed + 2, max_depth=cfg["max_depth"])]
        if cfg.get("use_llm"):
            llm = LLMProposer(critic_config=critic.config())
            if llm.available:
                proposers.insert(0, llm)
    else:
        raise ValueError(f"unknown arm {arm!r}")

    # ---------------- search: sees TRAIN and VALID only ----------------------
    ledger = TrialLedger(ledger_path, mode="fresh")
    loop = ResearchLoop(train, valid, proposers, critic=critic, budget=cfg["budget"], seed=seed, ledger=ledger,
                        round_size=cfg["round_size"], evaluate_factor=_bt_series, **bt)
    res = loop.run()
    t_loop = time.time() - t0

    elig = [t for t in ledger.trials if _eligible(t, cfg["min_coverage"])]
    n_trials = max(int(ledger.n_trials), 1)
    n_train = int(len(train["close"]))
    var_gross = ledger.sharpe_variance("train", "ls_sharpe_gross")
    var_net = ledger.sharpe_variance("train", "ls_sharpe")
    V = var_gross if math.isfinite(var_gross) else var_net
    # Two candidates for V in the deflated Sharpe ratio (both reported):
    #   V      = cross-trial variance of the trial Sharpes: the literal Bailey & Lopez de Prado input.  It is
    #            inflated when some trials carry real signal (a mixture), which then deflates that signal away.
    #   V_null = sampling variance of the Sharpe of a ZERO-skill strategy, 252 / n_days, averaged over the
    #            scored trials.  Valid under H0 whatever the trials' correlation; N is still the ledger count.
    nd = [t.train("n_days") for t in elig if t.train("n_days", 0.0) > 1]
    V_null = float(np.mean([252.0 / x for x in nd])) if nd else 252.0 / max(n_train, 2)

    # ---------------- selection: frozen BEFORE any test access ---------------
    if arm == "agentic":
        library, selection = res.library, "critic: train t-stat, |corr| with library, validation t-stat"
    else:
        library = FactorLibrary()
        top = sorted(elig, key=lambda t: -t.train("ic_tstat_nw"))[: cfg["top_k"]]
        for t in top:
            library.add(t.canonical, dsl.evaluate(t.canonical, train), t.metrics_train, None,
                        proposer=t.proposer, round=t.round, trial_id=t.trial_id)
        selection = f"naive: top-{cfg['top_k']} trials by train rank-IC t-stat (no redundancy or validation check)"
    best_sr = max(elig, key=lambda t: t.train("ls_sharpe")) if elig else None
    best_ic = max(elig, key=lambda t: t.train("ic_tstat_nw")) if elig else None
    lib_ids = {f.trial_id for f in library}
    ledger.log_event("selection_frozen", arm=arm, world=world, rule=selection, library=library.exprs,
                     best_train_sharpe_trial=None if best_sr is None else best_sr.trial_id,
                     best_train_ic_trial=None if best_ic is None else best_ic.trial_id)

    # ---------------- the single test session --------------------------------
    t1 = time.time()
    ledger.log_event("test_session_start", arm=arm, world=world, n_trials_scored=len(elig),
                     note="valid/test diagnostics of every eligible trial + final_evaluation; no feedback")
    keep = {t.trial_id for t in (best_sr, best_ic) if t is not None} | lib_ids
    planted_train = None
    if planted_expr:
        planted_train = _split_signal(dsl.evaluate(planted_expr, full), train)
    rows, kept = [], {}
    for t in elig:
        sig = dsl.evaluate(t.canonical, full)       # causal: equals the loop's train / warm-up signals
        mv = evaluate_factor(_split_signal(sig, valid), valid, **bt)
        mt = evaluate_factor(_split_signal(sig, test), test, **bt)
        row = {"trial_id": t.trial_id, "expr": t.canonical, "round": t.round, "complexity": t.complexity,
               "turnover": t.train("turnover"), "in_library": t.trial_id in lib_ids}
        for split, m in (("train", t.metrics_train), ("valid", mv), ("test", mt)):
            row[f"{split}_net"] = metric(m, "ls_sharpe")
            row[f"{split}_gross"] = metric(m, "ls_sharpe_gross")
            row[f"{split}_ic"] = metric(m, "rank_ic_mean")
            row[f"{split}_t"] = metric(m, "ic_tstat_nw")
        if planted_train is not None:
            row["corr_planted"] = signal_correlation(_split_signal(sig, train), planted_train)
        if t.trial_id in keep:
            kept[t.trial_id] = {"valid": mv, "test": mt}
        rows.append(row)
    cloud = pd.DataFrame(rows)

    for f in library:                               # naive arms: fill in the validation column (report only)
        if f.metrics_valid is None and f.trial_id in kept:
            f.metrics_valid = dict(kept[f.trial_id]["valid"])
    rec = _Recorder()
    report = final_evaluation(library, test, ledger, panel_train=train, panel_valid=valid, loop_result=res,
                              method="equal", n_boot=cfg["n_boot"], seed=seed, evaluate_factor=rec, **bt)
    comb_test = None
    for pid, m in rec.calls:                        # last call on the test panel = the combined library
        if pid == id(test):
            comb_test = m

    # ---------------- numbers --------------------------------------------------
    def trial_block(t, with_deflation: bool) -> dict | None:
        if t is None:
            return None
        k = kept.get(t.trial_id, {})
        out = {"expr": t.canonical, "trial_id": t.trial_id, "complexity": t.complexity,
               "in_library": t.trial_id in lib_ids,
               "train": _pick(t.metrics_train), "valid": _pick(k.get("valid")), "test": _pick(k.get("test"))}
        if with_deflation:
            r = t.metrics_train.get("ls_returns")
            r = r.dropna() if isinstance(r, pd.Series) else pd.Series(dtype=float)
            if len(r) > 2:
                out["train_psr"] = S.probabilistic_sharpe(r, 0.0)
                out["train_dsr"] = S.deflated_sharpe(r, n_trials, V)
                out["train_dsr_null_var"] = S.deflated_sharpe(r, n_trials, V_null)
            rt = (k.get("test") or {}).get("ls_returns")
            if isinstance(rt, pd.Series) and len(rt) >= 20 and cfg["n_boot"]:
                ci = S.stationary_block_bootstrap_ci(rt, S.sharpe, n_boot=cfg["n_boot"], seed=seed)
                out["test_sharpe_ci95"] = [ci.lo, ci.hi]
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

    gross = {t.trial_id: t.metrics_train["ls_returns_gross"] for t in ledger.trials
             if t.evaluated and isinstance(t.metrics_train.get("ls_returns_gross"), pd.Series)
             and len(t.metrics_train["ls_returns_gross"])}
    pbo_gross = S.pbo_cscv(pd.DataFrame(gross), n_splits=cfg["pbo_splits"]) if len(gross) >= 2 else None

    comb = report.get("combined") or {}
    ct = comb.get("test") or {}
    corr = library.correlation_matrix().to_numpy() if len(library) >= 2 else None
    rt_lib = None if comb_test is None else comb_test["ls_returns"].dropna()
    n_test_ret = 0 if rt_lib is None else int(len(rt_lib))
    lib = {
        "selection": selection, "size": len(library), "exprs": library.exprs,
        "mean_abs_pairwise_corr": (float(np.nanmean(np.abs(corr[np.triu_indices(len(library), 1)])))
                                   if corr is not None else None),
        # participation ratio of the signal-correlation matrix: k for k unrelated factors, 1 for k clones
        "effective_n_factors": (float(len(library) ** 2 / np.nansum(np.nan_to_num(corr) ** 2))
                                if corr is not None else float(len(library))),
        # "as if all N trials had been searched on the test window itself", zero-skill variance 252 / T_test
        "test_dsr_null_var": (S.deflated_sharpe(rt_lib, n_trials, 252.0 / n_test_ret) if n_test_ret > 2 else None),
        "test_sharpe_net": ct.get("sharpe"), "test_sharpe_gross": ct.get("ls_sharpe_gross"),
        "test_sharpe_ci95": ct.get("sharpe_ci95"), "test_psr": ct.get("psr"),
        "test_dsr_conservative": ct.get("dsr"), "test_rank_ic": ct.get("rank_ic_mean"),
        "test_ic_tstat": ct.get("ic_tstat_nw"), "test_turnover": ct.get("turnover"),
        "test_boot_p_sharpe_le_0": ct.get("boot_p_sharpe_le_0"),
        "train_sharpe_net": (comb.get("train") or {}).get("sharpe"),
        "train_dsr": (comb.get("train") or {}).get("dsr"),
        "valid_sharpe_net": (comb.get("valid") or {}).get("sharpe"),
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
    return {
        "arm": arm, "world": world,
        "proposers": [getattr(p, "name", type(p).__name__) for p in proposers],
        "critic": critic.config(),
        "n_trials": int(ledger.n_trials), "n_records": int(ledger.n_records),
        "n_evaluated": int(ledger.n_evaluated), "n_eligible": len(elig),
        "n_valid_looks_in_loop": int(ledger.n_valid_looks),
        "stage_counts": summ["by_stage"], "stopped": res.stopped,
        "trial_exprs_digest": hashlib.sha1("\n".join(t.canonical or t.expr for t in ledger.trials)
                                           .encode()).hexdigest()[:16],
        "elapsed_loop_sec": round(t_loop, 1), "elapsed_test_session_sec": round(time.time() - t1, 1),
        "deflation": {"n_trials": n_trials, "var_trial_sharpes_gross": var_gross, "var_trial_sharpes_net": var_net,
                      "var_null_theory": V_null, "expected_max_sharpe_null": S.expected_max_sharpe(n_trials, V),
                      "expected_max_sharpe_null_theory_var": S.expected_max_sharpe(n_trials, V_null),
                      "effective_n_trials": report.get("effective_n_trials")},
        "best_train_sharpe_trial": trial_block(best_sr, True),
        "best_train_ic_trial": trial_block(best_ic, False),
        "top_decile_by_train": top_decile,
        "cloud_stats": cloud_stats,
        "pbo_train_net": res.pbo_train,
        "pbo_train_gross": None if pbo_gross is None else float(pbo_gross),
        "pbo_gross_detail": None if pbo_gross is None else {
            "n_combinations": pbo_gross.n_combinations, "n_strategies": pbo_gross.n_strategies,
            "prob_oos_loss": pbo_gross.prob_oos_loss, "is_oos_slope": pbo_gross.is_oos_slope},
        "multiple_testing_train": report.get("multiple_testing_train"),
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
    world, arm = job
    warnings.simplefilter("ignore", RuntimeWarning)
    p, cfg = _STATE["panels"][world], _STATE["cfg"]
    path = Path(cfg["out"]) / "ledgers" / f"{cfg['tag']}_{world}_{arm}.jsonl"
    return run_arm(arm, world, p["train"], p["valid"], p["test"], p["full"], cfg, ledger_path=path,
                   planted_expr=cfg.get("planted_expr"))


# --------------------------------------------------------------------------- #
# baselines (no search): the textbook factors
# --------------------------------------------------------------------------- #
def evaluate_baselines(train, valid, test, full, bt: dict, alpha: float = 0.05, n_boot: int = 500,
                       seed: int = 0) -> dict:
    rows, test_sigs = [], {}
    for name, (expr, why) in CLASSIC_FACTORS.items():
        sig = dsl.evaluate(expr, full)
        row = {"name": name, "expr": expr, "rationale": why}
        for split, p in (("train", train), ("valid", valid), ("test", test)):
            row[split] = _pick(evaluate_factor(_split_signal(sig, p), p, **bt))
        test_sigs[expr] = _split_signal(sig, test)
        rows.append(row)
    t = np.array([r["test"]["ic_tstat_nw"] for r in rows], dtype=float)
    pv = S.tstat_to_pvalue(t, two_sided=False)
    bh, bonf = S.benjamini_hochberg(pv, alpha), S.bonferroni(pv, alpha)
    for r, p, a, b in zip(rows, pv, bh, bonf):
        r["test_pvalue_one_sided"] = float(p)
        r["test_significant_bh"], r["test_significant_bonferroni"] = bool(a), bool(b)
    w = {e: 1.0 / len(test_sigs) for e in test_sigs}
    m = evaluate_factor(FactorLibrary.combine_signals(test_sigs, w), test, return_series=True, **bt)
    ci = S.stationary_block_bootstrap_ci(m["ls_returns"], S.sharpe, n_boot=n_boot, seed=seed) if n_boot else None
    return {"factors": rows,
            "n_test_significant": {"raw": int(np.sum(pv <= alpha)), "bh": int(bh.sum()), "bonferroni": int(bonf.sum())},
            "equal_weight_all": {"test": _pick(m), "test_sharpe_ci95": None if ci is None else [ci.lo, ci.hi],
                                 "test_pnl": {"dates": [str(d.date()) for d in m["ls_returns"].index],
                                              "net": m["ls_returns"].tolist()}}}


def planted_report(expr: str, panels: dict, bt: dict) -> dict:
    out = {"expr": expr}
    for world in WORLDS:
        p = panels[world]
        sig = dsl.evaluate(expr, p["full"])
        out[world] = {s: _pick(evaluate_factor(_split_signal(sig, p[s]), p[s], **bt))
                      for s in ("train", "valid", "test")}
    return out


# --------------------------------------------------------------------------- #
# text summary
# --------------------------------------------------------------------------- #
def _f(x, nd=2, w=6):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return " " * (w - 2) + "--"
    return f"{x:{w}.{nd}f}"


def summary_rows(results: dict) -> list[dict]:
    rows = []
    for world in WORLDS:
        for arm in ARMS:
            a = results["arms"][world][arm]
            b, i, lib, mt = a["best_train_sharpe_trial"] or {}, a["best_train_ic_trial"] or {}, a["library"], \
                a["multiple_testing_train"] or {}
            ci = lib.get("test_sharpe_ci95") or [None, None]
            nts = lib.get("n_factors_test_significant") or {}
            rows.append({
                "world": world, "arm": arm, "n_trials": a["n_trials"],
                "best_sr_train": (b.get("train") or {}).get("ls_sharpe"),
                "best_sr_valid": (b.get("valid") or {}).get("ls_sharpe"),
                "best_sr_test": (b.get("test") or {}).get("ls_sharpe"),
                "best_sr_train_psr": b.get("train_psr"), "best_sr_train_dsr": b.get("train_dsr"),
                "best_sr_train_dsr_null_var": b.get("train_dsr_null_var"),
                "exp_max_sr_luck": a["deflation"]["expected_max_sharpe_null"],
                "exp_max_sr_luck_null_var": a["deflation"]["expected_max_sharpe_null_theory_var"],
                "best_ic_t_train": (i.get("train") or {}).get("ic_tstat_nw"),
                "best_ic_t_valid": (i.get("valid") or {}).get("ic_tstat_nw"),
                "best_ic_t_test": (i.get("test") or {}).get("ic_tstat_nw"),
                "top_decile_ic_train": a["top_decile_by_train"].get("train_ic"),
                "top_decile_ic_test": a["top_decile_by_train"].get("test_ic"),
                "spearman_train_test_gross": a["cloud_stats"].get("spearman_train_test_gross"),
                "lib_size": lib["size"], "lib_test_sr_gross": lib.get("test_sharpe_gross"),
                "lib_test_sr_net": lib.get("test_sharpe_net"), "lib_test_ci_lo": ci[0], "lib_test_ci_hi": ci[1],
                "lib_test_psr": lib.get("test_psr"), "lib_test_dsr": lib.get("test_dsr_conservative"),
                "lib_test_dsr_null_var": lib.get("test_dsr_null_var"), "lib_eff_n": lib.get("effective_n_factors"),
                "lib_test_ic_t": lib.get("test_ic_tstat"),
                "pbo_gross": a["pbo_train_gross"], "pbo_net": a["pbo_train_net"],
                "bh_train": mt.get("n_significant_bh"), "raw_train": mt.get("n_significant_raw"),
                "bh_test_lib": nts.get("bh"),
            })
    return rows


def format_summary(results: dict) -> str:
    m = results["meta"]
    L = [f"=== {m['tag']}: {m['panel']['source']} | {m['panel']['n_days']} days x {m['panel']['n_tickers']} tickers | "
         f"budget {m['config']['budget']} trials/arm | cost {m['config']['cost_bps']} bps | seed {m['config']['seed']} ===",
         "splits: " + ", ".join(f"{k} {v['start']}..{v['end']} ({v['n_days']}d)" for k, v in m["splits"].items())]
    if m["panel"].get("fallback"):
        L.append("!!! REAL DATA WAS UNAVAILABLE: this is the SYNTHETIC FALLBACK panel; it says nothing about real markets "
                 f"({m['panel'].get('fallback_reason')})")
    if m["panel"].get("survivorship_bias"):
        L.append("data caveat: " + m["panel"]["survivorship_bias"])
    L.append(f"null world: {m['null_control']}.  LLM proposer in the agentic arm: "
             f"{'ACTIVE' if m.get('llm_in_agentic_arm') else 'inactive (no ANTHROPIC_API_KEY / SDK)'}")
    L.append("")
    L.append("A. Best in-sample trial (by TRAIN net Sharpe) and what happened to it")
    L.append("   PSR = P[true SR > 0], no correction.  DSR = same after deflating for the N counted trials, with the")
    L.append("   variance V of trial Sharpes taken (emp) across the ledger's trials, or (null) as 252/days of a")
    L.append("   zero-skill strategy.  'luck' = expected best-of-N Sharpe when no trial has any skill.")
    L.append("world arm           N  | SR train  valid   test | PSR(tr) | DSR emp-V  luck | DSR null-V  luck")
    for r in results["summary_table"]:
        L.append(f"{r['world']:5s} {r['arm']:12s} {r['n_trials']:4d} | {_f(r['best_sr_train'])} {_f(r['best_sr_valid'])} "
                 f"{_f(r['best_sr_test'])} |  {_f(r['best_sr_train_psr'], 3)} |    {_f(r['best_sr_train_dsr'], 3)} "
                 f"{_f(r['exp_max_sr_luck'])} |     {_f(r.get('best_sr_train_dsr_null_var'), 3)} "
                 f"{_f(r.get('exp_max_sr_luck_null_var'))}")
    L += ["", "B. Search objective (rank-IC t-stat): best trial and top decile, train -> test",
          "world arm          | best t: train  valid   test | top-decile mean IC: train    test | rho(train,test) gross SR"]
    for r in results["summary_table"]:
        L.append(f"{r['world']:5s} {r['arm']:12s} |        {_f(r['best_ic_t_train'])} {_f(r['best_ic_t_valid'])} "
                 f"{_f(r['best_ic_t_test'])} |                  {_f(r['top_decile_ic_train'], 4, 7)} "
                 f"{_f(r['top_decile_ic_test'], 4, 7)} | {_f(r['spearman_train_test_gross'])}")
    L += ["", "C. Selected library on TEST (equal-weight combination, net of costs) and multiple-testing counts",
          "   k = factors selected (eff = participation ratio of their correlation matrix).  CI = stationary block",
          "   bootstrap.  DSR = as if all N trials had been searched on the test window (null V).  PBO = CSCV over the",
          "   train returns of every trial.  'train sig' = trials with one-sided train IC p <= 5%, raw / after BH.",
          "world arm           k  eff | SR gross    net  [95% CI]        PSR    DSR   IC t | PBO gross/net | "
          "train sig raw/BH | test sig BH"]
    for r in results["summary_table"]:
        L.append(f"{r['world']:5s} {r['arm']:12s} {r['lib_size']:3d} {_f(r.get('lib_eff_n'), 1, 4)} |   "
                 f"{_f(r['lib_test_sr_gross'])} {_f(r['lib_test_sr_net'])} "
                 f" [{_f(r['lib_test_ci_lo'])},{_f(r['lib_test_ci_hi'])}] {_f(r['lib_test_psr'], 3)} "
                 f"{_f(r.get('lib_test_dsr_null_var'), 3)} {_f(r['lib_test_ic_t'])} |  {_f(r['pbo_gross'])} {_f(r['pbo_net'])} | "
                 f"     {r['raw_train'] if r['raw_train'] is not None else '--':>4} /{r['bh_train'] if r['bh_train'] is not None else '--':>4} | "
                 f"{r['bh_test_lib'] if r['bh_test_lib'] is not None else '--':>4}")
    for world in WORLDS:
        b = results["baselines"][world]
        ew = b["equal_weight_all"]
        ci = ew["test_sharpe_ci95"] or [None, None]
        L += ["", f"D. Textbook factors, no search ({world}): {b['n_test_significant']['raw']} of {len(b['factors'])} "
                  f"significant on test raw, {b['n_test_significant']['bh']} after BH; equal-weight of all: test net SR "
                  f"{_f(ew['test']['ls_sharpe']).strip()} [{_f(ci[0]).strip()}, {_f(ci[1]).strip()}], gross "
                  f"{_f(ew['test']['ls_sharpe_gross']).strip()}",
              "   factor                  | IC t: train  valid   test | net SR: train  valid   test | turnover"]
        for f in b["factors"]:
            L.append(f"   {f['name']:23s} |       {_f(f['train']['ic_tstat_nw'])} {_f(f['valid']['ic_tstat_nw'])} "
                     f"{_f(f['test']['ic_tstat_nw'])} |         {_f(f['train']['ls_sharpe'])} {_f(f['valid']['ls_sharpe'])} "
                     f"{_f(f['test']['ls_sharpe'])} | {_f(f['train']['turnover'])}")
    if results.get("planted"):
        p = results["planted"]
        L += ["", f"E. Planted signal: {p['expr']}"]
        for world in WORLDS:
            L.append(f"   {world:5s} IC t-stat train/valid/test: " + " / ".join(
                _f(p[world][s]["ic_tstat_nw"]).strip() for s in ("train", "valid", "test"))
                + "   net SR: " + " / ".join(_f(p[world][s]["ls_sharpe"]).strip() for s in ("train", "valid", "test")))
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
    n_tr = results["meta"]["splits"]["train"]["n_days"]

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
    # the axis must contain every best-of-N marker; only the far LEFT tail (cost-free losers) is clipped
    hi = max(2.0, float(tr.max()) * 1.08) if tr.size else 3.0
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
        if len(xd) and len(xn):
            ax.text(0.03, 0.97, f"{len(xd)} / {len(xn)} trials\nbest of N\ndata {np.max(xd):+.2f}\nnull {np.max(xn):+.2f}",
                    transform=ax.transAxes, va="top", ha="left", fontsize=8, color=INK2)
        ax.set_title(ARM_LABEL[a])
        ax.set_xlabel("TRAIN gross Sharpe of a trial (annualised)")
        if j == 0:
            ax.set_ylabel("number of trials")
    from matplotlib.patches import Patch
    fig.legend(handles=[Patch(facecolor="#9a9a9a", alpha=0.6, label="data (filled, in the arm's colour)"),
                        Patch(facecolor="none", edgecolor=INK, linewidth=1.6, label="null control (outline)"),
                        Line2D([], [], color=NULL_GRAY, lw=1.2, ls=(0, (4, 3)), label="theory, zero skill: N(0, 252/T)"),
                        Line2D([], [], color=INK2, lw=1.5, label="best of N: data (solid)"),
                        Line2D([], [], color=INK, lw=1.5, ls=(0, (2, 2)), label="best of N: null (dotted)")],
               loc="lower center", ncol=5, frameon=False, fontsize=8, bbox_to_anchor=(0.5, -0.04))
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
    null = make_null_panel(panel, seed=args.seed + 7919)

    cut1, cut2 = args.train_frac, args.train_frac + args.valid_frac
    panels = {}
    for world, p in (("data", panel), ("null", null)):
        tr, va, te = D.split_panel(p, cut1, cut2)
        panels[world] = {"full": p, "train": tr, "valid": va, "test": te}
    bt = dict(horizon=args.horizon, n_quantiles=args.n_quantiles, cost_bps=args.cost_bps, delay=args.delay)
    cfg = dict(vars(args))
    cfg.update({"out": str(out), "tag": tag, "use_llm": args.llm == "auto",
                "planted_expr": None if planted is None else planted["expr"]})
    _STATE.update({"panels": panels, "cfg": cfg})

    print(f"[run_experiment] {tag}: {panel!r}; splits train/valid/test = "
          + "/".join(str(len(panels['data'][s]['close'])) for s in ("train", "valid", "test"))
          + f" days; {len(ARMS)} arms x {len(WORLDS)} worlds x {args.budget} trials on {args.jobs} process(es)",
          flush=True)
    jobs = [(w, a) for w in WORLDS for a in ARMS]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        if args.jobs > 1 and "fork" not in multiprocessing.get_all_start_methods():
            print("[run_experiment] no fork start method on this platform; running the arms serially", file=sys.stderr)
            args.jobs = 1
        if args.jobs > 1:
            ctx = multiprocessing.get_context("fork")   # workers inherit the panels; nothing is pickled
            with ProcessPoolExecutor(max_workers=args.jobs, mp_context=ctx) as ex:
                futs = [ex.submit(_job, j) for j in jobs]
                baselines = {w: evaluate_baselines(panels[w]["train"], panels[w]["valid"], panels[w]["test"],
                                                   panels[w]["full"], bt, n_boot=args.n_boot, seed=args.seed)
                             for w in WORLDS}
                arm_results = [f.result() for f in futs]
        else:
            baselines = {w: evaluate_baselines(panels[w]["train"], panels[w]["valid"], panels[w]["test"],
                                               panels[w]["full"], bt, n_boot=args.n_boot, seed=args.seed)
                         for w in WORLDS}
            arm_results = [_job(j) for j in jobs]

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
            "null_control": null.meta.get("null_method"),
            "paired_with_evolutionary": {w: arms[w]["evolutionary"]["trial_exprs_digest"]
                                         == arms[w]["agentic"]["trial_exprs_digest"] for w in WORLDS},
            "llm_in_agentic_arm": any("llm" in arms[w]["agentic"]["proposers"] for w in WORLDS),
            "versions": {"python": sys.version.split()[0], "numpy": np.__version__, "pandas": pd.__version__},
        },
        "baselines": baselines,
        "arms": arms,
        "planted": None if planted is None else {**planted_report(planted["expr"], panels, bt), "info": planted},
    }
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
