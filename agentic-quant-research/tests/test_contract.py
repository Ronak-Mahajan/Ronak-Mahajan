"""Integration: the fixed interface contract, exercised end to end with the
REAL modules (no stubs).  If a builder renames or re-types anything the two
halves of the package agree on, this file is what fails."""
from __future__ import annotations

import dataclasses
import inspect
import json

import numpy as np
import pandas as pd
import pytest

from aqr import backtest, data, dsl, stats
from aqr.agents import (ClassicFactorProposer, Critic, EvolutionaryProposer, FactorLibrary, LLMProposer,
                        RandomGrammarProposer, ResearchLoop, Trial, TrialLedger, final_evaluation)
from aqr.agents import base, critic, ledger, library, orchestrator, proposers  # noqa: F401  (modules must exist)

FIELDS = ("open", "high", "low", "close", "volume", "returns")
OPS = ("add sub mul div neg abs log sign ts_mean ts_std ts_sum ts_min ts_max ts_rank ts_delta ts_delay "
       "ts_corr ts_zscore cs_rank cs_zscore cs_demean").split()
LEAVES = ("open", "high", "low", "close", "volume", "returns", "vwap_proxy")


def _params(f) -> list[str]:
    return list(inspect.signature(f).parameters)


@pytest.fixture(scope="module")
def synth():
    panel, info = data.make_synthetic_panel(n_assets=60, n_days=700, seed=0, planted_ic=0.05)
    return panel, info


# --------------------------------------------------------------------------- #
# signatures
# --------------------------------------------------------------------------- #
def test_signatures_match_the_contract():
    assert _params(data.load_panel)[:3] == ["source", "start", "end"]
    assert inspect.signature(data.load_panel).parameters["source"].default == "auto"
    sp = inspect.signature(data.make_synthetic_panel).parameters
    assert [sp[k].default for k in ("n_assets", "n_days", "seed", "planted_ic")] == [200, 2500, 0, 0.03]
    assert _params(data.split_panel) == ["panel", "train_end", "valid_end"]

    for name in ("parse", "evaluate", "complexity", "to_str", "random_expr", "mutate", "crossover"):
        assert callable(getattr(dsl, name)), name
    assert set(OPS) <= set(dsl.OPS)

    ef = inspect.signature(backtest.evaluate_factor).parameters
    assert list(ef)[:2] == ["signal", "panel"]
    assert [ef[k].default for k in ("horizon", "n_quantiles", "cost_bps", "delay")] == [1, 5, 5.0, 1]

    assert _params(stats.probabilistic_sharpe)[:2] == ["returns", "sr_benchmark"]
    assert _params(stats.expected_max_sharpe)[:2] == ["n_trials", "var_sharpe"]
    assert _params(stats.deflated_sharpe)[:3] == ["returns", "n_trials", "var_trial_sharpes"]
    assert _params(stats.pbo_cscv)[:2] == ["returns_matrix", "n_splits"]
    assert inspect.signature(stats.pbo_cscv).parameters["n_splits"].default == 10
    assert _params(stats.newey_west_tstat) == ["x", "lags"]
    assert _params(stats.benjamini_hochberg) == ["pvals", "alpha"]
    assert callable(stats.bonferroni) and callable(stats.sharpe)
    assert _params(stats.stationary_block_bootstrap_ci)[:4] == ["returns", "stat", "n_boot", "seed"]

    assert {"expr", "metrics_train", "metrics_valid", "accepted", "reason", "round", "proposer"} <= {
        f.name for f in dataclasses.fields(Trial)}
    for cls in (RandomGrammarProposer, EvolutionaryProposer, ClassicFactorProposer, LLMProposer):
        assert _params(cls.propose) == ["self", "history", "n"], cls.__name__
    assert inspect.signature(LLMProposer).parameters["model"].default == "claude-opus-5-5"

    loop = _params(ResearchLoop)
    assert loop[:6] == ["panel_train", "panel_valid", "proposers", "critic", "budget", "seed"]
    assert not any("test" in p for p in loop)                    # nothing can carry a test panel into the loop
    assert _params(final_evaluation)[:3] == ["library", "panel_test", "ledger"]


# --------------------------------------------------------------------------- #
# panels
# --------------------------------------------------------------------------- #
def test_panel_shape_contract(synth):
    panel, info = synth
    assert isinstance(panel, dict) and isinstance(info, dict) and set(FIELDS) <= set(panel)
    for k in FIELDS:
        df = panel[k]
        assert isinstance(df, pd.DataFrame) and isinstance(df.index, pd.DatetimeIndex)
        assert df.index.is_monotonic_increasing and df.index.equals(panel["close"].index)
        assert df.columns.equals(panel["close"].columns)
    pd.testing.assert_frame_equal(panel["returns"], panel["close"].pct_change(fill_method=None))

    train, valid, test = data.split_panel(panel, 0.5, 0.75)
    assert len(train["close"]) + len(valid["close"]) + len(test["close"]) == len(panel["close"])
    assert train["close"].index[-1] < valid["close"].index[0] <= valid["close"].index[-1] < test["close"].index[0]
    # date-valued cut points give the same split
    t2, v2, s2 = data.split_panel(panel, train["close"].index[-1], valid["close"].index[-1])
    assert t2["close"].index.equals(train["close"].index) and s2["close"].index.equals(test["close"].index)

    same = data.load_panel("synthetic", n_assets=60, n_days=700, seed=0, planted_ic=0.05)
    pd.testing.assert_frame_equal(same["close"], panel["close"])


def test_dsl_and_backtest_contract(synth):
    panel, info = synth
    for s in ("cs_rank(neg(ts_delta(close, 5)))", "div(ts_mean(volume,5), ts_mean(volume,60))"):
        node = dsl.parse(s)
        sig = dsl.evaluate(node, panel)
        assert sig.shape == panel["close"].shape and sig.index.equals(panel["close"].index)
        pd.testing.assert_frame_equal(sig, dsl.evaluate(s, panel))
        assert dsl.to_str(dsl.parse(dsl.to_str(node))) == dsl.to_str(node)
        assert isinstance(dsl.complexity(node), int) and dsl.complexity(node) >= 3
    for leaf in LEAVES:
        assert dsl.evaluate(leaf, panel).shape == panel["close"].shape
    rng = np.random.default_rng(0)
    a, b = dsl.random_expr(rng, 3), dsl.random_expr(rng, 3)
    for child in (dsl.mutate(a, rng), dsl.crossover(a, b, rng)):
        dsl.parse(dsl.to_str(child))
    for bad in ("ts_mean(close, 0)", "ts_mean(close, 253)", "nope(close)", "close +"):
        with pytest.raises(Exception):
            dsl.evaluate(bad, panel)

    m = backtest.evaluate_factor(dsl.evaluate(info["expr"], panel), panel)
    assert {"ic_mean", "rank_ic_mean", "rank_ic_ir", "ic_tstat_nw", "ls_returns", "ls_sharpe", "ls_sharpe_gross",
            "turnover", "max_drawdown", "n_days", "coverage"} <= set(m)
    assert isinstance(m["ls_returns"], pd.Series) and m["ls_sharpe_gross"] >= m["ls_sharpe"]
    assert m["ic_tstat_nw"] > 4                                  # the planted signal is there
    json.dumps({k: v for k, v in m.items() if not isinstance(v, pd.Series)}, allow_nan=True)


# --------------------------------------------------------------------------- #
# the loop
# --------------------------------------------------------------------------- #
def test_loop_ledger_and_single_test_look(synth, tmp_path):
    panel, info = synth
    train, valid, test = data.split_panel(panel, 0.5, 0.75)
    path = tmp_path / "ledger.jsonl"
    led = TrialLedger(str(path), mode="fresh")
    props = [ClassicFactorProposer(), RandomGrammarProposer(seed=1), EvolutionaryProposer(seed=2), LLMProposer()]
    if "ANTHROPIC_API_KEY" not in __import__("os").environ:
        assert props[-1].propose([], 3) == []                    # degrades to a no-op without credentials
    res = ResearchLoop(train, valid, props, Critic(), budget=40, seed=0, ledger=led).run()

    # EVERY trial is in the append-only file, rejected ones included
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    trials = [r for r in rows if r.get("type") != "event"]
    # exact repeats and rank-identical signals are logged but are not new trials
    assert led.n_trials == 40 == sum(1 for r in trials if r.get("stage") not in ("duplicate", "duplicate_signal"))
    assert len(trials) == led.n_records and any(not r["accepted"] for r in trials)
    assert isinstance(res.library, FactorLibrary) and len(res.library) == sum(r["accepted"] for r in trials)
    assert all({"expr", "accepted", "reason", "round", "proposer"} <= set(r) for r in trials)
    assert np.isfinite(led.sharpe_variance("train", "ls_sharpe"))

    rep = final_evaluation(res.library, test, led, panel_train=train, panel_valid=valid, loop_result=res, n_boot=100)
    assert rep["n_trials"] == 40
    b = rep["best_in_sample_trial"]
    assert 0.0 <= b["train_dsr"] <= b["train_psr"] <= 1.0        # deflation can only lower the confidence
    if rep["combined"] is not None:
        assert {"sharpe", "psr", "dsr", "sharpe_ci95"} <= set(rep["combined"]["test"])
    with pytest.raises(RuntimeError):                            # the test panel is read exactly once
        final_evaluation(res.library, test, led)
    assert [e["event"] for e in TrialLedger.load(str(path)).events].count("test_touched") == 1
