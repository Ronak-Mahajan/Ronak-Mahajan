"""Regression tests for the adversarial-review findings (see REPORT.md, "Review findings and fixes").

One section per finding.  Each test fails on the code as it was before the fix.
"""
from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd
import pytest

from aqr import data as D
from aqr import dsl
from aqr import stats as S
from aqr.agents import (CLASSIC_FACTORS, Critic, EvolutionaryProposer, LLMProposer, RandomGrammarProposer,
                        ResearchLoop, Trial, TrialLedger, final_evaluation)
from aqr.agents.orchestrator import resolve_burn_in, tail_panel
from aqr.backtest import _weights_arr, evaluate_factor

PRICE = ("open", "high", "low", "close")

SCALE_FREE = [
    "returns", "div(close, open)", "ts_rank(close, 20)", "mul(close, volume)", "cs_rank(mul(close, volume))",
    "ts_zscore(volume, 20)", "sub(log(close), log(open))", "ts_delta(log(close), 5)", "ts_corr(close, volume, 10)",
    "sign(ts_delta(close, 3))", "div(1, mul(close, volume))", "div(ts_delay(close, 21), ts_delay(close, 126))",
    "neg(div(sub(close, low), sub(high, low)))", "div(ts_mean(volume, 5), ts_mean(volume, 60))",
    "div(abs(returns), mul(close, volume))", "ts_std(log(volume), 20)", "cs_zscore(div(ts_max(high, 60), close))",
]
NOT_SCALE_FREE = [
    "close", "neg(close)", "cs_rank(close)", "log(close)", "add(close, 1)", "mul(log(close), 2)",
    "div(volume, close)", "ts_mean(volume, 5)", "cs_rank(neg(ts_delta(close, 5)))", "cs_zscore(ts_std(close, 20))",
    "add(close, volume)", "ts_sum(volume, 20)", "cs_rank(log(volume))",
]


@pytest.fixture(scope="module")
def synth():
    return D.make_synthetic_panel(n_assets=80, n_days=700, seed=5, planted_ic=0.05)


def _rescaled(panel, col: int, c: float, upto: int | None = None):
    """Copy of ``panel`` with one ticker's prices multiplied by ``c`` and its volume divided by ``c`` on
    rows [0, upto) (all rows if None): what a ``c``-for-1 split does to back-adjusted history."""
    out = {k: v.copy() for k, v in panel.items()}
    rows = slice(None) if upto is None else slice(0, upto)
    for k in PRICE:
        out[k].iloc[rows, col] = out[k].iloc[rows, col] * c
    out["volume"].iloc[rows, col] = out["volume"].iloc[rows, col] / c
    if upto is None:
        out["returns"] = panel["returns"].copy()           # a constant factor leaves returns untouched
    else:
        out["returns"] = out["close"].pct_change(fill_method=None)
    return out


def _same(a: pd.DataFrame, b: pd.DataFrame, rtol=1e-6, atol=1e-9) -> bool:
    x, y = a.to_numpy(dtype=float), b.to_numpy(dtype=float)
    fx, fy = np.isfinite(x), np.isfinite(y)
    return bool((fx == fy).all() and np.allclose(x[fx], y[fx], rtol=rtol, atol=atol))


def _noise_panel(n_days=500, n_assets=50, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2015-01-01", periods=n_days)
    cols = [f"S{i:03d}" for i in range(n_assets)]
    close = 50 * np.exp(np.cumsum(0.02 * rng.standard_normal((n_days, n_assets)), axis=0))
    spread = np.abs(rng.normal(0, 0.005, close.shape))
    f = lambda a: pd.DataFrame(a, index=idx, columns=cols)  # noqa: E731
    p = {"open": f(close * (1 + rng.normal(0, 0.003, close.shape))), "high": f(close * (1 + spread)),
         "low": f(close * (1 - spread)), "close": f(close),
         "volume": f(1e6 * np.exp(0.5 * rng.standard_normal(close.shape)))}
    p["returns"] = p["close"].pct_change(fill_method=None)
    return p


def _split(p, a=0.6, b=0.8):
    n = len(p["close"])
    out = []
    for lo, hi in ((0, int(n * a)), (int(n * a), int(n * b)), (int(n * b), n)):
        q = {k: v.iloc[lo:hi] for k, v in p.items() if k != "returns"}
        q["returns"] = q["close"].pct_change(fill_method=None)
        out.append(q)
    return out


class ListProposer:
    name = "list"

    def __init__(self, exprs):
        self.exprs, self.histories = list(exprs), []

    def propose(self, history, n):
        self.histories.append(list(history))
        out, self.exprs = self.exprs[:n], self.exprs[n:]
        return out


# --------------------------------------------------------------------------- #
# F1  split look-ahead: price / volume LEVELS embed future split factors
# --------------------------------------------------------------------------- #
def test_f1_static_scale_typing():
    for e in SCALE_FREE:
        assert dsl.is_scale_free(e), e
    for e in NOT_SCALE_FREE:
        assert not dsl.is_scale_free(e), e
    for name, (expr, _) in CLASSIC_FACTORS.items():          # the no-search baseline is admissible as a whole
        assert dsl.admissible(expr), name
    assert dsl.lookback("ts_max(ts_sum(ts_sum(close, 120), 252), 252)") == 621
    assert dsl.lookback("div(ts_delay(close, 21), ts_delay(close, 252))") == 252
    assert dsl.lookback("ts_std(returns, 252)") == 252 and dsl.lookback("returns") == 1 and dsl.lookback("close") == 0
    assert dsl.admissible("ts_std(returns, 100)", max_lookback=100)
    assert not dsl.admissible("ts_std(returns, 101)", max_lookback=100)
    assert not dsl.admissible("cs_rank(close)") and dsl.admissible("cs_rank(close)", scale_free=False)


def test_f1_a_future_split_does_not_change_past_scale_free_signals(synth):
    """The file is back-adjusted: a 7-for-1 split on day 500 divides every earlier price of that ticker
    by 7 (and multiplies its volume by 7).  What an investor saw before day 500 is the UNADJUSTED
    history.  A formula is free of split look-ahead iff it gives the same signal on both."""
    panel, _ = synth
    t_split, col = 500, 3
    as_seen_then = _rescaled(panel, col, 7.0, upto=t_split)      # un-adjusted history before the split
    before = slice(0, t_split)
    for e in SCALE_FREE:
        a = dsl.evaluate(e, panel).iloc[before]
        b = dsl.evaluate(e, as_seen_then).iloc[before]
        assert _same(a, b), e
    changed = 0
    for e in NOT_SCALE_FREE:
        a = dsl.evaluate(e, panel).iloc[before]
        b = dsl.evaluate(e, as_seen_then).iloc[before]
        changed += not _same(a, b)
    assert changed == len(NOT_SCALE_FREE)                         # every level-dependent formula DID look ahead


def test_f1_generated_formulas_are_scale_free_and_invariant(synth):
    panel, _ = synth
    alt = _rescaled(panel, 7, 13.0)
    alt = _rescaled(alt, 21, 0.25)
    rng = np.random.default_rng(11)
    exprs = []
    for i in range(120):
        node = dsl.random_expr(rng, 1 + i % 4)
        exprs += [node, dsl.mutate(node, rng), dsl.crossover(node, dsl.random_expr(rng, 3), rng)]
    assert all(dsl.admissible(n) for n in exprs)                  # generators never leave the admissible set
    bad = [dsl.to_str(n) for n in exprs if not _same(dsl.evaluate(n, panel), dsl.evaluate(n, alt), rtol=1e-4)]
    # exact up to floating point; a handful of near-tied ts_rank cells may flip, never a systematic change
    assert len(bad) <= max(2, len(exprs) // 100), bad[:5]
    # ... while the unconstrained grammar mostly produces level-dependent formulas
    free = [dsl.random_expr(rng, 3, scale_free=False) for _ in range(200)]
    assert sum(not dsl.is_scale_free(n) for n in free) > 60
    # proposers emit admissible formulas only, and honour a tighter lookback limit
    rp = RandomGrammarProposer(seed=3)
    rp.set_search_space(max_lookback=60)
    out = rp.propose([], 40)
    assert len(out) == 40 and all(dsl.admissible(e, max_lookback=60) for e in out)
    ev = EvolutionaryProposer(seed=4)
    ev.set_search_space(max_lookback=60)
    hist = [Trial(expr=e, canonical=e, stage="tstat",
                  metrics_train={"ic_tstat_nw": float(i % 5), "ls_sharpe": 0.1, "coverage": 1.0, "n_days": 300})
            for i, e in enumerate(out)]
    kids = ev.propose(hist, 40)
    assert len(kids) == 40 and all(dsl.admissible(e, max_lookback=60) for e in kids)


def test_f1_rolling_std_has_no_scale_dependent_residue(synth):
    """pandas' online rolling variance leaves ~1e-8 * level of noise on a constant window; dividing by it
    (ts_zscore) turned that into a scale-dependent signal."""
    panel, _ = synth
    const = {k: (v * 0 + 123.456 if k != "returns" else v * 0) for k, v in panel.items()}
    sd = dsl.evaluate("ts_std(close, 20)", const).to_numpy()
    assert np.nanmax(np.abs(sd)) == 0.0
    assert not np.isfinite(dsl.evaluate("ts_zscore(close, 20)", const).to_numpy()).any()
    e = "ts_std(ts_max(ts_zscore(close, 40), 120), 60)"
    assert _same(dsl.evaluate(e, panel), dsl.evaluate(e, _rescaled(panel, 0, 1000.0)))


def test_f1_loop_rejects_level_signals_before_any_backtest():
    train, valid, _ = _split(_noise_panel(400, 30, seed=2))
    res = ResearchLoop(train, valid, [ListProposer(["cs_rank(close)", "ts_mean(volume, 5)", "neg(returns)"])],
                       budget=5).run()
    by = {t.expr: t for t in res.ledger.trials}
    assert by["cs_rank(close)"].stage == "scale" == by["ts_mean(volume, 5)"].stage
    assert by["cs_rank(close)"].metrics_train is None and by["neg(returns)"].evaluated
    assert res.ledger.n_trials == 3                               # a rejected idea is still a counted trial


@pytest.mark.skipif(not (D.data_dir() / "sp500_ohlcv.csv.gz").exists() and not list(D.data_dir().glob("*.csv*")),
                    reason="real data file not present")
def test_f1_real_file_levels_are_adjusted_and_admissible_signals_do_not_care():
    panel = D.load_panel("real")
    if panel.meta.get("synthetic"):
        pytest.skip("real data unavailable")
    assert "back-adjusted" in json.dumps(panel.meta).lower() or "adjust" in json.dumps(panel.meta).lower()
    sub = D.slice_panel(panel, None, panel.dates[299])
    col = list(sub["close"].columns).index("AAPL") if "AAPL" in sub["close"].columns else 0
    alt = _rescaled(sub, col, 7.0)
    assert not _same(dsl.evaluate("cs_rank(close)", sub), dsl.evaluate("cs_rank(close)", alt))
    for e in ("cs_rank(mul(close, volume))", "div(ts_delay(close, 21), ts_delay(close, 126))",
              "neg(ts_corr(close, volume, 10))"):
        assert _same(dsl.evaluate(e, sub), dsl.evaluate(e, alt)), e


# --------------------------------------------------------------------------- #
# F2 / F8  one scoring window for every trial; V and "best trial" over eligible trials only
# --------------------------------------------------------------------------- #
def test_f2_burn_in_resolution_and_tail_panel():
    assert resolve_burn_in(630) == 252 and resolve_burn_in(1250) == 252
    assert resolve_burn_in(360) == 180 and resolve_burn_in(40) == 20          # never more than half the train rows
    assert resolve_burn_in(630, 100) == 100 and resolve_burn_in(630, 0) == 0
    p = _noise_panel(100, 5)
    t = tail_panel(p, 30)
    assert len(t["close"]) == 70 and t["close"].index[0] == p["close"].index[30]
    pd.testing.assert_frame_equal(t["returns"], p["returns"].iloc[30:])       # first scored return is kept


def test_f2_every_trial_is_scored_on_the_same_days():
    train, valid, _ = _split(_noise_panel(700, 40, seed=3))                   # 420 train rows -> burn-in 210
    slow = "div(ts_delay(close, 21), ts_delay(close, 200))"                   # needs 200 days of history
    fast = "neg(ts_sum(returns, 5))"
    too_slow = "div(ts_delay(close, 21), ts_delay(close, 252))"
    loop = ResearchLoop(train, valid, [ListProposer([slow, fast, too_slow])], budget=5)
    assert loop.burn_in == 210 and loop.n_train_eval == 210
    res = loop.run()
    by = {t.expr: t for t in res.ledger.trials}
    # before the fix `slow` was scored on the ~200 train days it had data for and `fast` on ~410
    assert by[slow].train("n_days") == by[fast].train("n_days") >= 205
    assert by[slow].train("coverage") == pytest.approx(1.0)
    r = res.trial_returns_train
    assert r[by[slow].trial_id].dropna().index.equals(r[by[fast].trial_id].dropna().index)
    assert r.index.min() >= train["close"].index[210]
    # the signal handed to the backtest equals the full-history signal on those days (burn-in = warm-up)
    pd.testing.assert_frame_equal(loop.train_signal(slow), dsl.evaluate(slow, train).iloc[210:])
    assert loop.train_signal(slow).iloc[0].notna().all()
    # a formula that cannot be warmed up inside the burn-in is rejected unscored, not scored on a stub
    assert by[too_slow].stage == "lookback" and by[too_slow].metrics_train is None
    assert res.ledger.n_eligible == 2 and res.ledger.min_days == 105


def test_f2_f8_dispersion_and_best_trial_ignore_ineligible_trials():
    def mk(expr, sr, n_days=378, cov=1.0, stage="tstat"):
        m = {"ls_sharpe": sr - 0.5, "ls_sharpe_gross": sr, "ic_tstat_nw": sr, "coverage": cov, "n_days": n_days}
        return Trial(expr=expr, canonical=expr, metrics_train=m, stage=stage)

    led = TrialLedger(None, min_coverage=0.5, min_days=189)
    for i, sr in enumerate((0.4, -0.3, 1.1, -0.9, 0.2)):
        led.append(mk(f"e{i}", sr))
    v_clean = led.sharpe_variance("train", "ls_sharpe_gross")
    assert v_clean == pytest.approx(np.var([0.4, -0.3, 1.1, -0.9, 0.2], ddof=1))
    # the reviewer's case: a 7-day backtest of a 252-day formula with an annualised Sharpe of 8.99
    led.append(mk("stub_7_days", 8.99, n_days=7, cov=0.011, stage="coverage"))
    led.append(mk("thin", 5.0, n_days=300, cov=0.2, stage="coverage"))        # enough days, too few names
    led.append(mk("nan", float("nan")))
    assert led.n_evaluated == 8 and led.n_eligible == 5
    assert led.sharpe_variance("train", "ls_sharpe_gross") == pytest.approx(v_clean)
    assert led.best_trial("ls_sharpe_gross").expr == "e2"
    assert led.sharpe_mean("train", "ls_sharpe_gross") == pytest.approx(np.mean([0.4, -0.3, 1.1, -0.9, 0.2]))
    # the old behaviour is still available, and shows what it did to "luck"
    v_all = led.sharpe_variance("train", "ls_sharpe_gross", eligible_only=False)
    assert v_all > 10 * v_clean and led.best_trial("ls_sharpe_gross", eligible_only=False).expr == "stub_7_days"
    assert S.expected_max_sharpe(300, v_all) > 3 * S.expected_max_sharpe(300, v_clean)
    assert led.summary()["n_eligible"] == 5


# --------------------------------------------------------------------------- #
# F3  quantile ties were broken by column order
# --------------------------------------------------------------------------- #
def test_f3_tied_names_share_the_slots_they_straddle():
    row = np.array([[1.0, 1, 1, 1, 2, 2, 2, 2, 3, 3]])                        # n = 10, quintiles -> 2 slots a leg
    w = _weights_arr(row, 5, 2)[0]
    np.testing.assert_allclose(w[8:], [0.5, 0.5])                             # the two clear winners
    np.testing.assert_allclose(w[:4], [-0.25] * 4)                            # four tied losers share two slots
    np.testing.assert_allclose(w[4:8], 0.0)
    row = np.array([[0.0, 0, 0, 0, 0, 0, 0, 0, 1, 1]])                        # 8-way tie at the bottom
    w = _weights_arr(row, 5, 2)[0]
    np.testing.assert_allclose(w[:8], [-0.125] * 8)
    np.testing.assert_allclose(w[8:], [0.5, 0.5])
    assert w.sum() == pytest.approx(0.0) and np.abs(w).sum() == pytest.approx(2.0)
    # all tied: no information, no position
    np.testing.assert_allclose(_weights_arr(np.ones((1, 10)), 5, 2)[0], 0.0)
    # no ties: the plain top-minus-bottom book
    w = _weights_arr(np.arange(10.0)[None, :], 5, 2)[0]
    np.testing.assert_allclose(w, [-0.5, -0.5, 0, 0, 0, 0, 0, 0, 0.5, 0.5])


def test_f3_backtest_is_invariant_to_column_order(synth):
    panel, _ = synth
    rng = np.random.default_rng(0)
    perm = rng.permutation(panel["close"].shape[1])
    shuffled = {k: v.iloc[:, perm] for k, v in panel.items()}
    for e in ("sign(ts_zscore(returns, 20))",                # three distinct values: almost everything is tied
              "ts_rank(returns, 5)",                         # five distinct values
              "cs_rank(neg(ts_sum(returns, 5)))"):           # continuous: no ties
        a = evaluate_factor(dsl.evaluate(e, panel), panel)
        b = evaluate_factor(dsl.evaluate(e, shuffled), shuffled)
        for k in ("ls_sharpe", "ls_sharpe_gross", "turnover", "rank_ic_mean", "ic_tstat_nw", "max_drawdown"):
            assert a[k] == pytest.approx(b[k], rel=1e-9, abs=1e-12), (e, k)
        np.testing.assert_allclose(a["ls_returns"].to_numpy(), b["ls_returns"].to_numpy(), atol=1e-12)


# --------------------------------------------------------------------------- #
# F4  the LLM prompt leaked validation outcomes
# --------------------------------------------------------------------------- #
def _history_with_validation_outcomes():
    tr = {"ic_tstat_nw": 3.1, "rank_ic_mean": 0.031, "ls_sharpe": 1.3, "ls_sharpe_gross": 1.9, "turnover": 0.3,
          "coverage": 1.0, "n_days": 378}
    va = {"ic_tstat_nw": 0.4242, "rank_ic_mean": 0.0077, "ls_sharpe": -0.7373}
    return [
        Trial(trial_id=0, expr="ts_rank(volume, 20)", canonical="ts_rank(volume, 20)", metrics_train=dict(tr),
              metrics_valid={"ic_tstat_nw": 2.5151, "ls_sharpe": 1.6161}, accepted=True, stage="accepted",
              reason="accepted: train t=3.10, validation t=2.5151"),
        Trial(trial_id=1, expr="neg(ts_sum(returns, 5))", canonical="neg(ts_sum(returns, 5))", metrics_train=dict(tr),
              metrics_valid=va, stage="valid", reason="validation IC t-stat 0.4242 < 1.0"),
        Trial(trial_id=2, expr="ts_rank(volume, 21)", canonical="ts_rank(volume, 21)", metrics_train=dict(tr),
              stage="corr", max_corr=0.97,
              reason="|corr| 0.97 with library factor ts_rank(volume, 20)"),
        Trial(trial_id=3, expr="ts_std(returns, 20)", canonical="ts_std(returns, 20)",
              metrics_train={**tr, "ic_tstat_nw": 0.2}, stage="tstat", reason="train IC t-stat 0.20 < 2.0"),
        Trial(trial_id=4, expr="bad((", stage="parse", reason="unparsable: x"),
    ]


def test_f4_train_view_hides_everything_downstream_of_the_train_gate():
    hist = _history_with_validation_outcomes()
    views = [t.train_view() for t in hist]
    assert [v.stage for v in views] == ["passed_train", "passed_train", "passed_train", "tstat", "parse"]
    for v in views:
        assert v.metrics_valid is None and not v.accepted and v.max_corr is None
        rec = json.dumps(v.to_record())
        for leak in ("0.4242", "2.5151", "1.6161", "0.7373", "0.97"):
            assert leak not in rec
    assert len({v.reason for v in views[:3]}) == 1                # the three outcomes are indistinguishable
    assert views[0].metrics_train == hist[0].metrics_train and views[3].reason == hist[3].reason
    assert hist[0].accepted and hist[1].metrics_valid is not None  # the ledger's own records are untouched


def test_f4_llm_prompt_contains_no_validation_information():
    hist = _history_with_validation_outcomes()
    p = LLMProposer(client=object(), critic_config=Critic().config())
    p.set_search_space(max_lookback=252)
    prompt = p.user_prompt(hist, 5)
    for leak in ("0.4242", "2.5151", "1.6161", "0.7373", "0.97", "rejected: valid", "rejected: corr",
                 "rejected: accepted", "ACCEPTED", "accepted", "min_valid_tstat", "library factor"):
        assert leak not in prompt, leak
    assert "validation IC t-stat" not in prompt and "valid=" not in prompt and "corr=" not in prompt
    # train information the proposer is entitled to is still there
    assert "cleared the train significance gate: 3" in prompt and "t=+3.10" in prompt
    assert "min_tstat" in prompt and "max_lookback" in prompt and "tstat=1" in prompt


def test_f4_proposers_in_the_loop_only_receive_train_views():
    p = _noise_panel(600, 40, seed=1)
    p["returns"] = p["close"].pct_change(fill_method=None)
    train, valid, _ = _split(p)
    spy = ListProposer(["neg(ts_sum(returns, 5))", "ts_rank(volume, 20)", "div(close, open)", "ts_zscore(volume, 20)"])
    loop = ResearchLoop(train, valid, [spy], critic=Critic(min_tstat=-10.0, min_valid_tstat=None, max_corr=0.99),
                        budget=4, round_size=1)
    res = loop.run()
    assert res.ledger.n_valid_looks >= 3                          # the critic did look at validation ...
    seen = [t for h in spy.histories for t in h]
    assert seen and all(t.metrics_valid is None and not t.accepted for t in seen)     # ... the proposer never did
    assert {t.stage for t in seen} <= {"passed_train", "tstat", "coverage", "parse", "scale", "lookback"}
    assert any(t.metrics_valid is not None for t in res.ledger.trials)
    raw = ResearchLoop(train, valid, [ListProposer(["neg(returns)", "div(close, open)"])], budget=2, round_size=1,
                       critic=Critic(min_tstat=-10.0, min_valid_tstat=None, max_corr=0.99), redact_validation=False)
    spy2 = raw.proposers[0]
    raw.run()
    assert any(t.metrics_valid is not None for h in spy2.histories for t in h)        # the switch is real


# --------------------------------------------------------------------------- #
# F7 / F12  deflation on ONE basis; the benchmark's mean is explicit
# --------------------------------------------------------------------------- #
def test_f7_deflated_sharpe_takes_the_trial_mean_explicitly():
    rng = np.random.default_rng(0)
    r = rng.normal(0.0008, 0.01, 750)
    assert S.deflated_sharpe(r, 300, 0.6) == pytest.approx(
        S.probabilistic_sharpe(r, S.expected_max_sharpe(300, 0.6, 0.0)))
    assert S.deflated_sharpe(r, 300, 0.6, mean_trial_sharpes=-1.0) == pytest.approx(
        S.probabilistic_sharpe(r, S.expected_max_sharpe(300, 0.6, -1.0)))
    assert S.deflated_sharpe(r, 300, 0.6, mean_trial_sharpes=-1.0) > S.deflated_sharpe(r, 300, 0.6)


def test_f7_gross_series_against_gross_benchmark_separates_signal_from_noise():
    """Like for like, a real planted signal is NOT deflated away; mixing a net return series with the
    gross benchmark (the old 'empirical V' column) pushed signal and noise to ~0 alike."""
    panel, info = D.make_synthetic_panel(n_assets=120, n_days=1000, seed=3, planted_ic=0.05)
    train, valid, test = D.split_panel(panel, 0.5, 0.75)
    props = [ListProposer([info["expr"]]), RandomGrammarProposer(seed=1)]
    res = ResearchLoop(train, valid, props, critic=Critic(), budget=60, seed=0).run()
    rep = final_evaluation(res.library, test, res.ledger, panel_train=train, panel_valid=valid, loop_result=res,
                           n_boot=100)
    best = rep["best_in_sample_trial"]
    assert rep["deflation"]["basis"] == "gross" and rep["deflation"]["mean_trial_sharpes_used"] == 0.0
    gross = res.trial_returns_train_gross[best["trial_id"]].dropna()
    net = res.trial_returns_train[best["trial_id"]].dropna()
    V = rep["var_trial_sharpes_train"]
    assert best["train_dsr"] == pytest.approx(S.deflated_sharpe(gross, rep["n_trials"], V))
    mixed = S.deflated_sharpe(net, rep["n_trials"], V)            # what the old report printed
    assert mixed <= best["train_dsr"]
    assert S.sharpe(gross) == pytest.approx(best["train_sharpe"]) and best["train_sharpe"] >= S.sharpe(net)
    c = rep["combined"]["test"]
    assert c["dsr_basis"] == "gross" and c["dsr"] <= c["psr_gross"] + 1e-12 and c["sharpe_gross"] >= c["sharpe"]
    assert "gross" in rep["verdict"].lower()                      # the verdict names the basis of its DSR
    # the net basis is still available and uses the net mean of the trial Sharpes
    led2 = TrialLedger(None)
    res2 = ResearchLoop(train, valid, [RandomGrammarProposer(seed=1)], critic=Critic(), budget=40, ledger=led2).run()
    rep2 = final_evaluation(res2.library, test, led2, panel_train=train, panel_valid=valid, loop_result=res2,
                            n_boot=50, basis="net")
    assert rep2["deflation"]["basis"] == "net"
    assert rep2["deflation"]["mean_trial_sharpes_used"] == pytest.approx(led2.sharpe_mean("train", "ls_sharpe"))
    assert rep2["best_in_sample_trial"]["train_sharpe"] == pytest.approx(
        max(t.train("ls_sharpe") for t in led2.eligible_trials()))
    with pytest.raises(ValueError):
        final_evaluation(res2.library, test, led2, basis="mixed", force=True)


# --------------------------------------------------------------------------- #
# F9  CSCV PBO is biased for adaptive searches; hold-out PBO is not
# --------------------------------------------------------------------------- #
def _adaptive_noise(seed, t_is=400, t_oos=200, n_seed=20, n_gen=4, n_kids=20):
    """Hill-climbing on pure noise: each generation clones the in-sample best with fresh noise."""
    rng = np.random.default_rng(seed)
    is_r = rng.normal(0, 0.01, (t_is, n_seed))
    oos_r = rng.normal(0, 0.01, (t_oos, n_seed))
    for _ in range(n_gen):
        sr = is_r.mean(0) / is_r.std(0, ddof=1)
        b = int(np.argmax(sr))
        is_r = np.column_stack([is_r, 0.8 * is_r[:, [b]] + 0.6 * rng.normal(0, 0.01, (t_is, n_kids))])
        oos_r = np.column_stack([oos_r, 0.8 * oos_r[:, [b]] + 0.6 * rng.normal(0, 0.01, (t_oos, n_kids))])
    return is_r, oos_r


def test_f9_holdout_pbo_is_centred_under_adaptive_search_on_noise():
    hold, rank = [], []
    for seed in range(60):
        is_r, oos_r = _adaptive_noise(seed)
        r = S.pbo_holdout(is_r, oos_r, n_blocks=10)
        hold.append(float(r))
        rank.append(r.oos_rank_full)
        assert 0.0 <= float(r) <= 1.0 and r.n_strategies == is_r.shape[1]
    assert 0.38 < np.mean(hold) < 0.62                            # noise is called noise: ~ one half
    assert 0.38 < np.mean(rank) < 0.62                            # the pick is a median strategy out of sample


def test_f9_holdout_pbo_is_low_for_a_real_edge_and_validates_input():
    rng = np.random.default_rng(1)
    is_r, oos_r = rng.normal(0, 0.01, (400, 40)), rng.normal(0, 0.01, (200, 40))
    is_r[:, 7] += 0.003
    oos_r[:, 7] += 0.003
    r = S.pbo_holdout(is_r, oos_r)
    assert r.is_best == 7 and float(r) <= 0.2 and r.oos_rank_full > 0.9 and r.oos_sharpe_full > 2
    assert r.prob_oos_loss <= 0.3 and r.is_sharpe > 3
    with pytest.raises(ValueError):
        S.pbo_holdout(is_r, oos_r[:, :10])
    assert math.isnan(float(S.pbo_holdout(is_r[:, :1], oos_r[:, :1])))
    assert math.isnan(float(S.pbo_holdout(is_r, oos_r[:5])))


# --------------------------------------------------------------------------- #
# F11  rank-equivalent rewrites consumed budget; effective N hid them
# --------------------------------------------------------------------------- #
def test_f11_rank_equivalent_signals_are_free_and_mirrors_are_tagged():
    train, valid, _ = _split(_noise_panel(600, 40, seed=4))
    base = "neg(ts_sum(returns, 5))"
    exprs = [base,
             f"cs_rank({base})", f"cs_zscore({base})", f"mul({base}, 3)", f"cs_demean({base})",   # same ranks
             "ts_sum(returns, 5)",                                 # exact mirror image
             "cs_rank(ts_sum(returns, 5))",                        # same ranks as the mirror
             "neg(ts_sum(returns, 6))"]                            # a genuinely different signal
    led = TrialLedger(None)
    res = ResearchLoop(train, valid, [ListProposer(exprs)], budget=3, ledger=led).run()
    by = {t.expr: t for t in led.trials}
    for e in exprs[1:5]:
        assert by[e].stage == "duplicate_signal" and by[e].same_signal_as == by[base].trial_id, e
        assert by[e].metrics_train is None
    mirror = by["ts_sum(returns, 5)"]
    assert mirror.evaluated and mirror.mirror_of == by[base].trial_id and mirror.same_signal_as is None
    assert by["cs_rank(ts_sum(returns, 5))"].same_signal_as == mirror.trial_id
    assert by["neg(ts_sum(returns, 6))"].evaluated and by["neg(ts_sum(returns, 6))"].mirror_of is None
    # the budget of 3 counted trials bought 3 distinct backtests; 5 rewrites were logged and cost nothing
    assert res.stopped == "budget" and led.n_trials == 3 and led.n_records == 8
    assert led.n_signal_duplicates == 5 and led.n_mirrors == 1 and led.n_distinct_signals == 2
    assert mirror.train("ls_sharpe_gross") == pytest.approx(-by[base].train("ls_sharpe_gross"), abs=1e-9)
    off = ResearchLoop(train, valid, [ListProposer(exprs[:3])], budget=3, dedupe_signals=False).run()
    assert off.ledger.n_trials == 3 and off.ledger.n_signal_duplicates == 0


def test_f11_effective_n_counts_a_trial_and_its_mirror_once():
    rng = np.random.default_rng(5)
    base = rng.normal(0, 0.01, (750, 40))
    mat = np.column_stack([base, -base, base[:, :20] + 1e-4 * rng.normal(0, 0.01, (750, 20))])
    assert S.effective_n_trials(mat) == pytest.approx(40, rel=0.15)
    assert S.effective_n_trials(mat, method="avg_corr") > 80      # the old formula: mirrors cancel in the mean
    assert S.effective_n_trials(base) == pytest.approx(40, rel=0.1)
