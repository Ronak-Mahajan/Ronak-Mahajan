"""Integration tests for experiments/run_experiment.py: the null control and an
end-to-end smoke run of the three arms."""
from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from aqr import data as D
from aqr import dsl
from aqr.agents import TrialLedger
from aqr.backtest import evaluate_factor

ROOT = Path(__file__).resolve().parents[1]


def _load_script():
    name = "run_experiment_under_test"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "experiments" / "run_experiment.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def rx():
    return _load_script()


@pytest.fixture(scope="module")
def synth():
    panel, info = D.make_synthetic_panel(n_assets=120, n_days=900, seed=3, planted_ic=0.05)
    return panel, info


def _with_holes(panel):
    """Copy of a panel with a late listing and an internal gap, like the real file."""
    out = D.Panel(meta=dict(panel.meta))
    for k in ("open", "high", "low", "close", "volume"):
        df = panel[k].copy()
        df.iloc[:50, 0] = np.nan          # ticker 0 lists on day 50
        df.iloc[200:203, 1] = np.nan      # ticker 1 has a 3-day hole
        out[k] = df
    out["returns"] = out["close"].pct_change(fill_method=None)
    return out


# --------------------------------------------------------------------------- #
# null control
# --------------------------------------------------------------------------- #
def test_null_panel_keeps_each_dates_return_distribution(rx, synth):
    panel, _ = synth
    null = rx.make_null_panel(panel, seed=1)
    r0 = panel["returns"].to_numpy()[1:]
    r1 = null["returns"].to_numpy()[1:]
    assert np.allclose(np.sort(r0, axis=1), np.sort(r1, axis=1), rtol=0, atol=1e-10)
    # ... but the assignment to tickers is scrambled
    same = np.isclose(r0, r1, rtol=0, atol=1e-12).mean()
    assert same < 0.05
    # market (cross-sectional mean) return is untouched
    assert np.allclose(np.nanmean(r0, axis=1), np.nanmean(r1, axis=1), atol=1e-12)


def test_null_panel_structure_is_preserved(rx, synth):
    panel = _with_holes(synth[0])
    null = rx.make_null_panel(panel, seed=2)
    for k in ("open", "high", "low", "close", "volume", "returns"):
        assert null[k].index.equals(panel[k].index) and null[k].columns.equals(panel[k].columns)
    # same missing cells, same volume, first close of every ticker unchanged
    assert (null["close"].isna() == panel["close"].isna()).all().all()
    pd.testing.assert_frame_equal(null["volume"], panel["volume"])
    first0 = panel["close"].bfill().iloc[0]
    first1 = null["close"].bfill().iloc[0]
    assert np.allclose(first0, first1)
    # bar shape stays with the ticker: own-day ratios to the close are unchanged
    for k in ("open", "high", "low"):
        a = (panel[k] / panel["close"]).to_numpy()
        b = (null[k] / null["close"]).to_numpy()
        ok = np.isfinite(a)
        assert np.allclose(a[ok], b[ok], rtol=1e-9)
    assert (null["low"] <= null["close"] * (1 + 1e-12)).to_numpy()[panel["close"].notna().to_numpy()].all()
    assert (null["high"] >= null["close"] * (1 - 1e-12)).to_numpy()[panel["close"].notna().to_numpy()].all()
    assert np.isfinite(null["close"].to_numpy()[panel["close"].notna().to_numpy()]).all()
    assert (null["close"].to_numpy()[panel["close"].notna().to_numpy()] > 0).all()
    assert np.allclose(null["returns"].to_numpy(), null["close"].pct_change(fill_method=None).to_numpy(),
                       equal_nan=True)


def test_null_panel_is_deterministic_and_seeded(rx, synth):
    panel, _ = synth
    a, b, c = (rx.make_null_panel(panel, seed=s) for s in (5, 5, 6))
    pd.testing.assert_frame_equal(a["close"], b["close"])
    assert not np.allclose(a["close"].to_numpy(), c["close"].to_numpy())
    # the source panel is not modified
    assert panel.meta.get("null_control") is None and a.meta["null_control"] is True


def test_null_panel_kills_the_planted_signal(rx, synth):
    panel, info = synth
    m_data = evaluate_factor(dsl.evaluate(info["expr"], panel), panel)
    assert m_data["ic_tstat_nw"] > 8 and m_data["rank_ic_mean"] > 0.03
    ts = []
    for seed in range(6):
        null = rx.make_null_panel(panel, seed=seed)
        m = evaluate_factor(dsl.evaluate(info["expr"], null), null)
        ts.append(m["ic_tstat_nw"])
        assert abs(m["rank_ic_mean"]) < 0.012
    ts = np.array(ts)
    assert np.all(np.abs(ts) < 3.5) and abs(ts.mean()) < 1.5


def test_null_panel_tstats_are_calibrated_for_arbitrary_signals(rx, synth):
    """Under the permutation null the rank-IC t-stat of ANY causal signal is ~N(0,1)."""
    panel, _ = synth
    rng = np.random.default_rng(0)
    exprs = ["neg(ts_sum(returns, 5))", "div(ts_delay(close, 21), ts_delay(close, 126))",
             "neg(ts_std(returns, 60))", "div(ts_mean(volume, 5), ts_mean(volume, 60))",
             "neg(div(sub(close, low), sub(high, low)))", "ts_rank(volume, 20)", "cs_rank(open)"]
    ts = []
    for seed in range(8):
        null = rx.make_null_panel(panel, seed=100 + seed)
        for e in exprs:
            ts.append(evaluate_factor(dsl.evaluate(e, null), null)["ic_tstat_nw"])
    ts = np.array(ts)
    assert np.isfinite(ts).all()
    assert abs(ts.mean()) < 0.45                 # 56 draws: se of the mean ~ 0.13
    assert 0.65 < ts.std(ddof=1) < 1.4
    assert np.mean(np.abs(ts) > 3.0) <= 0.04
    assert rng is not None


# --------------------------------------------------------------------------- #
# end to end
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def smoke(rx, tmp_path_factory):
    out = tmp_path_factory.mktemp("exp")
    res = rx.main(["--source", "synthetic", "--budget", "30", "--seed", "1", "--n-assets", "60", "--n-days", "700",
                   "--planted-ic", "0.05", "--jobs", "1", "--n-boot", "100", "--top-k", "3", "--out", str(out)])
    return res, out


def test_experiment_runs_and_writes_outputs(smoke):
    res, out = smoke
    tag = res["meta"]["tag"]
    assert tag == "synthetic_seed1"
    saved = json.loads((out / f"{tag}_results.json").read_text())   # strict JSON: no NaN / Infinity tokens
    assert set(saved) >= {"meta", "baselines", "arms", "planted", "summary_table"}
    assert (out / f"{tag}_summary.txt").stat().st_size > 500
    for name in ("train_vs_test", "test_pnl", "null_vs_real"):
        assert (out / f"{tag}_{name}.png").stat().st_size > 10_000
    assert len(saved["summary_table"]) == 6
    assert saved["meta"]["splits"]["train"]["n_days"] == 350
    assert saved["meta"]["splits"]["valid"]["n_days"] == 175 and saved["meta"]["splits"]["test"]["n_days"] == 175
    assert len(saved["baselines"]["data"]["factors"]) == 12


def test_every_arm_spends_the_same_counted_budget(smoke):
    res, out = smoke
    for world in ("data", "null"):
        for arm in ("random", "evolutionary", "agentic"):
            a = res["arms"][world][arm]
            assert a["n_trials"] == 30, (world, arm)
            led = TrialLedger.load(a["ledger_path"])
            assert led.n_trials == 30
            events = [e["event"] for e in led.events]
            # the selection is frozen before the test set is opened, and it is opened once
            assert events.index("selection_frozen") < events.index("test_session_start") < events.index("test_touched")
            assert events.count("test_touched") == 1 and events.count("test_session_start") == 1
            assert events.index("loop_end") < events.index("selection_frozen")


def test_naive_arms_select_by_train_only_and_agentic_uses_the_critic(smoke):
    res, _ = smoke
    for world in ("data", "null"):
        for arm in ("random", "evolutionary"):
            a = res["arms"][world][arm]
            assert a["n_valid_looks_in_loop"] == 0           # no validation look inside the search
            c = a["cloud"]
            top = sorted(zip(c["train_t"], c["expr"]), reverse=True)[:3]
            assert a["library"]["exprs"] == [e for _, e in top]
            assert a["library"]["size"] == 3
        ag = res["arms"][world]["agentic"]
        assert ag["critic"]["min_tstat"] == 2.0 and ag["critic"]["min_valid_tstat"] == 1.0
        assert ag["library"]["size"] == ag["stage_counts"].get("accepted", 0)
        # same proposer seed => identical trial sequence; only the gate differs
        assert res["meta"]["paired_with_evolutionary"][world] is True
        # the loop's validation numbers equal the ones recomputed from the full history
        d = ag["consistency_max_abs_diff_valid_tstat"]
        assert d is None or d < 1e-9


def test_reported_numbers_are_internally_consistent(smoke):
    res, _ = smoke
    for world in ("data", "null"):
        for arm in ("random", "evolutionary", "agentic"):
            a = res["arms"][world][arm]
            c = a["cloud"]
            b = a["best_train_sharpe_trial"]
            assert math.isclose(b["train"]["ls_sharpe"], max(c["train_net"]))
            i = c["trial_id"].index(b["trial_id"])
            assert math.isclose(b["test"]["ls_sharpe"], c["test_net"][i])
            assert 0.0 <= b["train_dsr"] <= b["train_psr"] <= 1.0   # deflation can only lower it
            assert 0.0 <= b["train_dsr_null_var"] <= b["train_psr"] <= 1.0
            d = a["deflation"]
            assert d["n_trials"] == a["n_trials"]
            # zero-skill variance of an annualised Sharpe is 252 / days; trials have at most the train length
            n_tr = res["meta"]["splits"]["train"]["n_days"]
            assert 252.0 / n_tr <= d["var_null_theory"] < 5 * 252.0 / n_tr
            assert d["expected_max_sharpe_null_theory_var"] > 0
            lib = a["library"]
            if lib["size"]:
                assert 1.0 - 1e-9 <= lib["effective_n_factors"] <= lib["size"] + 1e-9
            pl = a["planted"]                                       # synthetic run: ground-truth buckets
            assert (pl["library_n_strong_corr_ge_0.5"] + pl["library_n_partial_corr_0.1_to_0.5"]
                    + pl["library_n_false_discoveries_corr_lt_0.1"]) == lib["size"]
            if a["test_pnl"] is not None:
                r = np.array(a["test_pnl"]["net"])
                sr = r.mean() / r.std(ddof=1) * math.sqrt(252)
                assert math.isclose(sr, a["library"]["test_sharpe_net"], rel_tol=1e-9)
                lo, hi = a["library"]["test_sharpe_ci95"]
                assert lo <= hi
            else:
                assert a["library"]["size"] == 0
            assert 0.0 <= a["pbo_train_gross"] <= 1.0
