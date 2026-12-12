"""Panel data: real S&P 500 daily OHLCV (GitHub-hosted) or a synthetic panel
with a planted, known signal.

Panel = dict[str, DataFrame] with keys 'open', 'high', 'low', 'close',
'volume', 'returns' (= close.pct_change()); every frame has a sorted
DatetimeIndex and ticker columns.  The object returned here is a ``Panel``
(a plain ``dict`` subclass) that additionally carries provenance in ``.meta``.

REAL DATA PROVENANCE
--------------------
File   : all_stocks_5yr.csv  (cached at <project>/data/all_stocks_5yr.csv)
URL    : https://raw.githubusercontent.com/plotly/datasets/master/all_stocks_5yr.csv
Origin : Kaggle "S&P 500 stock data" (Cam Nugent), mirrored in plotly/datasets.
Content: daily open/high/low/close/volume for 505 tickers, 2013-02-08 to
         2018-02-07 (1259 trading days, 619,040 rows).
Prices : BACK-adjusted for splits as of the end of the file (AAPL's 7:1 split
         of 2014-06-09 shows no jump: every earlier AAPL price is the traded
         price divided by 7 and every earlier volume is multiplied by 7) but
         NOT dividend-adjusted, so ``returns`` are price returns, not total
         returns.
         A price or volume LEVEL on a past date is therefore not point-in-time:
         it embeds all later split ratios of that ticker.  Returns, ratios of a
         ticker's own prices, time-series ranks and dollar volume are
         unaffected, but any signal that compares raw levels across tickers
         (``cs_rank(close)``, ``ts_mean(volume, 5)``) looks ahead.  The DSL
         types every expression (``dsl.is_scale_free``) and the critic rejects
         formulas whose value changes when one ticker's whole price history is
         multiplied by a constant and its volume divided by it, which is
         exactly what a future split does to this file.
Known defects (left in the data on purpose -- nothing is silently "fixed"):
         * spin-offs are not adjusted and show up as large one-day drops, e.g.
           EBAY 2015-07-20 (-57%, PayPal), NI 2015-07-02 (-63%), BAX 2015-07-01
           (-44%);
         * a few splits are mis-handled: DISCA/DISCK 2014-08-07 (-50%), LNT
           2016-05-19/20 (-49% then +101%);
         * 9 bars (of ~619k) violate low <= close <= high; 11 opens are missing;
         * 51 internal missing closes across 6 tickers, 28 tickers start late,
           one ticker (APTV, 44 rows) is dropped by ``min_obs=60``.  That
           filter counts observations over the WHOLE file, so the universe is
           defined with hindsight; here it only removes APTV, whose 44 rows are
           the last 44 days of the file (inside the test window).
         Every |daily return| > 35% (13 cells, a mix of such artefacts and real
         events like AMD 2016-04-22) is listed in ``panel.meta['suspect_returns']``.
         They barely move rank ICs (1 name in ~500) but can dent a quintile
         long-short return by ~0.5% on the day.

SURVIVORSHIP BIAS (read this before trusting any number)
--------------------------------------------------------
The ticker list is the S&P 500 membership as of early 2018, back-filled five
years.  Every name in the file survived to 2018 and was large enough to be in
the index then.  Stocks that were delisted, acquired or dropped from the
index between 2013 and 2018 are absent; stocks that were small in 2013 and
later promoted are present for the whole window.  Consequences:
  * long-only and momentum-like results are biased upwards (winners are
    over-represented, bankruptcies are impossible);
  * the short leg never suffers a delisting and reversal/value-type "buy the
    loser" factors are flattered because losers in this file always recover
    enough to stay listed;
  * the universe on any historical date was not knowable on that date.
The look-ahead is also not the same in every split.  Membership is
conditioned on early 2018, so a date in 2013 (train) is conditioned on five
more years of survival and index-worthiness, a date in 2017 (test) on a few
months.  Train, validation and test are therefore NOT exchangeable samples:
part of any train-to-test decay (or the lack of it) can come from the
survivorship tilt fading towards the end of the file, not from overfitting.
One part of the tilt does NOT fade: names ADDED to the index in 2016-2017
are in the file for the whole window, and additions usually follow a strong
price run, so the test window still contains pre-inclusion rallies of stocks
selected for having had them.  A test-window result that loads on "rose
enough to be added" is therefore not free of look-ahead either.  None of
these effects is measured here (the file has no constituent history and no
dividends).
Results on this file are an optimistic bound, not an estimate of tradable
performance.  A point-in-time constituent history is needed to remove it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import urllib.request
import warnings
from pathlib import Path
from typing import Union

import numpy as np
import pandas as pd

from . import dsl

__all__ = [
    "Panel",
    "FIELDS",
    "load_panel",
    "make_synthetic_panel",
    "split_panel",
    "slice_panel",
    "REAL_DATA_URL",
    "REAL_DATA_FILE",
    "SURVIVORSHIP_NOTE",
    "DEFAULT_PLANTED_EXPR",
]

FIELDS = ("open", "high", "low", "close", "volume")
REAL_DATA_URL = "https://raw.githubusercontent.com/plotly/datasets/master/all_stocks_5yr.csv"
REAL_DATA_FILE = "all_stocks_5yr.csv"
SURVIVORSHIP_NOTE = (
    "Universe = S&P 500 members as of early 2018, back-filled to 2013: every ticker "
    "survived to 2018 (no delistings, no index deletions), and the conditioning is stronger "
    "the earlier the date, so train / validation / test are not exchangeable. Prices are "
    "back-adjusted for splits (levels are not point-in-time) but not dividend-adjusted. "
    "Results are an optimistic bound, not tradable performance."
)
DEFAULT_PLANTED_EXPR = "cs_zscore(log(div(ts_mean(volume, 5), ts_mean(volume, 60))))"
_PLANTED_LAG = 2  # = default delay (1) + default horizon (1) of backtest.evaluate_factor


class Panel(dict):
    """``dict[str, DataFrame]`` plus a ``meta`` dict describing provenance."""

    def __init__(self, *args, meta: dict | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.meta: dict = dict(meta or {})

    @property
    def dates(self) -> pd.DatetimeIndex:
        return self["close"].index

    @property
    def tickers(self) -> pd.Index:
        return self["close"].columns

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        c = self.get("close")
        if c is None or len(c) == 0:
            return f"Panel(empty, source={self.meta.get('source')!r})"
        return (f"Panel(source={self.meta.get('source')!r}, {c.shape[0]} days x {c.shape[1]} "
                f"tickers, {c.index[0].date()}..{c.index[-1].date()})")


# --------------------------------------------------------------------------- #
# paths / download
# --------------------------------------------------------------------------- #
def data_dir() -> Path:
    """Cache directory: $AQR_DATA_DIR or <project root>/data."""
    env = os.environ.get("AQR_DATA_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[1] / "data"


def _download(url: str, dest: Path, timeout: float = 120.0) -> None:
    """Fetch ``url`` to ``dest`` atomically (urllib, then curl as a fallback)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp, open(tmp, "wb") as fh:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    fh.write(chunk)
        except Exception:
            subprocess.run(
                ["curl", "-fsSL", "--max-time", str(int(timeout)), "-o", str(tmp), url],
                check=True, capture_output=True,
            )
        if tmp.stat().st_size < 1_000_000:
            raise IOError(f"download of {url} looks truncated ({tmp.stat().st_size} bytes)")
        tmp.replace(dest)
    finally:
        if tmp.exists():
            tmp.unlink()


def _finalise(frames: dict, meta: dict) -> Panel:
    close = frames["close"]
    out = Panel(meta=meta)
    for f in FIELDS:
        df = frames[f].astype(float)
        df = df.reindex(index=close.index, columns=close.columns)
        out[f] = df
    out["returns"] = out["close"].pct_change(fill_method=None)
    return out


_REAL_CACHE: dict = {}  # (path, mtime_ns, size, min_obs) -> full Panel (never handed out directly)


def _load_real(start=None, end=None, min_obs: int = 60, allow_download: bool = True) -> Panel:
    path = data_dir() / REAL_DATA_FILE
    downloaded = False
    if not path.exists():
        if not allow_download:
            raise FileNotFoundError(path)
        _download(REAL_DATA_URL, path)
        downloaded = True
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size, int(min_obs))
    if key in _REAL_CACHE:
        return slice_panel(_REAL_CACHE[key], start, end)  # slice_panel copies every frame
    raw = pd.read_csv(path, parse_dates=["date"])
    need = {"date", "open", "high", "low", "close", "volume", "Name"}
    if not need.issubset(raw.columns):
        raise ValueError(f"{path} is missing columns {sorted(need - set(raw.columns))}")
    raw = raw.drop_duplicates(subset=["date", "Name"], keep="last")
    frames = {}
    for f in FIELDS:
        wide = raw.pivot(index="date", columns="Name", values=f).sort_index()
        wide.index = pd.DatetimeIndex(wide.index)
        wide.index.name = "date"
        wide.columns = pd.Index([str(c) for c in wide.columns], name="ticker")
        wide = wide.astype(float)
        if f != "volume":
            wide = wide.where(wide > 0)  # non-positive prices are data errors
        else:
            wide = wide.where(wide >= 0)
        frames[f] = wide
    n_raw = frames["close"].shape[1]
    keep = frames["close"].notna().sum(axis=0) >= int(min_obs)
    frames = {f: df.loc[:, keep.values] for f, df in frames.items()}
    close = frames["close"]
    meta = {
        "source": "sp500_5yr",
        "synthetic": False,
        "url": REAL_DATA_URL,
        "path": str(path),
        "downloaded_now": downloaded,
        "origin": 'Kaggle "S&P 500 stock data" (Cam Nugent) mirrored in github.com/plotly/datasets',
        "adjustment": "back-adjusted for splits as of the end of the file (price and volume LEVELS are not "
                      "point-in-time), not dividend-adjusted (price returns)",
        "level_look_ahead": "raw price / volume levels embed future split ratios; use scale-free signals only "
                            "(aqr.dsl.is_scale_free, enforced by the critic)",
        "universe_filter": f"tickers with fewer than {int(min_obs)} closes over the whole file are dropped "
                           "(full-sample count, i.e. defined with hindsight)",
        "survivorship_bias": SURVIVORSHIP_NOTE,
        "n_tickers_raw": int(n_raw),
        "n_tickers": int(close.shape[1]),
        "full_start": str(close.index[0].date()),
        "full_end": str(close.index[-1].date()),
    }
    panel = _finalise(frames, meta)
    r = panel["returns"]
    rows, cols = np.nonzero(r.abs().to_numpy() > 0.35)
    panel.meta["suspect_returns"] = [
        (str(r.index[i].date()), str(r.columns[j]), round(float(r.iat[i, j]), 4))
        for i, j in zip(rows, cols)
    ]
    _REAL_CACHE.clear()
    _REAL_CACHE[key] = panel
    return slice_panel(panel, start, end)


def slice_panel(panel, start=None, end=None) -> Panel:
    """Rows with ``start <= date <= end`` (either bound may be None).

    ``returns`` is recomputed inside the slice so that the contract
    ``returns == close.pct_change()`` holds for every Panel (first row NaN).
    """
    meta = dict(getattr(panel, "meta", {}) or {})
    out = Panel(meta=meta)
    idx = panel["close"].index
    mask = np.ones(len(idx), dtype=bool)
    if start is not None:
        mask &= idx >= pd.Timestamp(start)
    if end is not None:
        mask &= idx <= pd.Timestamp(end)
    for k, df in panel.items():
        if k == "returns":
            continue
        out[k] = df.loc[mask].copy()
    out["returns"] = out["close"].pct_change(fill_method=None)
    c = out["close"]
    out.meta.update({
        "n_days": int(c.shape[0]),
        "n_tickers": int(c.shape[1]),
        "start": str(c.index[0].date()) if len(c) else None,
        "end": str(c.index[-1].date()) if len(c) else None,
    })
    return out


def _loud(msg: str) -> None:
    banner = "!" * 78
    print(f"\n{banner}\n[aqr.data] {msg}\n{banner}\n", file=sys.stderr, flush=True)
    warnings.warn(msg, UserWarning, stacklevel=3)


def load_panel(source: str = "auto", start=None, end=None, **kwargs) -> Panel:
    """Load a Panel.

    source
        'real' / 'sp500'  -- the GitHub-hosted S&P 500 5-year file (downloaded
                             to the cache on first use; raises if unavailable)
        'synthetic'       -- ``make_synthetic_panel(**kwargs)``; the planted
                             signal description is stored in ``panel.meta['planted']``
        'auto'            -- real if cached or downloadable, otherwise a LOUD
                             fallback to synthetic (stderr banner + UserWarning,
                             ``panel.meta['fallback'] = True``)
    start, end
        optional inclusive date bounds.

    Check ``panel.meta['source']`` / ``panel.meta['synthetic']`` to see what you
    got, and ``panel.meta['survivorship_bias']`` for the real-data caveat.
    """
    src = str(source).lower()
    if src in ("real", "sp500", "sp500_5yr"):
        return _load_real(start, end, **kwargs)
    if src in ("synthetic", "synth"):
        panel, info = make_synthetic_panel(**kwargs)
        panel.meta["planted"] = info
        return slice_panel(panel, start, end)
    if src != "auto":
        raise ValueError(f"unknown source {source!r}; use 'auto', 'real' or 'synthetic'")
    try:
        return _load_real(start, end)
    except Exception as e:  # network blocked, file corrupt, ...
        _loud(
            "REAL DATA UNAVAILABLE -> FALLING BACK TO SYNTHETIC DATA "
            f"({type(e).__name__}: {e}). Nothing computed on this panel says anything "
            "about real markets."
        )
        panel, info = make_synthetic_panel(**kwargs)
        panel.meta["planted"] = info
        panel.meta["fallback"] = True
        panel.meta["fallback_reason"] = f"{type(e).__name__}: {e}"
        return slice_panel(panel, start, end)


# --------------------------------------------------------------------------- #
# synthetic panel with a planted signal
# --------------------------------------------------------------------------- #
def _ar1(rng, shape, phi: float, sd: float) -> np.ndarray:
    """Stationary AR(1) along axis 0 with unconditional std ``sd``."""
    T = shape[0]
    innov = rng.standard_normal(shape) * sd * np.sqrt(1.0 - phi * phi)
    out = np.empty(shape)
    out[0] = rng.standard_normal(shape[1:]) * sd
    for t in range(1, T):
        out[t] = phi * out[t - 1] + innov[t]
    return out


def make_synthetic_panel(
    n_assets: int = 200,
    n_days: int = 2500,
    seed: int = 0,
    planted_ic: float = 0.03,
    planted_expr: str | None = None,
    start: str = "2010-01-04",
):
    """Synthetic OHLCV panel in which exactly ONE signal is truly predictive.

    Returns ``(panel, info)``.

    Data-generating process
    -----------------------
    ``r[i,t] = beta_i * f_mkt[t] + f_sector(i)[t] + sigma_i * u[i,t]`` with a
    stochastic-volatility market factor, sector factors, heterogeneous
    idiosyncratic vol and fat-tailed (Student-t, 5 dof) shocks.  Log volume is
    a persistent AR process with a contemporaneous |shock| term.

    The planted signal ``z[t]`` is ``planted_expr`` (default: cross-sectional
    z-score of log 5-day / 60-day average volume -- a "high-volume return
    premium") evaluated with the DSL on volume only, so it is exactly
    reproducible by ``dsl.evaluate(info['expr'], panel)``.  The idiosyncratic
    shock is ``u[t] = a * z[t-2] + sqrt(1-a^2) * eps[t]``: the signal known at
    the close of ``t`` predicts the close-to-close return from ``t+1`` to
    ``t+2``, i.e. exactly the label used by ``evaluate_factor(delay=1,
    horizon=1)``.  The loading ``a`` is calibrated analytically (from the
    common-factor dispersion, not from the realised noise) so that the
    expected daily cross-sectional Pearson IC of ``z`` under that default
    backtest equals ``planted_ic``.  Everything else in the panel is noise:
    any other "discovered" factor that is not a proxy for ``z`` is a false
    positive by construction.

    ``planted_expr`` must reference only ``volume`` (volume is exogenous here;
    a price-based planted signal would need a feedback simulation).
    """
    n_assets = int(n_assets)
    n_days = int(n_days)
    if n_assets < 2 or n_days < 3:
        raise ValueError("need n_assets >= 2 and n_days >= 3")
    expr = DEFAULT_PLANTED_EXPR if planted_expr is None else str(planted_expr)
    node = dsl.parse(expr)
    used = dsl.leaves_used(node)
    if not used or used - {"volume"}:
        raise ValueError("planted_expr must reference 'volume' only")

    rng = np.random.default_rng(seed)
    T, N = n_days, n_assets
    dates = pd.bdate_range(start, periods=T, name="date")
    tickers = pd.Index([f"SYN{i:04d}" for i in range(N)], name="ticker")

    # ---- exogenous pieces -------------------------------------------------
    h = _ar1(rng, (T,), phi=0.97, sd=0.35)
    mkt_vol = 0.009 * np.exp(h - 0.5 * 0.35 ** 2)
    f_mkt = mkt_vol * rng.standard_normal(T)
    n_sectors = int(min(10, max(1, N // 10)))
    sector = rng.integers(0, n_sectors, size=N)
    f_sec = 0.005 * rng.standard_normal((T, n_sectors))
    beta = rng.normal(1.0, 0.3, size=N)
    sigma = 0.018 * np.exp(0.35 * rng.standard_normal(N) - 0.5 * 0.35 ** 2)
    dof = 5.0
    eps = rng.standard_t(dof, size=(T, N)) * np.sqrt((dof - 2.0) / dof)  # unit variance
    drift = 0.0002

    # ---- volume (exogenous; reacts to the size, not the sign, of shocks) ---
    base = rng.normal(13.5, 1.0, size=N)
    slow = _ar1(rng, (T, N), phi=0.985, sd=0.30)
    fast = _ar1(rng, (T, N), phi=0.35, sd=0.40)
    logv = base[None, :] + slow + fast + 0.25 * (np.abs(eps) - np.abs(eps).mean())
    volume = np.round(np.exp(logv)).clip(min=100.0)

    # ---- planted signal: evaluated by the DSL itself ------------------------
    vol_df = pd.DataFrame(volume, index=dates, columns=tickers)
    z_raw = dsl.evaluate(node, {"volume": vol_df}).to_numpy()
    zmask = np.isfinite(z_raw)
    zc = np.where(zmask, z_raw, 0.0)
    cnt = np.maximum(zmask.sum(axis=1, keepdims=True), 1)
    mu = zc.sum(axis=1, keepdims=True) / cnt
    dev = np.where(zmask, z_raw - mu, 0.0)
    sd = np.sqrt((dev ** 2).sum(axis=1, keepdims=True) / np.maximum(cnt - 1, 1))
    z = np.where(sd > 1e-12, dev / np.where(sd > 1e-12, sd, 1.0), 0.0)  # unit cs-variance

    # ---- analytic calibration of the loading --------------------------------
    common = beta[None, :] * f_mkt[:, None] + f_sec[:, sector]
    cs_var_common = common.var(axis=1, ddof=1)
    dilution = float(np.mean(sigma.mean() / np.sqrt(cs_var_common + np.mean(sigma ** 2))))
    a = float(planted_ic) / dilution if dilution > 0 else 0.0
    if abs(a) > 0.95:
        warnings.warn(f"planted_ic={planted_ic} is too large to plant exactly; clipping", UserWarning)
        a = float(np.sign(a) * 0.95)

    z_lag = np.zeros((T, N))
    z_lag[_PLANTED_LAG:] = z[:-_PLANTED_LAG]
    u = a * z_lag + np.sqrt(1.0 - a * a) * eps
    r = drift + common + sigma[None, :] * u
    r = np.clip(r, -0.5, 1.0)

    p0 = rng.uniform(10.0, 200.0, size=N)
    close = p0[None, :] * np.cumprod(1.0 + r, axis=0)
    prev = np.vstack([p0[None, :], close[:-1]])
    gap = np.exp(0.3 * sigma[None, :] * rng.standard_normal((T, N)))
    open_ = prev * gap
    up = np.exp(np.abs(0.5 * sigma[None, :] * rng.standard_normal((T, N))))
    dn = np.exp(-np.abs(0.5 * sigma[None, :] * rng.standard_normal((T, N))))
    high = np.maximum(open_, close) * up
    low = np.minimum(open_, close) * dn

    def _df(a_):
        return pd.DataFrame(a_, index=dates, columns=tickers)

    info = {
        "expr": dsl.to_str(node),
        "planted_ic": float(planted_ic),
        "loading": a,
        "dilution": dilution,
        "lag": _PLANTED_LAG,
        "delay": 1,
        "horizon": 1,
        "n_true_signals": 1 if planted_ic != 0 else 0,
        "seed": int(seed) if seed is not None else None,
        "description": (
            f"z[t] = {dsl.to_str(node)} (uses volume only). The idiosyncratic return of day t+"
            f"{_PLANTED_LAG} loads on z[t] with coefficient {a:.4f}, calibrated so that the expected "
            f"daily Pearson IC of z under evaluate_factor(delay=1, horizon=1) is {planted_ic}. "
            "All other structure (market/sector factors, vol heterogeneity, fat tails, volume "
            "persistence) carries no cross-sectional return predictability."
        ),
    }
    meta = {
        "source": "synthetic",
        "synthetic": True,
        "seed": info["seed"],
        "n_tickers": N,
        "n_days": T,
        "survivorship_bias": "n/a (synthetic; no entries or exits)",
    }
    frames = {"open": _df(open_), "high": _df(high), "low": _df(low), "close": _df(close),
              "volume": _df(volume)}
    panel = _finalise(frames, meta)
    panel.meta.update({"start": str(dates[0].date()), "end": str(dates[-1].date())})
    return panel, info


# --------------------------------------------------------------------------- #
# chronological split
# --------------------------------------------------------------------------- #
def _resolve_cut(idx: pd.DatetimeIndex, cut) -> pd.Timestamp:
    """A cut may be a date-like or a float in (0, 1) meaning a fraction of rows."""
    if isinstance(cut, (float, np.floating)) and 0.0 < float(cut) < 1.0:
        pos = int(round(float(cut) * len(idx))) - 1
        pos = min(max(pos, 0), len(idx) - 1)
        return idx[pos]
    return pd.Timestamp(cut)


def split_panel(panel, train_end, valid_end):
    """Chronological split -> ``(train, valid, test)`` Panels.

    train: date <= train_end;  valid: train_end < date <= valid_end;
    test:  date > valid_end.   Cuts are date-likes, or floats in (0, 1) meaning
    a fraction of the rows (e.g. ``split_panel(p, 0.6, 0.8)``).

    Each piece is self-contained: ``returns`` is recomputed inside the piece
    (first row NaN) and rolling DSL ops start cold, so nothing computed on a
    later piece can be contaminated by label information from an earlier one
    and vice versa.  Forward returns inside ``evaluate_factor`` never cross a
    boundary because each piece only contains its own closes.
    """
    idx = panel["close"].index
    t_end = _resolve_cut(idx, train_end)
    v_end = _resolve_cut(idx, valid_end)
    if not t_end < v_end:
        raise ValueError("train_end must be strictly before valid_end")
    meta = dict(getattr(panel, "meta", {}) or {})

    def _piece(mask, name):
        out = Panel(meta=dict(meta))
        for k, df in panel.items():
            if k == "returns":
                continue
            out[k] = df.loc[mask]
        out["returns"] = out["close"].pct_change(fill_method=None)
        c = out["close"]
        out.meta.update({
            "split": name,
            "n_days": int(c.shape[0]),
            "start": str(c.index[0].date()) if len(c) else None,
            "end": str(c.index[-1].date()) if len(c) else None,
        })
        return out

    train = _piece(idx <= t_end, "train")
    valid = _piece((idx > t_end) & (idx <= v_end), "valid")
    test = _piece(idx > v_end, "test")
    return train, valid, test
