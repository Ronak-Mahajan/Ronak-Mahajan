import warnings

import numpy as np
import pandas as pd
import pytest

from aqr import data, dsl
from aqr.backtest import evaluate_factor
from aqr.data import Panel, load_panel, make_synthetic_panel, split_panel

KEYS = {"open", "high", "low", "close", "volume", "returns"}


def _check_panel_contract(p):
    assert isinstance(p, dict)
    assert KEYS <= set(p)
    idx, cols = p["close"].index, p["close"].columns
    assert isinstance(idx, pd.DatetimeIndex)
    assert idx.is_monotonic_increasing and idx.is_unique
    assert cols.is_unique
    for k in KEYS:
        assert isinstance(p[k], pd.DataFrame)
        assert p[k].index.equals(idx) and p[k].columns.equals(cols), k
        assert all(dt.kind == "f" for dt in p[k].dtypes), k
    exp = p["close"].pct_change(fill_method=None)
    np.testing.assert_allclose(p["returns"].to_numpy(), exp.to_numpy(), rtol=1e-12, equal_nan=True)


# --------------------------------------------------------------------------- #
# synthetic
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def synth():
    return make_synthetic_panel()  # contract defaults: 200 x 2500, seed 0, IC 0.03


def test_synthetic_contract_and_shape(synth):
    p, info = synth
    _check_panel_contract(p)
    assert p["close"].shape == (2500, 200)
    assert isinstance(info, dict)
    assert {"expr", "planted_ic", "description", "lag", "delay", "horizon"} <= set(info)
    assert info["planted_ic"] == 0.03
    assert p.meta["synthetic"] is True and p.meta["source"] == "synthetic"
    dsl.parse(info["expr"])  # the planted signal is expressible in the DSL


def test_synthetic_ohlcv_sanity(synth):
    p, _ = synth
    o, h, l, c, v = (p[k].to_numpy() for k in ("open", "high", "low", "close", "volume"))
    assert np.isfinite(o).all() and np.isfinite(c).all()
    assert (c > 0).all() and (o > 0).all() and (v > 0).all()
    assert (h >= np.maximum(o, c) - 1e-12).all()
    assert (l <= np.minimum(o, c) + 1e-12).all()
    r = p["returns"].to_numpy()[1:]
    daily_vol = r.std(axis=0)
    assert 0.008 < np.median(daily_vol) < 0.04          # plausible equity vol
    assert daily_vol.max() / daily_vol.min() > 2.0      # heterogeneous
    # a common factor exists: average pairwise correlation is clearly positive
    corr = np.corrcoef(r, rowvar=False)
    assert 0.05 < corr[np.triu_indices_from(corr, 1)].mean() < 0.6


def test_synthetic_is_deterministic_and_seeded():
    a, ia = make_synthetic_panel(n_assets=25, n_days=300, seed=7)
    b, ib = make_synthetic_panel(n_assets=25, n_days=300, seed=7)
    c, _ = make_synthetic_panel(n_assets=25, n_days=300, seed=8)
    for k in KEYS:
        pd.testing.assert_frame_equal(a[k], b[k])
    assert ia == ib
    assert not np.allclose(a["close"].to_numpy(), c["close"].to_numpy())
    assert a["close"].shape == (300, 25)


# --------------------------------------------------------------------------- #
# (3) the planted signal is recovered with IC near planted_ic
# --------------------------------------------------------------------------- #
def test_planted_signal_recovered_at_default_ic(synth):
    p, info = synth
    sig = dsl.evaluate(info["expr"], p)
    m = evaluate_factor(sig, p)  # default delay=1, horizon=1 -- what the DGP targets
    assert m["ic_mean"] == pytest.approx(0.03, abs=0.006)
    assert m["rank_ic_mean"] == pytest.approx(0.03, abs=0.01)
    assert m["ic_tstat_nw"] > 10
    assert m["ls_sharpe"] > 2.0  # survives 5 bps costs
    assert m["coverage"] > 0.95


@pytest.mark.parametrize("planted_ic", [0.0, 0.015, 0.03, 0.06, -0.03])
def test_planted_ic_is_calibrated(planted_ic):
    ics = []
    for seed in (1, 2, 3):
        p, info = make_synthetic_panel(n_assets=150, n_days=1500, seed=seed, planted_ic=planted_ic)
        m = evaluate_factor(dsl.evaluate(info["expr"], p), p)
        ics.append(m["ic_mean"])
    # se of one mean IC ~ 1/sqrt(150*1440) ~ 0.002; three seeds -> ~0.0012
    assert np.mean(ics) == pytest.approx(planted_ic, abs=0.005 + 0.1 * abs(planted_ic))
    assert info["planted_ic"] == planted_ic
    assert info["n_true_signals"] == (0 if planted_ic == 0 else 1)


def test_planted_signal_is_the_only_signal(synth):
    """Classic factors that are NOT proxies for the planted one carry no IC."""
    p, info = synth
    for expr in ("cs_rank(neg(ts_delta(close, 5)))",           # short-term reversal
                 "cs_rank(ts_delay(ts_delta(close, 230), 21))",  # 12-1 momentum
                 "neg(ts_std(returns, 20))",                    # low volatility
                 "cs_rank(sub(close, open))"):
        m = evaluate_factor(dsl.evaluate(expr, p), p)
        assert abs(m["ic_mean"]) < 0.008, expr
        assert m["ls_sharpe"] < 1.0, expr
    # ...while a proxy for the planted signal (unnormalised volume ratio) does
    proxy = evaluate_factor(dsl.evaluate("div(ts_mean(volume, 5), ts_mean(volume, 60))", p), p)
    assert proxy["ic_mean"] > 0.02


def test_planted_signal_timing(synth):
    """The edge peaks at lag 2 (= delay 1 + horizon 1) and decays on both sides.

    The planted signal is persistent, so neighbouring lags inherit part of the
    IC through its autocorrelation -- but the maximum must sit exactly where the
    data-generating process put it.
    """
    p, info = synth
    z = dsl.evaluate(info["expr"], p)
    r = p["returns"]
    ics = {lag: float(z.shift(lag).corrwith(r, axis=1).mean()) for lag in range(-4, 9)}
    assert info["lag"] == 2
    assert max(ics, key=ics.get) == 2
    assert ics[2] == pytest.approx(0.03, abs=0.006)
    assert ics[2] - max(ics[1], ics[3]) > 0.001
    assert ics[8] < 0.5 * ics[2] and ics[-4] < 0.5 * ics[2]
    # the backtest's delay/horizon lens sees the same peak
    by_delay = {d: evaluate_factor(z, p, delay=d)["ic_mean"] for d in (0, 1, 2, 3)}
    assert max(by_delay, key=by_delay.get) == 1


def test_custom_planted_expr_and_validation():
    expr = "cs_zscore(ts_zscore(log(volume), 20))"
    p, info = make_synthetic_panel(n_assets=150, n_days=1500, seed=4, planted_ic=0.04, planted_expr=expr)
    assert info["expr"] == dsl.to_str(expr)
    m = evaluate_factor(dsl.evaluate(info["expr"], p), p)
    assert m["ic_mean"] == pytest.approx(0.04, abs=0.008)
    with pytest.raises(ValueError):
        make_synthetic_panel(n_assets=20, n_days=100, planted_expr="cs_rank(close)")
    with pytest.raises(ValueError):
        make_synthetic_panel(n_assets=20, n_days=100, planted_expr="not_an_op(volume)")
    with pytest.raises(ValueError):
        make_synthetic_panel(n_assets=1, n_days=100)


# --------------------------------------------------------------------------- #
# split
# --------------------------------------------------------------------------- #
def test_split_panel_by_date():
    p, _ = make_synthetic_panel(n_assets=20, n_days=500, seed=1)
    idx = p["close"].index
    tr, va, te = split_panel(p, idx[299], idx[399])
    for piece in (tr, va, te):
        _check_panel_contract(piece)
        assert piece["returns"].iloc[0].isna().all()
    assert len(tr["close"]) == 300 and len(va["close"]) == 100 and len(te["close"]) == 100
    assert tr["close"].index.max() < va["close"].index.min()
    assert va["close"].index.max() < te["close"].index.min()
    assert tr["close"].index.append(va["close"].index).append(te["close"].index).equals(idx)
    assert tr["close"].index[-1] == idx[299]  # inclusive train_end
    assert tr.meta["split"] == "train" and te.meta["split"] == "test"
    # values are untouched
    pd.testing.assert_frame_equal(te["close"], p["close"].iloc[400:])
    # string dates and off-calendar dates work
    tr2, va2, te2 = split_panel(p, str(idx[299].date()), str(idx[399].date()))
    assert tr2["close"].index.equals(tr["close"].index)
    assert te2["close"].index.equals(te["close"].index)


def test_split_panel_by_fraction_and_errors():
    p, _ = make_synthetic_panel(n_assets=20, n_days=500, seed=1)
    tr, va, te = split_panel(p, 0.6, 0.8)
    assert (len(tr["close"]), len(va["close"]), len(te["close"])) == (300, 100, 100)
    with pytest.raises(ValueError):
        split_panel(p, 0.8, 0.6)
    with pytest.raises(ValueError):
        split_panel(p, "2011-01-03", "2011-01-03")


def test_split_pieces_are_independent_of_later_data():
    """Train-piece signals/metrics must not change if valid/test data change."""
    p, _ = make_synthetic_panel(n_assets=30, n_days=400, seed=2)
    q, _ = make_synthetic_panel(n_assets=30, n_days=400, seed=3)
    idx = p["close"].index
    mixed = Panel()
    for k in ("open", "high", "low", "close", "volume"):
        df = p[k].copy()
        df.iloc[250:] = q[k].iloc[250:].to_numpy()
        mixed[k] = df
    mixed["returns"] = mixed["close"].pct_change(fill_method=None)
    tr_a, _, _ = split_panel(p, idx[249], idx[329])
    tr_b, _, _ = split_panel(mixed, idx[249], idx[329])
    expr = "cs_rank(neg(ts_delta(close, 5)))"
    ma = evaluate_factor(dsl.evaluate(expr, tr_a), tr_a)
    mb = evaluate_factor(dsl.evaluate(expr, tr_b), tr_b)
    assert ma["ic_mean"] == mb["ic_mean"] and ma["ls_sharpe"] == mb["ls_sharpe"]
    pd.testing.assert_series_equal(ma["ls_returns"], mb["ls_returns"])


# --------------------------------------------------------------------------- #
# load_panel
# --------------------------------------------------------------------------- #
def test_load_panel_synthetic_and_bounds():
    p = load_panel("synthetic", n_assets=20, n_days=300, seed=5)
    _check_panel_contract(p)
    assert p["close"].shape == (300, 20)
    assert p.meta["synthetic"] is True and "planted" in p.meta
    idx = p["close"].index
    q = load_panel("synthetic", start=idx[50], end=idx[149], n_assets=20, n_days=300, seed=5)
    _check_panel_contract(q)
    assert q["close"].index[0] == idx[50] and q["close"].index[-1] == idx[149]
    assert len(q["close"]) == 100
    with pytest.raises(ValueError):
        load_panel("bloomberg")


def test_auto_falls_back_to_synthetic_loudly(tmp_path, monkeypatch, capsys):
    def boom(url, dest, timeout=120.0):
        raise OSError("network blocked (simulated)")
    monkeypatch.setenv("AQR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(data, "_download", boom)
    with pytest.warns(UserWarning, match="FALLING BACK TO SYNTHETIC"):
        p = load_panel("auto", n_assets=20, n_days=200)
    _check_panel_contract(p)
    assert p.meta["synthetic"] is True and p.meta["fallback"] is True
    assert "network blocked" in p.meta["fallback_reason"]
    assert "FALLING BACK TO SYNTHETIC" in capsys.readouterr().err
    # an explicit request for real data must fail rather than silently substitute
    with pytest.raises(OSError):
        load_panel("real")
    assert not list(tmp_path.iterdir())  # no partial files left behind


REAL = data.data_dir() / data.REAL_DATA_FILE
needs_real = pytest.mark.skipif(not REAL.exists(), reason="real dataset not cached")


@pytest.fixture(scope="module")
def real():
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # 'auto' must not warn when the cache exists
        return load_panel("auto")


@needs_real
def test_real_panel_contract_and_provenance(real):
    _check_panel_contract(real)
    c = real["close"]
    assert real.meta["synthetic"] is False and real.meta["source"] == "sp500_5yr"
    assert real.meta["url"].startswith("https://raw.githubusercontent.com/")
    assert "surviv" in real.meta["survivorship_bias"].lower()
    assert c.shape[1] >= 450 and c.shape[0] >= 1200
    assert c.index[0] == pd.Timestamp("2013-02-08") and c.index[-1] == pd.Timestamp("2018-02-07")
    for t in ("AAPL", "MSFT", "JPM", "XOM"):
        assert t in c.columns
    assert (c.notna().sum() >= 60).all()
    assert c.notna().mean().mean() > 0.95


@needs_real
def test_real_panel_values_are_sane(real):
    o, h, l, c, v = (real[k] for k in ("open", "high", "low", "close", "volume"))
    cv, vv = c.to_numpy(), v.to_numpy()
    assert (cv[np.isfinite(cv)] > 0).all() and (vv[np.isfinite(vv)] >= 0).all()
    hv, lv = h.to_numpy(), l.to_numpy()
    ok = np.isfinite(hv) & np.isfinite(lv) & np.isfinite(cv)
    # the raw file has a handful of inconsistent bars (9 of ~619k); they are kept as-is
    assert (ok & (hv < cv - 1e-6)).sum() + (ok & (lv > cv + 1e-6)).sum() < 30
    r = real["returns"]
    # split-adjusted: AAPL's 7:1 split (2014-06-09) must not look like an -85% day
    assert r["AAPL"].abs().max() < 0.2
    assert c.loc["2014-06-06", "AAPL"] == pytest.approx(92.22, abs=0.05)
    rv = r.to_numpy()
    assert 0.005 < np.nanstd(rv) < 0.03
    assert (np.abs(rv) > 0.5).sum() < 20
    # unadjusted corporate actions are flagged, not hidden
    flagged = {(d, t) for d, t, _ in real.meta['suspect_returns']}
    assert ('2015-07-20', 'EBAY') in flagged and len(flagged) < 30


@needs_real
def test_real_panel_slicing_and_pipeline(real):
    sub = load_panel("real", start="2015-01-01", end="2015-12-31")
    _check_panel_contract(sub)
    assert sub["close"].index[0] == pd.Timestamp("2015-01-02")
    assert sub["close"].index[-1] == pd.Timestamp("2015-12-31")
    assert len(sub["close"]) == 252
    tr, va, te = split_panel(real, "2015-12-31", "2016-12-30")
    assert len(tr["close"]) + len(va["close"]) + len(te["close"]) == len(real["close"])
    sig = dsl.evaluate("cs_rank(neg(ts_delta(close, 5)))", tr)
    m = evaluate_factor(sig, tr)
    assert np.isfinite([m["ic_mean"], m["ls_sharpe"], m["turnover"]]).all()
    assert m["coverage"] > 0.9
    assert abs(m["ic_mean"]) < 0.1  # real daily ICs are small
