"""Tests for aqr.agents: ledger, critic, library, proposers, orchestrator.

The DSL / backtest / data modules are written by another builder; tests that
need them are skipped if they are not importable.
"""
import inspect
import json
import math
import os
import sys
import types

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from aqr import stats as S  # noqa: E402
from aqr.agents import (CLASSIC_FACTORS, ClassicFactorProposer, Critic, EvolutionaryProposer,  # noqa: E402
                        FactorLibrary, LLMProposer, RandomGrammarProposer, ResearchLoop, Trial, TrialLedger,
                        concat_panels, final_evaluation, format_report, signal_correlation)
from aqr.agents.orchestrator import _signal_on  # noqa: E402
from aqr.agents.proposers import _strip_neg  # noqa: E402


def _real():
    """(dsl, evaluate_factor) from the other builder's modules, or skip."""
    dsl = pytest.importorskip("aqr.dsl")
    bt = pytest.importorskip("aqr.backtest")
    return dsl, bt.evaluate_factor


def make_panel(n_days=600, n_assets=60, seed=0, planted=0.0):
    """Random-walk OHLCV panel.  ``planted`` > 0 makes yesterday's volume shock
    predict returns two days ahead (so volume-based factors have real IC)."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2015-01-01", periods=n_days)
    cols = [f"S{i:03d}" for i in range(n_assets)]
    vol_shock = rng.standard_normal((n_days, n_assets))
    eps = rng.standard_normal((n_days, n_assets))
    ret = 0.02 * eps
    if planted:
        ret[2:] += 0.02 * planted * vol_shock[:-2]
    close = 50 * np.exp(np.cumsum(ret, axis=0))
    spread = np.abs(rng.normal(0, 0.005, (n_days, n_assets)))
    volume = 1e6 * np.exp(0.5 * vol_shock)
    f = lambda a: pd.DataFrame(a, index=idx, columns=cols)  # noqa: E731
    p = {"open": f(close * (1 + rng.normal(0, 0.003, close.shape))), "high": f(close * (1 + spread)),
         "low": f(close * (1 - spread)), "close": f(close), "volume": f(volume)}
    p["returns"] = p["close"].pct_change(fill_method=None)
    return p


def split(p, a=0.6, b=0.8):
    n = len(p["close"])
    cuts = [(0, int(n * a)), (int(n * a), int(n * b)), (int(n * b), n)]
    out = []
    for lo, hi in cuts:
        q = {k: v.iloc[lo:hi] for k, v in p.items() if k != "returns"}
        q["returns"] = q["close"].pct_change(fill_method=None)
        out.append(q)
    return out


class ListProposer:
    """Deterministic proposer: emits a fixed list once."""

    def __init__(self, exprs, name="list"):
        self.name, self.exprs, self.calls = name, list(exprs), 0

    def propose(self, history, n):
        self.calls += 1
        out, self.exprs = self.exprs[:n], self.exprs[n:]
        return out


def mk_trial(expr, t=0.0, sharpe=0.0, accepted=False, stage="tstat", **kw):
    m = {"ic_tstat_nw": t, "rank_ic_mean": t / 100, "ls_sharpe": sharpe, "ls_sharpe_gross": sharpe + 0.2,
         "turnover": 0.3, "coverage": 0.9, "n_days": 500}
    return Trial(expr=expr, canonical=expr, metrics_train=m, accepted=accepted, stage=stage, **kw)


# ------------------------------------------------------------------ Trial ---
def test_trial_record_is_json_safe_and_roundtrips():
    m = {"ls_sharpe": np.float64(1.5), "ic_mean": float("nan"), "n_days": np.int64(10),
         "ls_returns": pd.Series([0.1, 0.2]), "coverage": 0.9}
    t = Trial(expr="neg(close)", canonical="neg(close)", metrics_train=m, accepted=True, reason="ok",
              round=2, proposer="p", stage="accepted", complexity=2)
    rec = t.to_record()
    s = json.dumps(rec, allow_nan=False)           # strict JSON: no NaN, no Series
    assert "ls_returns" not in rec["metrics_train"] and rec["metrics_train"]["ic_mean"] is None
    back = Trial.from_record(json.loads(s))
    assert (back.expr, back.accepted, back.round, back.proposer, back.stage) == ("neg(close)", True, 2, "p", "accepted")
    assert back.train("ls_sharpe") == 1.5 and math.isnan(back.train("ic_mean")) and math.isnan(back.train("nope"))
    assert t.evaluated and not Trial(expr="x").evaluated


# ----------------------------------------------------------------- Ledger ---
def test_ledger_is_append_only_jsonl_and_counts_every_trial(tmp_path):
    path = tmp_path / "ledger.jsonl"
    led = TrialLedger(str(path))
    led.append(mk_trial("a", t=3.0, sharpe=1.0, accepted=True, stage="accepted"))
    led.append(mk_trial("b", t=0.1, sharpe=-0.5))
    led.append(Trial(expr="bad((", stage="parse", reason="unparsable"))
    led.append(Trial(expr="a", canonical="a", stage="duplicate", reason="duplicate of an earlier trial"))
    # flushed immediately: readable while the ledger is still open
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    assert [r["expr"] for r in lines] == ["a", "b", "bad((", "a"]
    assert [r["trial_id"] for r in lines] == [0, 1, 2, 3]
    assert led.n_records == 4 and led.n_trials == 3          # rejected + unparsable count, duplicate doesn't
    assert led.n_evaluated == 2 and led.n_accepted == 1
    assert led.seen("a") and not led.seen("zzz")
    assert led.sharpe_variance() == pytest.approx(np.var([1.0, -0.5], ddof=1))
    assert led.sharpe_variance("train", "ls_sharpe_gross") == pytest.approx(np.var([1.2, -0.3], ddof=1))
    assert led.best_trial().expr == "a"
    assert led.summary()["by_stage"] == {"accepted": 1, "tstat": 1, "parse": 1, "duplicate": 1}
    assert len(led.to_frame()) == 4
    led.close()

    # re-opening appends (earlier trials keep counting) and never rewrites history
    before = path.read_text()
    led2 = TrialLedger(str(path))
    assert led2.n_trials == 3 and led2.seen("b")
    led2.append(mk_trial("c", sharpe=2.0))
    led2.close()
    after = path.read_text()
    assert after.startswith(before) and len(after.splitlines()) == 5
    assert TrialLedger.load(str(path)).n_trials == 4


def test_ledger_fresh_mode_rotates_instead_of_deleting(tmp_path):
    path = tmp_path / "ledger.jsonl"
    led = TrialLedger(str(path))
    led.append(mk_trial("a"))
    led.close()
    led2 = TrialLedger(str(path), mode="fresh")
    assert led2.n_trials == 0
    led2.close()
    baks = [p for p in os.listdir(tmp_path) if p.endswith(".bak")]
    assert len(baks) == 1 and '"expr": "a"' in (tmp_path / baks[0]).read_text()


def test_ledger_variance_needs_two_trials_and_test_flag_persists(tmp_path):
    path = tmp_path / "l.jsonl"
    led = TrialLedger(str(path))
    assert math.isnan(led.sharpe_variance())
    led.append(mk_trial("a", sharpe=1.0))
    assert math.isnan(led.sharpe_variance())
    assert not led.test_touched
    led.mark_test_touched(note="x")
    led.close()
    assert TrialLedger(str(path)).test_touched


# ----------------------------------------------------------------- Critic ---
def test_critic_syntax_gates():
    dsl, _ = _real()
    c = Critic(max_complexity=5)
    v, node, canon, cx = c.check_syntax("this is not ( valid")
    assert not v and v.stage == "parse" and node is None and "unparsable" in v.reason
    assert c.check_syntax("")[0].stage == "parse"
    assert c.check_syntax("foo(close, 5)")[0].stage == "parse"           # unknown op
    v, node, canon, cx = c.check_syntax("cs_rank(neg(ts_delta(log(close), 5)))")
    assert v and canon == dsl.to_str(dsl.parse(canon)) and cx <= 5
    big = "add(add(add(close, open), add(high, low)), add(add(volume, returns), add(close, open)))"
    v, _, _, cx = c.check_syntax(big)
    assert not v and v.stage == "complexity" and cx > 5
    # scale gate: a signal that depends on a price / volume LEVEL is rejected before any backtest
    v, node, canon, cx = c.check_syntax("cs_rank(neg(ts_delta(close, 5)))")
    assert not v and v.stage == "scale" and "scale-free" in v.reason and node is not None
    assert Critic(max_complexity=5, require_scale_free=False).check_syntax("cs_rank(neg(ts_delta(close, 5)))")[0]
    # lookback gate: the critic's own limit and the caller's (the loop's burn-in); the tighter one wins
    mom = "div(ts_delay(close, 21), ts_delay(close, 252))"
    assert c.check_syntax(mom)[0] and dsl.lookback(mom) == 252
    v = c.check_syntax(mom, max_lookback=180)[0]
    assert not v and v.stage == "lookback" and "252" in v.reason
    assert Critic(max_lookback=100).check_syntax(mom)[0].stage == "lookback"
    assert Critic(max_lookback=100).check_syntax("ts_mean(returns, 100)", max_lookback=252)[0]
    assert {"require_scale_free", "max_lookback"} <= set(c.config())


def test_critic_train_and_valid_gates():
    c = Critic(min_coverage=0.5, min_tstat=2.0, max_corr=0.7, min_valid_tstat=1.0)
    ok = {"coverage": 0.9, "ic_tstat_nw": 3.0}
    assert c.check_train(None, ok, None)
    assert c.check_train(None, {"coverage": 0.2, "ic_tstat_nw": 9.0}, None).stage == "coverage"
    assert c.check_train(None, {"coverage": 0.9, "ic_tstat_nw": 1.99}, None).stage == "tstat"
    # one-sided: a strongly NEGATIVE IC is rejected (negation must be proposed as its own trial)
    assert c.check_train(None, {"coverage": 0.9, "ic_tstat_nw": -8.0}, None).stage == "tstat"
    assert c.check_train(None, {"coverage": 0.9, "ic_tstat_nw": float("nan")}, None).stage == "tstat"
    # fallback t-stat from IR * sqrt(n)
    assert c.check_train(None, {"coverage": 0.9, "rank_ic_ir": 0.2, "n_days": 400}, None)
    assert c.check_valid({"ic_tstat_nw": 1.5}) and c.check_valid({"ic_tstat_nw": 1.5}).stage == "accepted"
    assert c.check_valid({"ic_tstat_nw": 0.5}).stage == "valid"
    assert c.check_valid(None).stage == "valid"
    assert Critic(min_valid_tstat=None).check_valid(None)


def test_critic_correlation_gate_uses_library():
    rng = np.random.default_rng(0)
    idx = pd.bdate_range("2020-01-01", periods=120)
    base = pd.DataFrame(rng.standard_normal((120, 40)), index=idx)
    lib = FactorLibrary()
    lib.add("base", base, {"rank_ic_mean": 0.03})
    c = Critic(max_corr=0.7)
    m = {"coverage": 1.0, "ic_tstat_nw": 5.0}
    near = base + 0.1 * rng.standard_normal(base.shape)
    v = c.check_train(near, m, lib)
    assert not v and v.stage == "corr" and v.corr_with == "base" and v.max_corr > 0.9
    assert c.check_train(-near, m, lib).stage == "corr"          # |corr|: mirror image is redundant too
    indep = pd.DataFrame(rng.standard_normal((120, 40)), index=idx)
    v = c.check_train(indep, m, lib)
    assert v and v.max_corr < 0.2


# ---------------------------------------------------------------- Library ---
def test_signal_correlation_known_values():
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2020-01-01", periods=300)
    a = pd.DataFrame(rng.standard_normal((300, 50)), index=idx)
    b = pd.DataFrame(rng.standard_normal((300, 50)), index=idx)
    assert signal_correlation(a, a) == pytest.approx(1.0)
    assert signal_correlation(a, -a) == pytest.approx(-1.0)
    assert signal_correlation(a, np.exp(a)) == pytest.approx(1.0)       # rank-based: monotone invariant
    assert abs(signal_correlation(a, b)) < 0.05
    mix = 0.6 * a + 0.8 * b                                              # pearson .6 -> spearman ~ .58
    assert signal_correlation(a, mix) == pytest.approx(6 / math.pi * math.asin(0.3), abs=0.03)
    holes = a.mask(rng.random(a.shape) < 0.3)
    assert signal_correlation(holes, a) == pytest.approx(1.0)
    assert math.isnan(signal_correlation(a, a * np.nan))


def test_library_weights_combination_and_matrix():
    rng = np.random.default_rng(2)
    idx = pd.bdate_range("2020-01-01", periods=50)
    s1 = pd.DataFrame(rng.standard_normal((50, 20)), index=idx)
    s2 = pd.DataFrame(rng.standard_normal((50, 20)), index=idx)
    lib = FactorLibrary()
    lib.add("f1", s1, {"rank_ic_mean": 0.03, "ls_returns": pd.Series(rng.standard_normal(50), index=idx)})
    lib.add("f2", s2, {"rank_ic_mean": 0.01, "ls_returns": pd.Series(rng.standard_normal(50), index=idx)})
    with pytest.raises(ValueError):
        lib.add("f1", s1, {})
    assert lib.weights("equal") == {"f1": 0.5, "f2": 0.5}
    w = lib.weights("ic")
    assert w["f1"] == pytest.approx(0.75) and w["f2"] == pytest.approx(0.25)
    cm = lib.correlation_matrix()
    assert cm.shape == (2, 2) and cm.loc["f1", "f1"] == 1.0 and cm.loc["f1", "f2"] == cm.loc["f2", "f1"]
    assert lib.returns_correlation_matrix().shape == (2, 2)
    comb = FactorLibrary.combine_signals({"f1": s1, "f2": s2}, lib.weights("equal"))
    expected = 0.5 * (s1.rank(axis=1, pct=True) - 0.5) + 0.5 * (s2.rank(axis=1, pct=True) - 0.5)
    pd.testing.assert_frame_equal(comb, expected)
    # a name missing in one factor falls back to the other; missing in both -> NaN
    s1n = s1.copy(); s1n.iloc[:, 0] = np.nan
    s2n = s2.copy(); s2n.iloc[:, :2] = np.nan
    c2 = FactorLibrary.combine_signals({"f1": s1n, "f2": s2n}, {"f1": 0.5, "f2": 0.5})
    assert c2.iloc[:, 0].isna().all()
    assert np.allclose(c2.iloc[:, 1], (s1n.rank(axis=1, pct=True) - 0.5).iloc[:, 1])
    # negative-IC members get zero weight; all-nonpositive falls back to equal
    lib2 = FactorLibrary(); lib2.add("a", s1, {"rank_ic_mean": -0.02}); lib2.add("b", s2, {"rank_ic_mean": 0.02})
    assert lib2.weights("ic") == {"a": 0.0, "b": 1.0}
    lib3 = FactorLibrary(); lib3.add("a", s1, {"rank_ic_mean": -0.02})
    assert lib3.weights("ic") == {"a": 1.0}
    with pytest.raises(ValueError):
        FactorLibrary().combine({}, "equal")


# -------------------------------------------------------------- Proposers ---
def test_classic_proposer_emits_parsable_named_factors_once():
    dsl, ef = _real()
    for key in ("short_term_reversal_5d", "momentum_12_1", "low_volatility_60d", "volume_shock_5_60",
                "amihud_illiquidity_21d"):
        assert key in CLASSIC_FACTORS
    p = ClassicFactorProposer()
    first = p.propose([], 5)
    assert len(first) == 5 and first[0] == CLASSIC_FACTORS["short_term_reversal_5d"][0]
    rest = p.propose([], 100)
    assert len(first) + len(rest) == len(CLASSIC_FACTORS) and p.propose([], 5) == []
    panel = make_panel(400, 30)
    for e in first + rest:
        sig = dsl.evaluate(e, panel)                      # every classic parses and evaluates
        assert sig.shape == panel["close"].shape and sig.notna().to_numpy().mean() > 0.2
    # already-tried expressions are not re-proposed
    hist = [Trial(expr=first[0], canonical=dsl.to_str(dsl.parse(first[0])))]
    assert first[0] not in ClassicFactorProposer().propose(hist, 100)


def test_random_proposer_unique_parsable_and_seeded():
    dsl, _ = _real()
    a = RandomGrammarProposer(seed=5).propose([], 25)
    b = RandomGrammarProposer(seed=5).propose([], 25)
    c = RandomGrammarProposer(seed=6).propose([], 25)
    assert a == b and a != c and len(a) == 25 and len(set(a)) == 25
    assert all(dsl.to_str(dsl.parse(e)) == e for e in a)
    hist = [Trial(expr=e, canonical=e) for e in a]
    assert not set(RandomGrammarProposer(seed=5).propose(hist, 25)) & set(a)


def test_evolutionary_proposer_breeds_from_best_train_trials_and_flips_signs():
    dsl, _ = _real()
    evo = EvolutionaryProposer(seed=3)
    cold = evo.propose([], 6)                              # no history -> random fallback
    assert len(cold) == 6 and all(dsl.parse(e) is not None for e in cold)
    hist = [mk_trial("ts_mean(volume, 5)", t=4.0), mk_trial("ts_delta(close, 5)", t=-6.0),
            mk_trial("neg(ts_std(returns, 20))", t=-3.0), mk_trial("ts_sum(returns, 10)", t=0.2),
            Trial(expr="broken((", stage="parse")]
    kids = EvolutionaryProposer(seed=3).propose(hist, 12)
    assert len(kids) == 12 and len(set(kids)) == 12
    assert all(dsl.to_str(dsl.parse(k)) == k for k in kids)
    assert not set(kids) & {t.expr for t in hist}
    assert "neg(ts_delta(close, 5))" in kids               # sign flip of the strongly negative parent
    assert "ts_std(returns, 20)" in kids                   # neg(X) flips back to X, not neg(neg(X))
    assert _strip_neg("neg(add(a, b))") == "add(a, b)" and _strip_neg("neg(a) ") == "a"
    assert _strip_neg("add(neg(a), b)") is None and _strip_neg("neg(a), neg(b)") is None
    # valid metrics are never used as fitness: a trial with only valid metrics is not a parent
    only_valid = [Trial(expr="ts_max(high, 9)", canonical="ts_max(high, 9)", metrics_valid={"ic_tstat_nw": 99.0})]
    assert EvolutionaryProposer(seed=1)._pool(only_valid) == []


class _Block:
    def __init__(self, text):
        self.type, self.text = "text", text


class _Resp:
    def __init__(self, text, stop_reason="end_turn"):
        self.content = [types.SimpleNamespace(type="thinking", thinking=""), _Block(text)]
        self.stop_reason = stop_reason
        self.usage = types.SimpleNamespace(input_tokens=100, output_tokens=50)


class _FakeMessages:
    def __init__(self, outer, text=None, exc=None, stop_reason="end_turn"):
        self.outer, self.text, self.exc, self.stop_reason = outer, text, exc, stop_reason

    def create(self, **kwargs):
        self.outer.calls.append(kwargs)
        if self.exc:
            raise self.exc
        return _Resp(self.text, self.stop_reason)


class FakeClient:
    def __init__(self, text=None, exc=None, stop_reason="end_turn"):
        self.calls = []
        self.messages = _FakeMessages(self, text, exc, stop_reason)
        self.beta = types.SimpleNamespace(messages=self.messages)


def test_llm_proposer_degrades_without_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    p = LLMProposer()
    assert p.model == "claude-opus-5-5" and not p.available
    assert p.propose([mk_trial("neg(close)", t=1.0)], 5) == []
    assert "ANTHROPIC_API_KEY" in p.last_error
    assert p.propose([], 0) == []


def test_llm_proposer_with_fake_client_builds_request_and_parses_json():
    payload = {"expressions": [{"expr": "neg(ts_sum(returns, 5))", "rationale": "reversal"},
                               {"expr": "neg(close)", "rationale": "already tried"},
                               {"expr": "ts_rank(volume, 20)", "rationale": "attention"},
                               {"expr": "div(close, ts_max(high, 60))", "rationale": "nearness to high"}]}
    client = FakeClient(json.dumps(payload))
    p = LLMProposer(client=client, critic_config={"min_tstat": 2.0})
    hist = [mk_trial("neg(close)", t=1.0, sharpe=0.3),
            mk_trial("ts_mean(volume, 5)", t=4.0, sharpe=1.2, accepted=True, stage="accepted"),
            Trial(expr="bad((", stage="parse", reason="unparsable: x")]
    hist[0].metrics_valid = {"ic_tstat_nw": 12.345, "ls_sharpe": 9.876}
    out = p.propose(hist, 2)
    assert out == ["neg(ts_sum(returns, 5))", "ts_rank(volume, 20)"]      # skips seen, respects n
    assert p.last_rationales["ts_rank(volume, 20)"] == "attention" and p.n_calls == 1
    assert p.usage == {"input_tokens": 100, "output_tokens": 50}
    kw = client.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["thinking"] == {"type": "adaptive"}
    assert kw["output_config"]["format"]["type"] == "json_schema" and kw["output_config"]["effort"] == "medium"
    assert kw["betas"] == ["server-side-fallback-2026-07-01"] and kw["fallbacks"] == "default"
    assert "temperature" not in kw and "top_p" not in kw
    assert "ts_corr(x, y, d)" in kw["system"] or "ts_corr(x,y,d)" in kw["system"]   # grammar is in the prompt
    user = kw["messages"][0]["content"]
    assert kw["messages"][0]["role"] == "user" and "exactly 2" in user
    assert "ts_mean(volume, 5)" in user and "unparsable" in user and "min_tstat" in user
    assert "12.345" not in user and "9.876" not in user                   # validation numbers are withheld
    # plain endpoint when fallbacks are switched off
    c2 = FakeClient(json.dumps(payload))
    LLMProposer(client=c2, refusal_fallback=False).propose([], 1)
    assert "betas" not in c2.calls[0] and "fallbacks" not in c2.calls[0]


def test_llm_proposer_survives_errors_refusals_and_garbage():
    p = LLMProposer(client=FakeClient(exc=RuntimeError("boom")))
    assert p.propose([], 3) == [] and "boom" in p.last_error
    p = LLMProposer(client=FakeClient("{}", stop_reason="refusal"))
    assert p.propose([], 3) == [] and "refus" in p.last_error
    p = LLMProposer(client=FakeClient("I cannot think of anything."))
    assert p.propose([], 3) == [] and "no expressions" in p.last_error
    parse = LLMProposer.parse_response_text
    assert parse('```json\n{"expressions": [{"expr": "neg(close)", "rationale": "r"}]}\n```') == [("neg(close)", "r")]
    assert parse('["neg(close)", "abs(returns)"]') == [("neg(close)", ""), ("abs(returns)", "")]
    assert parse("Here you go:\n- neg(close)\n- ts_mean(volume, 5)\nthanks") == [("neg(close)", ""),
                                                                                  ("ts_mean(volume, 5)", "")]
    assert parse("") == []


# ----------------------------------------------------------- Orchestrator ---
def test_loop_never_receives_test_data_by_construction():
    params = inspect.signature(ResearchLoop.__init__).parameters
    assert not [p for p in params if "test" in p.lower()]
    assert "panel_test" in inspect.signature(final_evaluation).parameters


def test_warmup_signals_are_causal():
    """Validation signals computed with train warm-up equal the full-history
    signal and do not change when the future (test) is altered."""
    dsl, _ = _real()
    full = make_panel(500, 25, seed=3)
    train, valid, test = split(full)
    for expr in ("div(ts_delay(close, 21), ts_delay(close, 252))", "neg(ts_std(returns, 60))",
                 "ts_corr(close, volume, 10)", "cs_rank(ts_zscore(volume, 20))"):
        warm = _signal_on(expr, valid, train, dsl)
        ref = dsl.evaluate(expr, full).loc[valid["close"].index]
        pd.testing.assert_frame_equal(warm, ref, check_freq=False)
        cold = dsl.evaluate(expr, valid)
        assert warm.notna().to_numpy().mean() >= cold.notna().to_numpy().mean()
    assert _signal_on("div(ts_delay(close, 21), ts_delay(close, 252))", valid, train, dsl).notna().to_numpy().mean() > 0.9
    both = concat_panels(train, valid)
    assert len(both["close"]) == len(train["close"]) + len(valid["close"])
    pd.testing.assert_frame_equal(both["returns"], both["close"].pct_change(fill_method=None))


def test_loop_records_every_trial_and_respects_budget(tmp_path):
    dsl, ef = _real()
    train, valid, test = split(make_panel(600, 50, seed=1, planted=0.6))
    good = "div(volume, ts_mean(volume, 20))"
    exprs = [good,                            # genuinely predictive on this panel
             "not ( valid",                   # unparsable
             good,                            # exact duplicate
             "div(volume,ts_mean(volume,20))",          # duplicate after canonicalisation
             f"cs_rank({good})",              # same cross-sectional ranks -> the same portfolio: not a new trial
             "div(volume, ts_mean(volume, 21))",        # redundant with the first -> corr gate
             f"neg({good})",                  # mirror image: a real trial, significantly negative -> tstat gate
             "ts_delta(log(close), 3)",       # noise
             "div(ts_delay(close, 21), ts_delay(close, 252))",   # needs 252 days of history, burn-in is 180
             "ts_mean(volume, 5)",            # depends on the volume LEVEL -> scale gate
             "add(add(add(close, open), add(high, low)), add(add(volume, returns), add(close, open)))"]
    seen_cb = []
    led = TrialLedger(str(tmp_path / "ledger.jsonl"))
    loop = ResearchLoop(train, valid, [ListProposer(exprs)], critic=Critic(max_complexity=10, min_tstat=2.0),
                        budget=50, seed=0, ledger=led, on_trial=seen_cb.append)
    assert loop.burn_in == 180 and loop.n_train_eval == 180          # min(252, half of the 360 train rows)
    res = loop.run()
    by_expr = {}
    for t in led.trials:
        by_expr.setdefault(t.expr, t)
    assert len(led.trials) == len(exprs) == len(seen_cb)                 # EVERY proposal is in the ledger
    assert res.stopped == "proposers_exhausted"
    assert by_expr[good].accepted and by_expr[good].stage == "accepted"
    assert by_expr["not ( valid"].stage == "parse" and by_expr["not ( valid"].metrics_train is None
    assert [t.stage for t in led.trials[2:4]] == ["duplicate", "duplicate"]
    dup = by_expr[f"cs_rank({good})"]
    assert dup.stage == "duplicate_signal" and dup.same_signal_as == by_expr[good].trial_id
    assert dup.metrics_train is None and dup.is_duplicate
    assert by_expr["div(volume, ts_mean(volume, 21))"].stage == "corr"
    assert by_expr["div(volume, ts_mean(volume, 21))"].max_corr > 0.7
    mirror = by_expr[f"neg({good})"]
    assert mirror.stage == "tstat" and mirror.train("ic_tstat_nw") < -2
    assert mirror.mirror_of == by_expr[good].trial_id and not mirror.is_duplicate
    assert by_expr["ts_delta(log(close), 3)"].stage in ("tstat", "valid")
    lb = by_expr["div(ts_delay(close, 21), ts_delay(close, 252))"]
    assert lb.stage == "lookback" and lb.metrics_train is None       # rejected BEFORE a backtest, not scored on 7 days
    assert by_expr["ts_mean(volume, 5)"].stage == "scale" and by_expr["ts_mean(volume, 5)"].metrics_train is None
    assert by_expr[exprs[-1]].stage == "complexity" and by_expr[exprs[-1]].metrics_train is None
    assert led.n_trials == len(exprs) - 3 and led.n_records == len(exprs)
    assert led.n_signal_duplicates == 1 and led.n_mirrors == 1
    assert res.library.exprs == [good] and res.n_accepted == 1
    # validation is consulted only for trials that pass every train gate
    assert led.n_valid_looks == sum(1 for t in led.trials if t.stage in ("accepted", "valid"))
    assert by_expr["div(volume, ts_mean(volume, 21))"].metrics_valid is None
    # every backtested trial is scored on the SAME window: the train rows after the burn-in
    scored = train["close"].index[180:]
    assert led.n_evaluated == 4 == led.n_eligible
    for t in led.trials:
        if t.evaluated:
            assert 170 <= t.train("n_days") <= 180
    assert res.trial_returns_train.index.isin(scored).all()
    # trial returns kept for every backtested trial, net and gross (PBO / deflation input)
    assert res.trial_returns_train.shape[1] == led.n_evaluated == res.trial_returns_train_gross.shape[1]
    # on disk: one JSON line per trial + loop events
    recs = [json.loads(x) for x in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert sum(r["type"] == "trial" for r in recs) == len(exprs)
    assert {r["event"] for r in recs if r["type"] == "event"} == {"loop_start", "loop_end"}
    start = next(r for r in recs if r.get("event") == "loop_start")
    assert start["burn_in"] == 180 and start["train_scored_days"] == 180
    assert start["eligibility"] == {"min_coverage": 0.5, "min_days": 90}
    # the eligibility rule travels with the file: a re-loaded ledger measures V over the same pool
    again = TrialLedger.load(str(tmp_path / "ledger.jsonl"))
    assert (again.min_coverage, again.min_days, again.n_eligible) == (0.5, 90, 4)
    assert again.sharpe_variance("train", "ls_sharpe_gross") == pytest.approx(
        led.sharpe_variance("train", "ls_sharpe_gross"))

    budget_loop = ResearchLoop(train, valid, [RandomGrammarProposer(seed=1), EvolutionaryProposer(seed=2)],
                               budget=23, round_size=10)
    r2 = budget_loop.run()
    assert r2.ledger.n_trials == 23 and r2.stopped == "budget"
    assert {t.proposer for t in r2.ledger.trials} == {"random", "evolutionary"}
    # the built-in proposers only emit admissible formulas: nothing is wasted on the scale / lookback gates
    assert not [t for t in r2.ledger.trials if t.stage in ("scale", "lookback", "parse")]


def test_loop_survives_broken_and_empty_proposers(monkeypatch):
    _real()
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    train, valid, _ = split(make_panel(400, 30, seed=2))

    class Boom:
        name = "boom"

        def propose(self, history, n):
            raise RuntimeError("proposer exploded")

    loop = ResearchLoop(train, valid, [Boom(), LLMProposer(), ListProposer(["neg(returns)", "abs(returns)"])],
                        budget=10)
    res = loop.run()
    assert res.ledger.n_trials == 2 and res.stopped == "proposers_exhausted"
    assert any(e["event"] == "proposer_error" and "exploded" in e["error"] for e in res.ledger.events)
    with pytest.raises(ValueError):
        ResearchLoop(train, valid, [])


def test_final_evaluation_touches_test_once_and_reports_raw_vs_deflated():
    _real()
    train, valid, test = split(make_panel(700, 50, seed=4, planted=0.6))
    loop = ResearchLoop(train, valid, [ClassicFactorProposer(), RandomGrammarProposer(seed=1),
                                       EvolutionaryProposer(seed=2)], critic=Critic(min_tstat=2.5), budget=60)
    res = loop.run()
    assert len(res.library) >= 1                             # the planted volume signal is found
    assert not res.ledger.test_touched
    rep = final_evaluation(res.library, test, res.ledger, panel_train=train, panel_valid=valid,
                           loop_result=res, n_boot=200)
    assert res.ledger.test_touched
    with pytest.raises(RuntimeError, match="already been evaluated"):
        final_evaluation(res.library, test, res.ledger)
    assert rep["n_trials"] == 60 == res.ledger.n_trials and rep["n_accepted"] == len(res.library)
    # ONE basis for the deflation: the best trial is picked by GROSS Sharpe among eligible trials, its PSR / DSR
    # use its GROSS returns, and the benchmark uses the variance of the eligible trials' GROSS Sharpes
    elig = res.ledger.eligible_trials()
    V = float(np.var([t.train("ls_sharpe_gross") for t in elig], ddof=1))
    assert rep["deflation"]["basis"] == "gross" and rep["n_eligible"] == len(elig) <= res.ledger.n_evaluated
    assert rep["var_trial_sharpes_train"] == pytest.approx(V)
    assert rep["var_trial_sharpes_train"] == pytest.approx(res.ledger.sharpe_variance("train", "ls_sharpe_gross"))
    assert rep["expected_max_sharpe_null_train"] == pytest.approx(S.expected_max_sharpe(60, V))
    best = rep["best_in_sample_trial"]
    assert best["basis"] == "gross"
    assert best["train_sharpe"] == pytest.approx(max(t.train("ls_sharpe_gross") for t in elig))
    assert best["train_sharpe"] == best["train_sharpe_gross"] >= best["train_sharpe_net"]
    assert best["train_dsr"] <= best["train_psr"]            # deflation can only lower confidence
    ls = res.trial_returns_train_gross[best["trial_id"]].dropna()
    assert S.sharpe(ls) == pytest.approx(best["train_sharpe"])
    assert best["train_psr"] == pytest.approx(S.probabilistic_sharpe(ls, 0.0))
    assert best["train_dsr"] == pytest.approx(S.deflated_sharpe(ls, 60, V))
    c = rep["combined"]
    assert set(c) >= {"weights", "train", "valid", "test", "sharpe_haircut_train_to_test"}
    assert sum(c["weights"].values()) == pytest.approx(1.0)
    for k in ("sharpe", "psr", "dsr", "sharpe_ci95", "n_days", "ic_tstat_nw", "turnover", "sharpe_gross", "psr_gross"):
        assert k in c["test"]
    assert c["test"]["dsr_basis"] == "gross" and c["test"]["sharpe_gross"] >= c["test"]["sharpe"]
    assert c["test"]["dsr"] <= c["test"]["psr_gross"] + 1e-12   # same (gross) series, higher benchmark
    assert c["test"]["sharpe_ci95"][0] <= c["test"]["sharpe"] <= c["test"]["sharpe_ci95"][1]
    assert len(rep["factors"]) == len(res.library)
    f0 = rep["factors"][0]
    assert f0["test_significant_bonferroni"] <= f0["test_significant_bh"] <= f0["test_significant_raw"]
    mt = rep["multiple_testing_train"]
    assert mt["n_tests"] == 60 and mt["n_significant_bonferroni"] <= mt["n_significant_bh"] <= mt["n_significant_raw"]
    assert 0.0 <= rep["pbo_train"] <= 1.0
    json.dumps(rep, default=float)                           # report is serialisable
    text = format_report(rep)
    assert "raw vs deflated" in text and "DSR" in text and best["expr"] in text


def test_pure_noise_search_looks_good_in_sample_but_is_deflated_away():
    """The point of the harness: on a panel with NO signal, automated search still
    produces an impressive-looking best trial; DSR says it is luck and the
    honest test evaluation agrees."""
    _real()
    train, valid, test = split(make_panel(900, 60, seed=11, planted=0.0))
    loop = ResearchLoop(train, valid, [RandomGrammarProposer(seed=7), EvolutionaryProposer(seed=8)],
                        critic=Critic(min_tstat=2.0), budget=150)
    res = loop.run()
    rep = final_evaluation(res.library, test, res.ledger, panel_train=train, panel_valid=valid,
                           loop_result=res, n_boot=200)
    best = rep["best_in_sample_trial"]
    assert best["train_sharpe"] > 1.0                        # apparent alpha from pure search
    assert best["train_psr"] > 0.9                           # ... naively "significant"
    assert best["train_dsr"] < 0.95                          # ... not after deflating for 150 trials
    assert rep["expected_max_sharpe_null_train"] > 1.0
    mt = rep["multiple_testing_train"]
    assert mt["n_significant_raw"] >= 1 and mt["n_significant_bonferroni"] <= 1
    assert len(res.library) <= 3                             # two-stage gate keeps false accepts rare
    if rep["combined"] is not None:                          # whatever slipped through is not significant OOS
        assert rep["combined"]["test"]["psr"] < 0.99
        assert rep["n_factors_test_significant"]["bonferroni"] <= 1
    else:
        assert "No factor survived" in rep["verdict"]


def test_final_evaluation_with_empty_library():
    _real()
    train, valid, test = split(make_panel(400, 30, seed=5))
    res = ResearchLoop(train, valid, [ListProposer(["ts_delta(close, 3)", "bad(("])],
                       critic=Critic(min_tstat=50.0), budget=5).run()
    rep = final_evaluation(res.library, test, res.ledger)
    assert rep["n_accepted"] == 0 and rep["combined"] is None and rep["factors"] == []
    assert rep["n_trials"] == 2 and "No factor survived" in rep["verdict"]
    assert "raw vs deflated" in format_report(rep)
