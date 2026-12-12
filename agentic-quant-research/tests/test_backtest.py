import json
import math

import numpy as np
import pandas as pd
import pytest

from aqr import backtest, dsl
from aqr.backtest import evaluate_factor, forward_returns, long_short_weights
from aqr.data import Panel, make_synthetic_panel

CONTRACT_KEYS = {"ic_mean", "rank_ic_mean", "rank_ic_ir", "ic_tstat_nw", "ls_returns", "ls_sharpe",
                 "ls_sharpe_gross", "turnover", "max_drawdown", "n_days", "coverage"}


@pytest.fixture(scope="module")
def panel():
    # planted_ic=0: a pure-noise world, so nothing predicts anything
    p, _ = make_synthetic_panel(n_assets=100, n_days=1500, seed=21, planted_ic=0.0)
    return p


def _future_return(panel, delay=1, horizon=1):
    """The label, built independently of aqr.backtest: close[t+d+h]/close[t+d]-1."""
    c = panel["close"]
    return c.shift(-(delay + horizon)) / c.shift(-delay) - 1.0


def _random_signal(panel, seed=0):
    rng = np.random.default_rng(seed)
    c = panel["close"]
    return pd.DataFrame(rng.standard_normal(c.shape), index=c.index, columns=c.columns)


# --------------------------------------------------------------------------- #
# contract
# --------------------------------------------------------------------------- #
def test_contract_keys_and_types(panel):
    m = evaluate_factor(_random_signal(panel), panel)
    assert CONTRACT_KEYS <= set(m)
    assert isinstance(m["ls_returns"], pd.Series)
    assert isinstance(m["ls_returns"].index, pd.DatetimeIndex)
    assert m["n_days"] == len(m["ls_returns"])
    assert isinstance(m["n_days"], int)
    for k in CONTRACT_KEYS - {"ls_returns", "n_days"}:
        assert type(m[k]) is float, k
    # everything except the two returns series must be JSON-serialisable (ledger!)
    assert isinstance(m["ls_returns_gross"], pd.Series) and m["ls_returns_gross"].index.equals(m["ls_returns"].index)
    assert {k for k, v in m.items() if isinstance(v, pd.Series)} == {"ls_returns", "ls_returns_gross"}
    json.dumps({k: v for k, v in m.items() if not isinstance(v, pd.Series)})
    assert 0.0 <= m["gross_exposure"] <= 2.0 + 1e-9
    assert 0.0 <= m["coverage"] <= 1.0
    assert m["max_drawdown"] <= 0.0
    extra = evaluate_factor(_random_signal(panel), panel, return_series=True)
    assert {"ic_series", "rank_ic_series"} <= set(extra) and not {"ic_series", "rank_ic_series"} & set(m)


def test_argument_validation(panel):
    s = _random_signal(panel)
    with pytest.raises(ValueError):
        evaluate_factor(s, panel, horizon=0)
    with pytest.raises(ValueError):
        evaluate_factor(s, panel, delay=-1)
    with pytest.raises(ValueError):
        evaluate_factor(s, panel, n_quantiles=1)
    with pytest.raises(TypeError):
        evaluate_factor(s.to_numpy(), panel)


# --------------------------------------------------------------------------- #
# (2a) perfect foresight -> IC ~ 1, and alignment is exact
# --------------------------------------------------------------------------- #
def test_perfect_foresight_ic_is_one(panel):
    m = evaluate_factor(_future_return(panel), panel)
    assert m["ic_mean"] == pytest.approx(1.0, abs=1e-9)
    assert m["rank_ic_mean"] == pytest.approx(1.0, abs=1e-9)
    assert m["ls_sharpe"] > 20
    assert m["ls_returns"].mean() > 0.01  # ~ +3% a day long-short with a crystal ball
    assert m["ls_sharpe_gross"] > m["ls_sharpe"]
    # the last delay+horizon signal dates have no label, hence no IC
    assert m["n_ic_days"] == panel["close"].shape[0] - 2


def test_forward_returns_helper_matches_independent_label(panel):
    for delay, horizon in [(0, 1), (1, 1), (1, 5), (3, 2)]:
        got = forward_returns(panel, horizon=horizon, delay=delay)
        exp = _future_return(panel, delay, horizon)
        np.testing.assert_allclose(got.to_numpy(), exp.to_numpy(), rtol=1e-12, equal_nan=True)


@pytest.mark.parametrize("shift", [-3, -2, -1, 1, 2, 3])
def test_shifting_signal_by_a_day_destroys_the_result(panel, shift):
    """No accidental alignment: the IC of 1 exists at exactly one offset."""
    perfect = _future_return(panel)
    m = evaluate_factor(perfect.shift(shift), panel)
    assert abs(m["ic_mean"]) < 0.03
    assert abs(m["rank_ic_mean"]) < 0.03
    assert abs(m["ls_sharpe_gross"]) < 2.5


@pytest.mark.parametrize("delay", [0, 1, 2, 4])
def test_delay_is_honoured(panel, delay):
    """returns[t+1+k] as a signal is perfect iff delay == k, noise otherwise."""
    r = panel["returns"]
    for k in (0, 1, 2, 4):
        sig = r.shift(-(k + 1))
        m = evaluate_factor(sig, panel, delay=delay)
        if k == delay:
            assert m["ic_mean"] == pytest.approx(1.0, abs=1e-9)
        else:
            assert abs(m["ic_mean"]) < 0.03


def test_same_day_return_is_not_tradable_with_default_delay(panel):
    """With delay=1 the return of day t+1 is skipped -- a signal equal to it earns nothing."""
    m = evaluate_factor(panel["returns"].shift(-1), panel)  # tomorrow's return
    assert abs(m["ic_mean"]) < 0.03
    m0 = evaluate_factor(panel["returns"].shift(-1), panel, delay=0)
    assert m0["ic_mean"] == pytest.approx(1.0, abs=1e-9)


@pytest.mark.parametrize("horizon", [2, 5])
def test_horizon_label_alignment(panel, horizon):
    sig = _future_return(panel, delay=1, horizon=horizon)
    m = evaluate_factor(sig, panel, horizon=horizon)
    assert m["ic_mean"] == pytest.approx(1.0, abs=1e-9)
    assert m["ls_sharpe"] > 10
    off = evaluate_factor(sig.shift(horizon + 1), panel, horizon=horizon)
    assert abs(off["ic_mean"]) < 0.04


# --------------------------------------------------------------------------- #
# (2b) random signal -> IC ~ 0, loses money after costs
# --------------------------------------------------------------------------- #
def test_random_signal_has_no_ic_and_negative_net_sharpe(panel):
    for seed in range(4):
        m = evaluate_factor(_random_signal(panel, seed), panel)
        assert abs(m["ic_mean"]) < 0.01
        assert abs(m["rank_ic_mean"]) < 0.01
        assert abs(m["ic_tstat_nw"]) < 3.5
        assert abs(m["ls_sharpe_gross"]) < 1.5       # no edge before costs
        assert m["ls_sharpe"] < -2.0                 # costs dominate
        assert m["ls_sharpe"] < m["ls_sharpe_gross"]
        # iid signal: each leg keeps ~20% of its names -> ~80% one-way turnover
        assert 0.7 < m["turnover"] < 0.9
        assert m["coverage"] == pytest.approx(1.0)


def test_costs_scale_exactly_with_turnover(panel):
    s = _random_signal(panel, 3)
    free = evaluate_factor(s, panel, cost_bps=0.0, return_series=True)
    paid = evaluate_factor(s, panel, cost_bps=10.0, return_series=True)
    np.testing.assert_allclose(free["ls_returns"].to_numpy(), free["ls_returns_gross"].to_numpy())
    np.testing.assert_allclose(paid["ls_returns_gross"].to_numpy(), free["ls_returns"].to_numpy())
    assert free["ls_sharpe"] == pytest.approx(free["ls_sharpe_gross"])
    drag = (free["ls_returns"] - paid["ls_returns"]).mean()
    # traded notional per day = 4 * one-way turnover (gross book of 2, buys + sells)
    assert drag == pytest.approx(10e-4 * 4.0 * paid["turnover"], rel=1e-9)
    assert paid["ic_mean"] == free["ic_mean"]  # costs never touch the IC


def test_slow_signal_has_low_turnover(panel):
    slow = dsl.evaluate("ts_mean(volume, 120)", panel)
    fast = dsl.evaluate("ts_delta(close, 1)", panel)
    assert evaluate_factor(slow, panel)["turnover"] < 0.05
    assert evaluate_factor(fast, panel)["turnover"] > 0.5


def test_longer_horizon_cuts_turnover(panel):
    s = _random_signal(panel, 5)
    t1 = evaluate_factor(s, panel, horizon=1)["turnover"]
    t5 = evaluate_factor(s, panel, horizon=5)["turnover"]
    assert t5 == pytest.approx(t1 / 5.0, rel=0.1)


# --------------------------------------------------------------------------- #
# hand-computed example
# --------------------------------------------------------------------------- #
def _tiny_panel():
    dates = pd.bdate_range("2020-01-01", periods=6)
    cols = ["A", "B", "C", "D"]
    close = pd.DataFrame(
        [[10, 20, 30, 40],
         [11, 20, 33, 40],
         [11, 22, 33, 44],
         [12.1, 22, 29.7, 44],
         [12.1, 19.8, 29.7, 48.4],
         [13.31, 19.8, 32.67, 48.4]], index=dates, columns=cols, dtype=float)
    p = Panel({k: close.copy() for k in ("open", "high", "low", "close")})
    p["volume"] = close * 0 + 1000.0
    p["returns"] = close.pct_change()
    return p


def test_hand_computed_long_short():
    p = _tiny_panel()
    c = p["close"]
    # constant ranking A < B < C < D: short {A, B}, long {C, D}, weights +-1/2
    sig = pd.DataFrame(np.tile([1.0, 2.0, 3.0, 4.0], (6, 1)), index=c.index, columns=c.columns)
    m = evaluate_factor(sig, p, n_quantiles=2, cost_bps=10.0, delay=1, return_series=True)
    r = c.pct_change()
    exp_gross = 0.5 * (r["C"] + r["D"]) - 0.5 * (r["A"] + r["B"])
    # signal of day 0 is traded at close of day 1 and first earns the day-2 return
    assert m["ls_returns"].index[0] == c.index[2]
    assert m["n_days"] == 4
    np.testing.assert_allclose(m["ls_returns_gross"].to_numpy(), exp_gross.iloc[2:].to_numpy(), atol=1e-12)
    # day 2: A 0%, B +10%, C 0%, D +10% -> 0 ; day 3: A +10%, C -10% -> -0.10
    np.testing.assert_allclose(m["ls_returns_gross"].to_numpy(), [0.0, -0.10, 0.10, 0.0], atol=1e-12)
    # costs: entering a gross-2 book trades 2 units once (10 bps each), then nothing
    exp_cost = np.array([2 * 10e-4, 0.0, 0.0, 0.0])
    np.testing.assert_allclose(m["ls_returns"].to_numpy(), exp_gross.iloc[2:].to_numpy() - exp_cost, atol=1e-12)
    assert m["turnover"] == pytest.approx((2.0 / 4.0) / 4)
    assert m["names_per_leg"] == 2.0
    assert m["coverage"] == 1.0
    # with delay=0 the same signal first earns the day-1 return
    m0 = evaluate_factor(sig, p, n_quantiles=2, cost_bps=0.0, delay=0)
    assert m0["ls_returns"].index[0] == c.index[1]
    np.testing.assert_allclose(m0["ls_returns"].to_numpy(), exp_gross.iloc[1:].to_numpy(), atol=1e-12)


def test_hand_computed_ic():
    p = _tiny_panel()
    c = p["close"]
    fwd = c.shift(-2) / c.shift(-1) - 1.0
    rng = np.random.default_rng(0)
    sig = pd.DataFrame(rng.standard_normal(c.shape), index=c.index, columns=c.columns)
    m = evaluate_factor(sig, p, n_quantiles=2, min_assets=4, return_series=True)
    exp_ic, exp_ric = [], []
    for t in range(4):
        x, y = sig.iloc[t], fwd.iloc[t]
        exp_ic.append(x.corr(y))
        exp_ric.append(x.rank().corr(y.rank()))
    np.testing.assert_allclose(m["ic_series"].to_numpy()[:4], exp_ic, atol=1e-12)
    np.testing.assert_allclose(m["rank_ic_series"].to_numpy()[:4], exp_ric, atol=1e-12)
    assert m["ic_series"].iloc[4:].isna().all()
    assert m["ic_mean"] == pytest.approx(np.mean(exp_ic))
    assert m["rank_ic_mean"] == pytest.approx(np.mean(exp_ric))
    assert m["rank_ic_ir"] == pytest.approx(np.mean(exp_ric) / np.std(exp_ric, ddof=1))


def test_weights_are_dollar_neutral_equal_weight(panel):
    w = long_short_weights(_random_signal(panel, 1), n_quantiles=5)
    a = w.to_numpy()
    np.testing.assert_allclose(a.sum(axis=1), 0.0, atol=1e-12)
    np.testing.assert_allclose(np.where(a > 0, a, 0).sum(axis=1), 1.0)
    np.testing.assert_allclose(np.where(a < 0, a, 0).sum(axis=1), -1.0)
    assert set(np.unique(np.round(a, 12))) == {-0.05, 0.0, 0.05}  # 20 names a side of 100
    # top names are long, bottom names are short
    s = _random_signal(panel, 1).to_numpy()
    assert (s[a > 0].mean() > 1.0) and (s[a < 0].mean() < -1.0)


def test_sign_flip_flips_everything(panel):
    s = dsl.evaluate("cs_rank(ts_delta(close, 5))", panel)
    a = evaluate_factor(s, panel, cost_bps=0.0)
    b = evaluate_factor(-s, panel, cost_bps=0.0)
    assert a["ic_mean"] == pytest.approx(-b["ic_mean"], abs=1e-12)
    assert a["rank_ic_mean"] == pytest.approx(-b["rank_ic_mean"], abs=1e-12)
    assert a["ic_tstat_nw"] == pytest.approx(-b["ic_tstat_nw"], rel=1e-9)
    assert a["turnover"] == pytest.approx(b["turnover"], rel=0.02)


def test_monotone_transform_leaves_rank_metrics_unchanged(panel):
    s = dsl.evaluate("ts_delta(close, 5)", panel)
    a = evaluate_factor(s, panel)
    b = evaluate_factor(np.arctan(s / 10.0), panel)
    assert a["rank_ic_mean"] == pytest.approx(b["rank_ic_mean"], abs=1e-12)
    np.testing.assert_allclose(a["ls_returns"].to_numpy(), b["ls_returns"].to_numpy(), atol=1e-12)


# --------------------------------------------------------------------------- #
# no look-ahead inside the backtest itself
# --------------------------------------------------------------------------- #
def test_pnl_before_t_ignores_prices_and_signals_after_t(panel):
    s = dsl.evaluate("cs_rank(neg(ts_delta(close, 5)))", panel)
    base = evaluate_factor(s, panel)["ls_returns"]
    t0 = 900
    rng = np.random.default_rng(1)
    # (a) change all closes after t0
    p2 = Panel(dict(panel))
    c2 = panel["close"].copy()
    c2.iloc[t0 + 1:] = c2.iloc[t0 + 1:].to_numpy() * np.exp(rng.normal(0, 0.1, size=c2.iloc[t0 + 1:].shape))
    p2["close"] = c2
    alt = evaluate_factor(s, p2)["ls_returns"]
    cut = panel["close"].index[t0]
    pd.testing.assert_series_equal(base.loc[:cut], alt.loc[:cut])
    assert not np.allclose(base.loc[cut:].to_numpy()[1:], alt.loc[cut:].to_numpy()[1:])
    # (b) change the signal after t0: P&L through t0 + delay is untouched
    s2 = s.copy()
    s2.iloc[t0 + 1:] = rng.standard_normal(s2.iloc[t0 + 1:].shape)
    alt2 = evaluate_factor(s2, panel)["ls_returns"]
    cut2 = panel["close"].index[t0 + 1]
    pd.testing.assert_series_equal(base.loc[:cut2], alt2.loc[:cut2])
    assert not np.allclose(base.loc[cut2:].to_numpy()[2:], alt2.loc[cut2:].to_numpy()[2:])


def test_daily_returns_are_not_overlapping(panel):
    """horizon=5 must still yield one P&L number per calendar day."""
    s = _random_signal(panel, 2)
    m = evaluate_factor(s, panel, horizon=5)
    assert m["ls_returns"].index.is_unique and m["ls_returns"].index.is_monotonic_increasing
    assert m["n_days"] == panel["close"].shape[0] - 2
    ac1 = m["ls_returns"].autocorr(1)
    assert abs(ac1) < 0.1  # overlapping 5-day returns would show ~0.8


# --------------------------------------------------------------------------- #
# robustness
# --------------------------------------------------------------------------- #
def test_nan_signal_and_missing_prices(panel):
    rng = np.random.default_rng(3)
    s = _random_signal(panel, 4).mask(rng.random(panel["close"].shape) < 0.3)
    s.iloc[:50] = np.nan
    p2 = Panel(dict(panel))
    c2 = panel["close"].copy()
    c2.iloc[:400, :10] = np.nan           # late listings
    c2.iloc[1200:, 10:15] = np.nan        # delistings
    p2["close"] = c2
    m = evaluate_factor(s, p2)
    assert math.isfinite(m["ls_sharpe"]) and math.isfinite(m["ic_mean"])
    assert 0.6 < m["coverage"] < 0.72
    assert np.isfinite(m["ls_returns"].to_numpy()).all()
    assert m["ls_returns"].index[0] == panel["close"].index[52]


def test_degenerate_signals_do_not_trade(panel):
    c = panel["close"]
    for sig in (c * np.nan, c * 0.0 + 1.0):
        m = evaluate_factor(sig, panel)
        assert m["n_days"] == 0 and len(m["ls_returns"]) == 0
        assert math.isnan(m["ls_sharpe"]) and math.isnan(m["ic_mean"])
        json.dumps({k: v for k, v in m.items() if not isinstance(v, pd.Series)})
    assert evaluate_factor(c * np.nan, panel)["coverage"] == 0.0


def test_signal_is_aligned_by_label_not_position(panel):
    s = dsl.evaluate("cs_rank(neg(ts_delta(close, 5)))", panel)
    a = evaluate_factor(s, panel)
    shuffled = s.sample(frac=1.0, axis=1, random_state=0).iloc[::-1]
    b = evaluate_factor(shuffled, panel)
    assert a["ic_mean"] == pytest.approx(b["ic_mean"], abs=1e-12)
    np.testing.assert_allclose(a["ls_returns"].to_numpy(), b["ls_returns"].to_numpy(), atol=1e-12)


def test_newey_west_tstat():
    rng = np.random.default_rng(0)
    x = rng.normal(0.1, 1.0, size=4000)
    plain = x.mean() / (x.std(ddof=0) / math.sqrt(x.size))
    assert backtest._nw_tstat(x, lags=0) == pytest.approx(plain, rel=1e-9)
    assert backtest._nw_tstat(x) == pytest.approx(plain, rel=0.1)  # iid: NW ~ plain
    # positive autocorrelation -> NW t-stat is smaller in magnitude than the naive one
    e = rng.normal(size=4000)
    ar = np.empty(4000)
    ar[0] = e[0]
    for i in range(1, 4000):
        ar[i] = 0.8 * ar[i - 1] + e[i]
    ar += 0.5
    naive = ar.mean() / (ar.std(ddof=0) / math.sqrt(ar.size))
    assert abs(backtest._nw_tstat(ar)) < 0.6 * abs(naive)
    assert math.isnan(backtest._nw_tstat(np.array([1.0, 2.0])))
    assert math.isnan(backtest._nw_tstat(np.ones(50)))


def test_backtest_speed_500x2500():
    import time
    p, _ = make_synthetic_panel(n_assets=500, n_days=2500, seed=3)
    s = dsl.evaluate("cs_rank(neg(ts_delta(close, 5)))", p)
    best = float("inf")
    for _ in range(2):
        t = time.perf_counter()
        evaluate_factor(s, p)
        best = min(best, time.perf_counter() - t)
    assert best < 3.0
