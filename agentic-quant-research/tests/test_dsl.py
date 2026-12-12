import random
import time

import numpy as np
import pandas as pd
import pytest

from aqr import dsl
from aqr.data import Panel, make_synthetic_panel
from aqr.dsl import DSLError, LEAVES, OPS, Node


# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def panel():
    p, _ = make_synthetic_panel(n_assets=30, n_days=420, seed=11)
    return p


@pytest.fixture(scope="module")
def holey_panel(panel):
    """Same panel with NaN holes and a late-listing ticker (as in real data)."""
    rng = np.random.default_rng(5)
    out = Panel(meta=dict(panel.meta))
    # sparse holes: windows are strict (min_periods == d), so a dense hole pattern
    # would make the 252-day cases all-NaN and the causality check vacuous
    hole = rng.random(panel["close"].shape) < 0.004
    hole[:150, 3] = True  # ticker 3 lists late
    for k in ("open", "high", "low", "close", "volume"):
        out[k] = panel[k].mask(hole)
    out["returns"] = out["close"].pct_change(fill_method=None)
    return out


def _perturb_after(panel, t0, seed=0):
    """Copy of ``panel`` in which EVERY field is replaced by unrelated data on
    all rows strictly after position ``t0`` (rows <= t0 are untouched)."""
    rng = np.random.default_rng(seed)
    out = Panel(meta=dict(getattr(panel, "meta", {})))
    for k, df in panel.items():
        a = df.to_numpy(dtype=float).copy()
        tail = a[t0 + 1:]
        scale = np.nanmedian(np.abs(a)) or 1.0
        if k == "returns":
            new = rng.normal(0.0, 0.05, size=tail.shape)
        else:
            new = scale * np.exp(rng.normal(0.0, 1.0, size=tail.shape))
        new[rng.random(tail.shape) < 0.03] = np.nan
        a[t0 + 1:] = new
        out[k] = pd.DataFrame(a, index=df.index, columns=df.columns)
    return out


def _truncate(panel, t0):
    out = Panel(meta=dict(getattr(panel, "meta", {})))
    for k, df in panel.items():
        out[k] = df.iloc[: t0 + 1]
    return out


# one or more representative expressions per op; every op in OPS must appear
OP_EXPRS = {
    "add": ["add(close, open)", "add(returns, 1)"],
    "sub": ["sub(high, low)", "sub(1, returns)"],
    "mul": ["mul(close, volume)", "mul(returns, 2.5)"],
    "div": ["div(close, open)", "div(volume, sub(close, open))"],
    "neg": ["neg(returns)"],
    "abs": ["abs(returns)"],
    "log": ["log(volume)", "log(returns)"],
    "sign": ["sign(returns)"],
    "ts_mean": ["ts_mean(close, 1)", "ts_mean(close, 10)", "ts_mean(returns, 252)"],
    "ts_std": ["ts_std(returns, 2)", "ts_std(returns, 20)"],
    "ts_sum": ["ts_sum(volume, 5)", "ts_sum(returns, 60)"],
    "ts_min": ["ts_min(low, 7)"],
    "ts_max": ["ts_max(high, 7)"],
    "ts_rank": ["ts_rank(close, 10)", "ts_rank(volume, 60)"],
    "ts_delta": ["ts_delta(close, 1)", "ts_delta(close, 5)"],
    "ts_delay": ["ts_delay(close, 1)", "ts_delay(volume, 21)"],
    "ts_corr": ["ts_corr(close, volume, 10)", "ts_corr(returns, ts_delay(returns, 1), 30)"],
    "ts_zscore": ["ts_zscore(close, 20)", "ts_zscore(volume, 5)"],
    "cs_rank": ["cs_rank(returns)", "cs_rank(ts_delta(close, 5))"],
    "cs_zscore": ["cs_zscore(volume)", "cs_zscore(ts_mean(returns, 5))"],
    "cs_demean": ["cs_demean(returns)", "cs_demean(ts_std(returns, 10))"],
}


def test_every_op_has_a_causality_case():
    assert set(OP_EXPRS) == set(OPS), "add a causality expression for every registered op"
    for op, exprs in OP_EXPRS.items():
        for e in exprs:
            assert dsl.parse(e).op == op


def _assert_causal(expr, panel, t0, seed=0):
    base = dsl.evaluate(expr, panel).to_numpy()
    pert = dsl.evaluate(expr, _perturb_after(panel, t0, seed)).to_numpy()
    # bit-identical up to and including t0 (NaNs must match position-wise too)
    assert np.array_equal(base[: t0 + 1], pert[: t0 + 1], equal_nan=True), (
        f"{expr}: output at or before t0={t0} changed when only data after t0 changed")
    return base, pert


# --------------------------------------------------------------------------- #
# (1) causality: every op, bit-identical prefix under future perturbation
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("op", sorted(OPS))
@pytest.mark.parametrize("which", ["clean", "holey"])
def test_causality_every_op(op, which, panel, holey_panel):
    p = panel if which == "clean" else holey_panel
    T = p["close"].shape[0]
    for expr in OP_EXPRS[op]:
        for t0 in (0, 57, 300, T - 2):
            base, pert = _assert_causal(expr, p, t0, seed=t0)
        # non-vacuous: the perturbation must actually reach the output after t0
        base, pert = _assert_causal(expr, p, 300, seed=99)
        assert not np.array_equal(base[301:], pert[301:], equal_nan=True), (
            f"{expr}: perturbing the future changed nothing -- test would be vacuous")


@pytest.mark.parametrize("op", sorted(OPS))
def test_truncation_invariance_every_op(op, holey_panel):
    """Evaluating on data truncated at t0 gives the same rows as evaluating on
    the full history: the past of a signal never gets revised."""
    for expr in OP_EXPRS[op]:
        full = dsl.evaluate(expr, holey_panel).to_numpy()
        for t0 in (40, 299):
            part = dsl.evaluate(expr, _truncate(holey_panel, t0)).to_numpy()
            assert np.array_equal(full[: t0 + 1], part, equal_nan=True), expr


@pytest.mark.parametrize("leaf", LEAVES)
def test_causality_every_leaf(leaf, holey_panel):
    for expr in (leaf, f"ts_mean({leaf}, 3)", f"cs_rank({leaf})"):
        base, pert = _assert_causal(expr, holey_panel, 200, seed=1)
        assert not np.array_equal(base[201:], pert[201:], equal_nan=True)


def test_causality_fuzz_random_mutated_and_crossed(holey_panel):
    rng = np.random.default_rng(2024)
    exprs = []
    for i in range(120):
        a = dsl.random_expr(rng, max_depth=1 + i % 4)
        b = dsl.random_expr(rng, max_depth=3)
        exprs += [a, dsl.mutate(a, rng), dsl.crossover(a, b, rng)]
    T = holey_panel["close"].shape[0]
    for i, node in enumerate(exprs):
        t0 = int(rng.integers(1, T - 1))
        _assert_causal(dsl.to_str(node), holey_panel, t0, seed=i)


def test_returns_leaf_fallback_is_causal(panel):
    """A panel without a 'returns' key derives returns from close causally."""
    p = Panel({k: v for k, v in panel.items() if k != "returns"})
    out = dsl.evaluate("returns", p)
    expected = panel["close"].pct_change(fill_method=None)
    np.testing.assert_allclose(out.to_numpy()[1:], expected.to_numpy()[1:], rtol=1e-12)
    assert out.iloc[0].isna().all()


# --------------------------------------------------------------------------- #
# semantics
# --------------------------------------------------------------------------- #
def test_output_shape_and_labels(panel):
    out = dsl.evaluate("cs_rank(neg(ts_delta(close, 5)))", panel)
    assert isinstance(out, pd.DataFrame)
    assert out.index.equals(panel["close"].index)
    assert out.columns.equals(panel["close"].columns)
    assert out.iloc[:5].isna().all().all()  # needs 5 days of history
    assert out.iloc[5:].notna().all().all()


def test_ts_ops_match_reference(panel):
    c = panel["close"]
    r = panel["returns"]
    v = panel["volume"]
    ref = {
        "ts_mean(close, 10)": c.rolling(10).mean(),
        "ts_sum(returns, 5)": r.rolling(5).sum(),
        "ts_std(returns, 20)": r.rolling(20).std(),
        "ts_min(close, 7)": c.rolling(7).min(),
        "ts_max(close, 7)": c.rolling(7).max(),
        "ts_delay(close, 3)": c.shift(3),
        "ts_delta(close, 3)": c - c.shift(3),
        "ts_zscore(close, 20)": (c - c.rolling(20).mean()) / c.rolling(20).std(),
        "ts_corr(close, volume, 15)": c.rolling(15).corr(v),
    }
    for expr, expected in ref.items():
        got = dsl.evaluate(expr, panel)
        np.testing.assert_allclose(got.to_numpy(), expected.to_numpy(), rtol=1e-6, atol=1e-9,
                                   equal_nan=True, err_msg=expr)


def test_ts_rank_definition(panel):
    c = panel["close"].to_numpy()
    got = dsl.evaluate("ts_rank(close, 10)", panel).to_numpy()
    t, j = 123, 4
    win = c[t - 9: t + 1, j]
    assert got[t, j] == pytest.approx((win <= win[-1]).sum() / 10.0)
    assert np.nanmin(got) > 0 and np.nanmax(got) <= 1.0
    assert np.isnan(got[:9]).all()


def test_full_window_required(panel):
    got = dsl.evaluate("ts_mean(close, 60)", panel)
    assert got.iloc[:59].isna().all().all()
    assert got.iloc[59:].notna().all().all()


def test_cs_ops(panel):
    r = panel["returns"]
    rank = dsl.evaluate("cs_rank(returns)", panel)
    assert rank.iloc[0].isna().all()
    body = rank.iloc[1:]
    n = r.shape[1]
    assert np.allclose(body.max(axis=1), 1.0)
    assert np.allclose(body.min(axis=1), 1.0 / n)
    z = dsl.evaluate("cs_zscore(returns)", panel).iloc[1:]
    assert np.allclose(z.mean(axis=1), 0.0, atol=1e-10)
    assert np.allclose(z.std(axis=1, ddof=1), 1.0, atol=1e-10)
    dm = dsl.evaluate("cs_demean(returns)", panel).iloc[1:]
    assert np.allclose(dm.mean(axis=1), 0.0, atol=1e-12)
    np.testing.assert_allclose(dm.to_numpy(), r.iloc[1:].sub(r.iloc[1:].mean(axis=1), axis=0).to_numpy(),
                               atol=1e-12)


def test_safe_ops_never_emit_inf(panel):
    for expr in ("div(close, sub(close, close))", "log(sub(close, close))", "div(1, 0)",
                 "log(0)", "div(returns, ts_delta(volume, 1))", "ts_zscore(sub(close, close), 5)",
                 "ts_corr(close, mul(close, 2), 10)", "ts_std(close, 1)"):
        out = dsl.evaluate(expr, panel).to_numpy()
        assert not np.isinf(out).any(), expr
    assert dsl.evaluate("div(close, sub(close, close))", panel).isna().all().all()
    assert dsl.evaluate("log(sub(close, close))", panel).isna().all().all()
    # log is log(|x|): defined for negative inputs
    neg = dsl.evaluate("log(neg(close))", panel)
    np.testing.assert_allclose(neg.to_numpy(), np.log(panel["close"].to_numpy()))
    # perfectly collinear series -> correlation exactly +1 where defined
    corr = dsl.evaluate("ts_corr(close, mul(close, 2), 10)", panel).to_numpy()
    assert np.nanmax(np.abs(corr - 1.0)) < 1e-6


def test_constants_and_vwap(panel):
    out = dsl.evaluate("add(1, 2)", panel)
    assert out.shape == panel["close"].shape and (out == 3.0).all().all()
    vw = dsl.evaluate("vwap_proxy", panel)
    exp = (panel["high"] + panel["low"] + panel["close"]) / 3.0
    np.testing.assert_allclose(vw.to_numpy(), exp.to_numpy())
    half = dsl.evaluate("mul(close, 0.5)", panel)
    np.testing.assert_allclose(half.to_numpy(), 0.5 * panel["close"].to_numpy())


def test_evaluate_accepts_node_and_str(panel):
    s = "cs_rank(ts_mean(returns, 5))"
    a = dsl.evaluate(s, panel)
    b = dsl.evaluate(dsl.parse(s), panel)
    pd.testing.assert_frame_equal(a, b)


def test_evaluate_does_not_mutate_panel(panel):
    before = {k: v.copy() for k, v in panel.items()}
    dsl.evaluate("cs_zscore(div(ts_delta(close, 3), ts_std(returns, 20)))", panel)
    for k in before:
        pd.testing.assert_frame_equal(before[k], panel[k])


# --------------------------------------------------------------------------- #
# parsing / printing
# --------------------------------------------------------------------------- #
def test_parse_structure():
    n = dsl.parse("cs_rank(neg(ts_delta(close, 5)))")
    assert n.op == "cs_rank"
    assert n.args[0].op == "neg"
    inner = n.args[0].args[0]
    assert inner.op == "ts_delta" and inner.window == 5 and inner.args[0].op == "close"
    assert dsl.complexity(n) == 4
    assert dsl.depth(n) == 3
    assert dsl.complexity("close") == 1
    assert dsl.complexity("div(ts_mean(volume,5), ts_mean(volume,60))") == 5
    assert dsl.leaves_used("div(ts_mean(volume,5), ts_mean(close,60))") == {"volume", "close"}


def test_to_str_canonical_and_roundtrip():
    s = "  DIV( ts_mean(volume,5),ts_mean( volume , 60 ) ) "
    canon = dsl.to_str(dsl.parse(s))
    assert canon == "div(ts_mean(volume, 5), ts_mean(volume, 60))"
    assert dsl.to_str(dsl.parse(canon)) == canon
    # commutative ops canonicalise argument order; non-commutative ones do not
    assert dsl.to_str("add(open, close)") == dsl.to_str("add(close, open)")
    assert dsl.to_str("mul(volume, close)") == dsl.to_str("mul(close, volume)")
    assert dsl.to_str("ts_corr(volume, close, 10)") == dsl.to_str("ts_corr(close, volume, 10)")
    assert dsl.to_str("sub(open, close)") != dsl.to_str("sub(close, open)")
    assert dsl.to_str("div(open, close)") != dsl.to_str("div(close, open)")
    # numbers
    assert dsl.to_str("mul(close, 2.0)") == "mul(2, close)"
    assert dsl.to_str("add(close, -0.5)") == "add(-0.5, close)"
    assert dsl.to_str("sub(close, 1e-3)") == "sub(close, 0.001)"
    assert dsl.to_str("ts_mean(close, 5.0)") == "ts_mean(close, 5)"


def test_roundtrip_preserves_values(panel):
    rng = np.random.default_rng(7)
    for _ in range(40):
        node = dsl.random_expr(rng, 3)
        s = dsl.to_str(node)
        again = dsl.parse(s)
        assert dsl.to_str(again) == s
        a = dsl.evaluate(node, panel).to_numpy()
        b = dsl.evaluate(again, panel).to_numpy()
        np.testing.assert_allclose(a, b, rtol=1e-9, atol=1e-12, equal_nan=True)


@pytest.mark.parametrize("bad", [
    "", "   ", "close(", "foo(close)", "bar", "ts_mean(close)", "ts_mean(close, 0)",
    "ts_mean(close, 253)", "ts_mean(close, 2.5)", "ts_mean(close, volume)", "ts_mean(close, -5)",
    "add(close)", "add(close, open, high)", "neg(close, open)", "cs_rank()", "close open",
    "cs_rank(close))", "cs_rank((close))", "add(close, open", "close + open", "ts_corr(close, volume)",
    "__import__('os').system('true')", "cs_rank", "close(5)", "ts_mean(close, 5,)", "add(,close)",
    "ts_delay(close, 1e400)", "mul(close, nan)", "x" * 5000, "neg(" * 200 + "close" + ")" * 200,
])
def test_parse_rejects_invalid(bad):
    with pytest.raises(DSLError):
        dsl.parse(bad)


def test_parse_rejects_non_string():
    for bad in (None, 5, 3.2, ["close"]):
        with pytest.raises(DSLError):
            dsl.parse(bad)
    with pytest.raises(DSLError):
        dsl.parse(Node("ts_mean", (Node("close"),), 0))
    with pytest.raises(DSLError):
        dsl.parse(Node("nope", (Node("close"),)))


def test_dsl_error_is_value_error():
    assert issubclass(DSLError, ValueError)


def test_window_bounds_accepted():
    assert dsl.parse("ts_mean(close, 1)").window == 1
    assert dsl.parse("ts_mean(close, 252)").window == 252


def test_ops_registry_matches_contract():
    expected = {"add", "sub", "mul", "div", "neg", "abs", "log", "sign", "ts_mean", "ts_std",
                "ts_sum", "ts_min", "ts_max", "ts_rank", "ts_delta", "ts_delay", "ts_corr",
                "ts_zscore", "cs_rank", "cs_zscore", "cs_demean"}
    assert set(OPS) == expected
    assert set(LEAVES) == {"open", "high", "low", "close", "volume", "returns", "vwap_proxy"}
    for name, spec in OPS.items():
        assert spec.name == name and callable(spec.fn)
    text = dsl.grammar_description()
    for name in expected:
        assert name in text


# --------------------------------------------------------------------------- #
# random search primitives
# --------------------------------------------------------------------------- #
def _valid(node):
    s = dsl.to_str(node)
    again = dsl.parse(s)
    assert dsl.to_str(again) == s
    assert dsl.leaves_used(node), f"{s} references no data"
    return s


def test_random_expr_valid_bounded_and_deterministic():
    for max_depth in range(0, 6):
        rng = np.random.default_rng(max_depth)
        for _ in range(200):
            node = dsl.random_expr(rng, max_depth)
            _valid(node)
            assert dsl.depth(node) <= max_depth
    a = [dsl.to_str(dsl.random_expr(np.random.default_rng(3), 4)) for _ in range(3)]
    assert len(set(a)) == 1
    r1, r2 = np.random.default_rng(9), np.random.default_rng(9)
    assert [dsl.to_str(dsl.random_expr(r1, 3)) for _ in range(30)] == \
           [dsl.to_str(dsl.random_expr(r2, 3)) for _ in range(30)]
    rng = np.random.default_rng(0)
    assert len({dsl.to_str(dsl.random_expr(rng, 3)) for _ in range(200)}) > 100  # diverse


def test_random_search_accepts_stdlib_random_and_seeds():
    rng = random.Random(4)
    a = dsl.random_expr(rng, 3)
    _valid(a)
    _valid(dsl.mutate(a, rng))
    _valid(dsl.crossover(a, dsl.random_expr(rng, 3), rng))
    _valid(dsl.random_expr(12, 3))
    _valid(dsl.mutate("cs_rank(close)", 5))


def test_mutate_valid_and_different():
    rng = np.random.default_rng(1)
    changed = 0
    for i in range(300):
        node = dsl.random_expr(rng, 1 + i % 4)
        m = dsl.mutate(node, rng)
        _valid(m)
        assert dsl.complexity(m) <= 40
        changed += dsl.to_str(m) != dsl.to_str(node)
    assert changed >= 295
    # accepts strings; does not modify its input
    src = dsl.parse("cs_rank(neg(ts_delta(close, 5)))")
    before = dsl.to_str(src)
    dsl.mutate(src, rng)
    assert dsl.to_str(src) == before
    _valid(dsl.mutate("close", rng))


def test_mutate_stays_bounded_under_iteration():
    rng = np.random.default_rng(8)
    node = dsl.parse("cs_rank(close)")
    for _ in range(400):
        node = dsl.mutate(node, rng)
        _valid(node)
        assert dsl.complexity(node) <= 40


def test_crossover_valid_and_mixes_parents():
    rng = np.random.default_rng(2)
    a = dsl.parse("cs_rank(neg(ts_delta(log(close), 5)))")
    b = dsl.parse("div(ts_mean(volume, 5), ts_mean(volume, 60))")
    kids = {dsl.to_str(dsl.crossover(a, b, rng)) for _ in range(100)}
    assert len(kids) > 3
    assert any("volume" in k and "cs_rank" in k for k in kids)
    for k in kids:
        _valid(dsl.parse(k))
        assert dsl.is_scale_free(k)                      # children of scale-free parents stay scale-free
    # the unconstrained operator still mixes anything (used with scale_free=False)
    c = dsl.parse("cs_rank(neg(ts_delta(close, 5)))")
    free = {dsl.to_str(dsl.crossover(c, b, rng, scale_free=False)) for _ in range(100)}
    assert len(free) > 3 and any(not dsl.is_scale_free(k) for k in free)
    for i in range(200):
        x, y = dsl.random_expr(rng, 4), dsl.random_expr(rng, 4)
        c = dsl.crossover(x, y, rng)
        _valid(c)
        assert dsl.complexity(c) <= 40
    _valid(dsl.crossover("close", "volume", rng))


def test_random_exprs_evaluate_without_error(panel):
    rng = np.random.default_rng(31)
    shape = panel["close"].shape
    finite_any = 0
    for _ in range(150):
        node = dsl.random_expr(rng, 4)
        out = dsl.evaluate(node, panel)
        assert out.shape == shape
        assert not np.isinf(out.to_numpy()).any()
        finite_any += bool(np.isfinite(out.to_numpy()).any())
    assert finite_any > 120


# --------------------------------------------------------------------------- #
# performance
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def big_panel():
    p, _ = make_synthetic_panel(n_assets=500, n_days=2500, seed=3)
    return p


def _best_time(expr, panel, repeats=3):
    best = float("inf")
    for _ in range(repeats):
        t = time.perf_counter()
        dsl.evaluate(expr, panel)
        best = min(best, time.perf_counter() - t)
    return best


def test_simple_ops_fast_on_500x2500(big_panel):
    assert big_panel["close"].shape == (2500, 500)
    for expr in ("cs_rank(neg(ts_delta(close, 5)))",
                 "div(ts_mean(volume, 5), ts_mean(volume, 60))",
                 "neg(ts_std(returns, 20))",
                 "cs_zscore(ts_zscore(close, 60))",
                 "sub(ts_max(high, 20), ts_min(low, 20))"):
        assert _best_time(expr, big_panel) < 0.75, expr


def test_slow_ops_bounded_on_500x2500(big_panel):
    for expr in ("ts_rank(close, 252)", "ts_corr(returns, volume, 252)", "ts_rank(volume, 20)"):
        assert _best_time(expr, big_panel, repeats=2) < 5.0, expr


# --------------------------------------------------------------------------- #
# the causality harness itself has teeth
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("leak", ["lead_one_day", "centered_window", "full_sample_scaling",
                                  "full_sample_demean"])
def test_causality_harness_detects_planted_lookahead(leak, panel, monkeypatch):
    """Swap a real op for a look-ahead version and check the harness fails it."""
    def lead_one_day(x, d):
        out = np.full_like(x, np.nan)
        out[:-1] = x[1:]
        return out

    def centered_window(x, d):
        return pd.DataFrame(x).rolling(d, center=True, min_periods=1).mean().to_numpy()

    def full_sample_scaling(x, d):
        return x / np.nanmax(np.abs(x), axis=0, keepdims=True)

    def full_sample_demean(x, d):
        return x - np.nanmean(x, axis=0, keepdims=True)

    fn = {"lead_one_day": lead_one_day, "centered_window": centered_window,
          "full_sample_scaling": full_sample_scaling, "full_sample_demean": full_sample_demean}[leak]
    spec = OPS["ts_mean"]
    leaky = dsl.OpSpec(spec.name, spec.arity, spec.windowed, spec.kind, fn, spec.commutative,
                       spec.min_window, spec.doc)
    monkeypatch.setitem(OPS, "ts_mean", leaky)
    with pytest.raises(AssertionError, match="changed when only data after"):
        _assert_causal("ts_mean(close, 5)", panel, 300, seed=1)
    with pytest.raises(AssertionError, match="changed when only data after"):
        _assert_causal("cs_rank(ts_mean(returns, 5))", panel, 300, seed=1)
