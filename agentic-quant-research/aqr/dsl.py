"""Formulaic-factor DSL: parse, evaluate, canonicalise, and randomly search.

Syntax: nested function calls over panel fields, e.g.

    cs_rank(neg(ts_delta(close, 5)))
    div(ts_mean(volume, 5), ts_mean(volume, 60))

Leaves:  open, high, low, close, volume, returns, vwap_proxy, numeric constants.
Ops:     see ``OPS`` (elementwise, time-series ``ts_*`` and cross-sectional ``cs_*``).

Causality contract
------------------
Every op is strictly causal: the output row for date ``t`` depends only on
input rows ``<= t``.  Time-series ops look *backwards* over a trailing window
of ``d`` rows (the current row included) and require a full window
(``min_periods == d``); cross-sectional ops use only the current row.  There
are no global statistics, no centred windows and no negative shifts.  This is
verified bit-for-bit for every op in ``tests/test_dsl.py``.

Windows are integer literals in ``[1, 252]``.  Non-finite intermediate values
(division by ~0, log of ~0, overflow) become NaN after every op.

Two static checks on a tree (no data needed)
--------------------------------------------
``lookback(node)``       how many rows BEFORE ``t`` the value at ``t`` needs.  The
                         research loop reserves that many train rows as burn-in so
                         that every trial is scored on the same dates.
``is_scale_free(node)``  True iff the signal is unchanged when ONE ticker's whole
                         price history is multiplied by a constant ``c`` and its
                         volume history divided by ``c`` (what a stock split does
                         to back-adjusted data).  Raw price / volume LEVELS in a
                         split-adjusted file are divided / multiplied by split
                         factors that were not known on the day, so a signal that
                         compares levels ACROSS tickers (``cs_rank(close)``,
                         ``neg(volume)``) has look-ahead.  Scale-free signals --
                         returns, per-ticker ratios, ``ts_rank`` / ``ts_zscore`` /
                         ``ts_corr`` of anything homogeneous, dollar volume
                         ``mul(close, volume)`` -- equal what point-in-time data
                         would give.  ``evaluate`` itself stays general; the
                         generators below and the critic enforce the restriction.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Callable, Iterator, Mapping, Sequence, Union

import numpy as np
import pandas as pd

__all__ = [
    "Node",
    "OpSpec",
    "OPS",
    "LEAVES",
    "DSLError",
    "MIN_WINDOW",
    "MAX_WINDOW",
    "parse",
    "evaluate",
    "complexity",
    "depth",
    "to_str",
    "random_expr",
    "mutate",
    "crossover",
    "leaves_used",
    "lookback",
    "is_scale_free",
    "admissible",
    "grammar_description",
]

MIN_WINDOW = 1
MAX_WINDOW = 252
LEAVES = ("open", "high", "low", "close", "volume", "returns", "vwap_proxy")
CONST = "const"

_EPS = 1e-12
_REL_TOL = 1e-6  # a rolling std below this fraction of the window's mean |x| is rounding residue
_MAX_EXPR_LEN = 4000
_MAX_PARSE_DEPTH = 64
_MAX_SEARCH_COMPLEXITY = 40  # mutate / crossover never return bigger trees


class DSLError(ValueError):
    """Raised for any syntactic or semantic problem in a DSL expression."""


# --------------------------------------------------------------------------- #
# AST
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Node:
    """Immutable expression node.

    op      -- an op name from ``OPS``, a leaf name from ``LEAVES`` or ``"const"``
    args    -- child expression nodes (empty for leaves / constants)
    window  -- trailing window length for ``ts_*`` ops, else ``None``
    value   -- numeric value for constants, else ``None``
    """

    op: str
    args: tuple = ()
    window: Union[int, None] = None
    value: Union[float, None] = None

    @property
    def is_const(self) -> bool:
        return self.op == CONST

    @property
    def is_leaf(self) -> bool:
        return self.op == CONST or self.op in LEAVES

    def __str__(self) -> str:  # pragma: no cover - trivial
        return to_str(self)


# --------------------------------------------------------------------------- #
# Op implementations (numpy 2-D float arrays: rows = dates, cols = tickers)
# --------------------------------------------------------------------------- #
def _clean(x):
    """Non-finite -> NaN (keeps one bad value from poisoning rolling sums) and
    force C (row-major) layout.

    The layout matters for reproducibility: numpy sums a row of a C-ordered
    array pairwise but a row of an F-ordered array sequentially, which differs
    in the last bit.  pandas hands back either layout depending on how a frame
    was built, so every intermediate is normalised here; a signal is then a
    pure function of the VALUES in the panel, bit for bit.
    """
    if isinstance(x, np.ndarray):
        bad = ~np.isfinite(x)
        if bad.any():
            x = np.where(bad, np.nan, x)
        return np.ascontiguousarray(x)
    return x if math.isfinite(x) else float("nan")


def _safe_div(a, b):
    ok = np.abs(b) > _EPS
    return np.where(ok, a / np.where(ok, b, 1.0), np.nan)


def _safe_log(x):
    ax = np.abs(x)
    ok = ax > _EPS
    return np.where(ok, np.log(np.where(ok, ax, 1.0)), np.nan)


def _rolling(x: np.ndarray, d: int):
    return pd.DataFrame(x, copy=False).rolling(window=d, min_periods=d)


def _ts_mean(x, d):
    return _rolling(x, d).mean().to_numpy()


def _ts_sum(x, d):
    return _rolling(x, d).sum().to_numpy()


def _rolling_std(x, d):
    """Trailing sample std with the floating-point residue of the online
    algorithm removed.

    pandas updates the rolling variance incrementally; after a large value
    leaves the window, a window that is now CONSTANT can report a std of
    ~1e-8 * |x| instead of 0.  Dividing by that (``ts_zscore``) or ranking it
    turns rounding noise into a "signal" that changes with the units of the
    input.  Anything below ``_REL_TOL`` times the window's mean |x| is
    indistinguishable from that residue and is set to exactly 0.  The
    threshold is relative, so it does not depend on the scale of ``x``.
    """
    r = _rolling(x, d)
    sd = r.std(ddof=1).to_numpy()
    scale = _rolling(np.abs(x), d).mean().to_numpy()
    with np.errstate(invalid="ignore"):
        return np.where(sd <= _REL_TOL * scale, 0.0, sd)   # NaN stays NaN


def _ts_std(x, d):
    if d < 2:
        return np.full_like(x, np.nan)
    return _rolling_std(x, d)


def _ts_min(x, d):
    return _rolling(x, d).min().to_numpy()


def _ts_max(x, d):
    return _rolling(x, d).max().to_numpy()


def _ts_rank(x, d):
    # percentile rank of today's value within the trailing window, in (0, 1]
    return _rolling(x, d).rank(pct=True).to_numpy()


def _ts_delay(x, d):
    out = np.full_like(x, np.nan)
    if d < x.shape[0]:
        out[d:] = x[:-d]
    return out


def _ts_delta(x, d):
    return x - _ts_delay(x, d)


def _ts_zscore(x, d):
    if d < 2:
        return np.full_like(x, np.nan)
    m = _rolling(x, d).mean().to_numpy()
    s = _rolling_std(x, d)
    ok = s > 0.0          # a (numerically) constant window has no z-score
    return np.where(ok, (x - m) / np.where(ok, s, 1.0), np.nan)


def _ts_corr(x, y, d):
    if d < 2:
        return np.full_like(x, np.nan)
    both = np.isfinite(x) & np.isfinite(y)
    xm = np.where(both, x, np.nan)
    ym = np.where(both, y, np.nan)
    mx = _rolling(xm, d).mean().to_numpy()
    my = _rolling(ym, d).mean().to_numpy()
    mxy = _rolling(xm * ym, d).mean().to_numpy()
    mxx = _rolling(xm * xm, d).mean().to_numpy()
    myy = _rolling(ym * ym, d).mean().to_numpy()
    cov = mxy - mx * my
    vx = mxx - mx * mx
    vy = myy - my * my
    # relative tolerance: a (near-)constant window has no defined correlation
    ok = (vx > 1e-10 * np.abs(mxx)) & (vy > 1e-10 * np.abs(myy)) & (vx > 0) & (vy > 0)
    out = np.where(ok, cov / np.sqrt(np.where(ok, vx * vy, 1.0)), np.nan)
    return np.clip(out, -1.0, 1.0)


def _row_stats(x):
    mask = np.isfinite(x)
    cnt = mask.sum(axis=1, keepdims=True)
    xs = np.where(mask, x, 0.0)
    mean = xs.sum(axis=1, keepdims=True) / np.where(cnt > 0, cnt, 1)
    return mask, cnt, mean


def _cs_rank(x):
    # percentile rank across tickers on each date, in (0, 1]; ties -> average
    return pd.DataFrame(x, copy=False).rank(axis=1, pct=True).to_numpy()


def _cs_demean(x):
    mask, cnt, mean = _row_stats(x)
    return np.where(mask, x - mean, np.nan)


def _cs_zscore(x):
    mask, cnt, mean = _row_stats(x)
    dev = np.where(mask, x - mean, 0.0)
    var = (dev * dev).sum(axis=1, keepdims=True) / np.where(cnt > 1, cnt - 1, 1)
    sd = np.sqrt(var)
    ok = mask & (cnt > 1) & (sd > _EPS)
    return np.where(ok, dev / np.where(sd > _EPS, sd, 1.0), np.nan)


@dataclass(frozen=True)
class OpSpec:
    name: str
    arity: int  # number of expression arguments
    windowed: bool  # True -> takes a trailing integer window as last arg
    kind: str  # 'elementwise' | 'ts' | 'cs'
    fn: Callable
    commutative: bool = False
    min_window: int = MIN_WINDOW  # smallest window that gives a non-NaN result
    doc: str = ""

    @property
    def signature(self) -> str:
        names = ["x", "y"][: self.arity]
        if self.windowed:
            names.append("d")
        return f"{self.name}({', '.join(names)})"


def _spec(name, arity, windowed, kind, fn, doc, commutative=False, min_window=MIN_WINDOW):
    return OpSpec(name, arity, windowed, kind, fn, commutative, min_window, doc)


OPS: dict[str, OpSpec] = {
    s.name: s
    for s in [
        _spec("add", 2, False, "elementwise", lambda a, b: a + b, "x + y", commutative=True),
        _spec("sub", 2, False, "elementwise", lambda a, b: a - b, "x - y"),
        _spec("mul", 2, False, "elementwise", lambda a, b: a * b, "x * y", commutative=True),
        _spec("div", 2, False, "elementwise", _safe_div, "x / y, NaN where |y| < 1e-12"),
        _spec("neg", 1, False, "elementwise", lambda a: -a, "-x"),
        _spec("abs", 1, False, "elementwise", np.abs, "|x|"),
        _spec("log", 1, False, "elementwise", _safe_log, "log(|x|), NaN where |x| < 1e-12"),
        _spec("sign", 1, False, "elementwise", np.sign, "sign(x) in {-1, 0, 1}"),
        _spec("ts_mean", 1, True, "ts", _ts_mean, "trailing d-day mean"),
        _spec("ts_std", 1, True, "ts", _ts_std, "trailing d-day sample std (d >= 2)", min_window=2),
        _spec("ts_sum", 1, True, "ts", _ts_sum, "trailing d-day sum"),
        _spec("ts_min", 1, True, "ts", _ts_min, "trailing d-day min"),
        _spec("ts_max", 1, True, "ts", _ts_max, "trailing d-day max"),
        _spec("ts_rank", 1, True, "ts", _ts_rank, "pct rank of x[t] within trailing d days, (0,1]"),
        _spec("ts_delta", 1, True, "ts", _ts_delta, "x[t] - x[t-d]"),
        _spec("ts_delay", 1, True, "ts", _ts_delay, "x[t-d]"),
        _spec("ts_corr", 2, True, "ts", _ts_corr, "trailing d-day correlation of x and y (d >= 2)",
              commutative=True, min_window=2),
        _spec("ts_zscore", 1, True, "ts", _ts_zscore, "(x - ts_mean) / ts_std over d days (d >= 2)",
              min_window=2),
        _spec("cs_rank", 1, False, "cs", _cs_rank, "cross-sectional pct rank on each date, (0,1]"),
        _spec("cs_zscore", 1, False, "cs", _cs_zscore, "cross-sectional z-score on each date"),
        _spec("cs_demean", 1, False, "cs", _cs_demean, "x minus cross-sectional mean on each date"),
    ]
}


def grammar_description() -> str:
    """Human/LLM-readable grammar summary (used in proposer prompts)."""
    lines = [
        "Expressions are nested function calls; no infix operators.",
        f"Leaves: {', '.join(LEAVES)}, or a numeric constant.",
        "vwap_proxy = (high + low + close) / 3.  returns = close.pct_change().",
        f"Window d is an integer literal in [{MIN_WINDOW}, {MAX_WINDOW}] and is always the LAST argument.",
        "All ops are causal (value at t uses data <= t).  Ops:",
    ]
    for s in OPS.values():
        lines.append(f"  {s.signature:<22} {s.doc}")
    lines.append('Examples: "cs_rank(neg(div(ts_delta(close, 5), close)))", '
                 '"div(ts_mean(volume, 5), ts_mean(volume, 60))"')
    lines.append("Signals must be SCALE-FREE per ticker: unchanged if one stock's prices are multiplied by c "
                 "and its volumes divided by c (a split).  Raw price or volume levels may not be compared "
                 "across stocks: use returns, ratios such as div(close, ts_mean(close, 20)), ts_rank / "
                 "ts_zscore / ts_corr, log differences, or dollar volume mul(close, volume).")
    lines.append(f"Total lookback (nested windows add up) must not exceed {MAX_WINDOW} days.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Parsing / printing
# --------------------------------------------------------------------------- #
_TOKEN_RE = re.compile(
    r"\s*(?:(?P<num>[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)"
    r"|(?P<name>[A-Za-z_][A-Za-z_0-9]*)"
    r"|(?P<punct>[(),]))"
)


def _tokenize(s: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    n = len(s)
    while pos < n:
        if s[pos].isspace():
            pos += 1
            continue
        m = _TOKEN_RE.match(s, pos)
        if m is None:
            raise DSLError(f"unexpected character {s[pos]!r} at position {pos}")
        kind = m.lastgroup
        tokens.append((kind, m.group(kind)))
        pos = m.end()
    return tokens


def _make_const(text: str) -> Node:
    try:
        v = float(text)
    except ValueError as e:  # pragma: no cover - regex guarantees a float
        raise DSLError(f"bad number {text!r}") from e
    if not math.isfinite(v):
        raise DSLError(f"non-finite constant {text!r}")
    return Node(CONST, value=v)


def _check_window(op: str, node: Node) -> int:
    if not node.is_const:
        raise DSLError(f"{op}: window must be an integer literal, got {to_str(node)!r}")
    v = node.value
    if v != int(v):
        raise DSLError(f"{op}: window must be an integer, got {v!r}")
    w = int(v)
    if not (MIN_WINDOW <= w <= MAX_WINDOW):
        raise DSLError(f"{op}: window {w} outside [{MIN_WINDOW}, {MAX_WINDOW}]")
    return w


def _parse_expr(tokens, pos: int, level: int) -> tuple[Node, int]:
    if level > _MAX_PARSE_DEPTH:
        raise DSLError("expression nested too deeply")
    if pos >= len(tokens):
        raise DSLError("unexpected end of expression")
    kind, text = tokens[pos]
    if kind == "num":
        return _make_const(text), pos + 1
    if kind != "name":
        raise DSLError(f"unexpected token {text!r}")
    name = text.lower()
    is_call = pos + 1 < len(tokens) and tokens[pos + 1] == ("punct", "(")
    if not is_call:
        if name in LEAVES:
            return Node(name), pos + 1
        if name in OPS:
            raise DSLError(f"operator {name!r} used without arguments")
        raise DSLError(f"unknown name {text!r}")
    if name not in OPS:
        raise DSLError(f"unknown operator {text!r}")
    spec = OPS[name]
    pos += 2
    args: list[Node] = []
    if pos < len(tokens) and tokens[pos] == ("punct", ")"):
        pos += 1
    else:
        while True:
            arg, pos = _parse_expr(tokens, pos, level + 1)
            args.append(arg)
            if pos >= len(tokens):
                raise DSLError(f"missing ')' in call to {name}")
            if tokens[pos] == ("punct", ","):
                pos += 1
                continue
            if tokens[pos] == ("punct", ")"):
                pos += 1
                break
            raise DSLError(f"unexpected token {tokens[pos][1]!r} in call to {name}")
    expected = spec.arity + (1 if spec.windowed else 0)
    if len(args) != expected:
        raise DSLError(f"{spec.signature} takes {expected} argument(s), got {len(args)}")
    window = None
    if spec.windowed:
        window = _check_window(name, args.pop())
    return Node(name, tuple(args), window), pos


def parse(expr: Union[str, Node]) -> Node:
    """Parse a DSL string into a ``Node`` tree.  Raises ``DSLError`` if invalid."""
    if isinstance(expr, Node):
        return _validate(expr)
    if not isinstance(expr, str):
        raise DSLError(f"expression must be a string, got {type(expr).__name__}")
    if len(expr) > _MAX_EXPR_LEN:
        raise DSLError("expression too long")
    tokens = _tokenize(expr)
    if not tokens:
        raise DSLError("empty expression")
    node, pos = _parse_expr(tokens, 0, 0)
    if pos != len(tokens):
        raise DSLError(f"unexpected trailing token {tokens[pos][1]!r}")
    return node


def _validate(node: Node) -> Node:
    """Check a hand-built ``Node`` tree against the grammar."""
    if not isinstance(node, Node):
        raise DSLError(f"not a Node: {node!r}")
    if node.op == CONST:
        if node.value is None or not math.isfinite(node.value) or node.args:
            raise DSLError("malformed constant node")
        return node
    if node.op in LEAVES:
        if node.args or node.window is not None:
            raise DSLError(f"leaf {node.op!r} takes no arguments")
        return node
    spec = OPS.get(node.op)
    if spec is None:
        raise DSLError(f"unknown operator {node.op!r}")
    if len(node.args) != spec.arity:
        raise DSLError(f"{spec.signature}: wrong number of arguments")
    if spec.windowed:
        w = node.window
        if not isinstance(w, (int, np.integer)) or isinstance(w, bool) or not (
            MIN_WINDOW <= int(w) <= MAX_WINDOW
        ):
            raise DSLError(f"{node.op}: bad window {w!r}")
    elif node.window is not None:
        raise DSLError(f"{node.op} takes no window")
    for a in node.args:
        _validate(a)
    return node


def _fmt_num(v: float) -> str:
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return repr(float(v))


def to_str(node: Union[Node, str]) -> str:
    """Canonical string: single spacing, sorted args for commutative ops.

    ``to_str(parse(s))`` is stable (idempotent) and ``add(a, b)`` and
    ``add(b, a)`` map to the same string, so it can be used as a dedupe key.
    """
    if isinstance(node, str):
        node = parse(node)
    if node.op == CONST:
        return _fmt_num(node.value)
    if node.op in LEAVES:
        return node.op
    spec = OPS[node.op]
    parts = [to_str(a) for a in node.args]
    if spec.commutative:
        parts.sort()
    if spec.windowed:
        parts.append(str(int(node.window)))
    return f"{node.op}({', '.join(parts)})"


def complexity(node: Union[Node, str]) -> int:
    """Number of nodes in the tree (ops + leaves + constants; windows are free)."""
    if isinstance(node, str):
        node = parse(node)
    return 1 + sum(complexity(a) for a in node.args)


def depth(node: Union[Node, str]) -> int:
    """Tree depth; a bare leaf has depth 0."""
    if isinstance(node, str):
        node = parse(node)
    if not node.args:
        return 0
    return 1 + max(depth(a) for a in node.args)


def leaves_used(node: Union[Node, str]) -> set[str]:
    """Set of data leaves referenced by the expression."""
    if isinstance(node, str):
        node = parse(node)
    if node.op in LEAVES:
        return {node.op}
    out: set[str] = set()
    for a in node.args:
        out |= leaves_used(a)
    return out


# --------------------------------------------------------------------------- #
# Static analysis: lookback and split / scale invariance
# --------------------------------------------------------------------------- #
_PRICE_LEAVES = ("open", "high", "low", "close", "vwap_proxy")
_ROLLING = ("ts_mean", "ts_std", "ts_sum", "ts_min", "ts_max", "ts_rank", "ts_zscore", "ts_corr")


def lookback(node: Union[Node, str]) -> int:
    """Rows strictly BEFORE ``t`` that the value at ``t`` depends on.

    A bare price / volume leaf needs 0, ``returns`` needs 1, a trailing window
    of ``d`` rows adds ``d - 1`` and ``ts_delay`` / ``ts_delta`` add ``d``.
    If a panel has ``lookback(node)`` rows of history before ``t`` (and no
    missing data), the value at ``t`` is defined.
    """
    if isinstance(node, str):
        node = parse(node)
    if node.op == CONST:
        return 0
    if node.op in LEAVES:
        return 1 if node.op == "returns" else 0
    inner = max((lookback(a) for a in node.args), default=0)
    if node.op in _ROLLING:
        return inner + int(node.window) - 1
    if node.op in ("ts_delay", "ts_delta"):
        return inner + int(node.window)
    return inner


def _scale_type(node: Node):
    """How the output reacts when one ticker's prices are multiplied by ``c > 0``
    and its volumes divided by ``c`` (a split in back-adjusted data).

    ``("H", k)``  homogeneous: the output is multiplied by ``c ** k``
    ``("A", k)``  additive:    the output is shifted by ``k * log(c)``
    ``None``      neither (the scale leaks into the output in some other way)

    ``("H", 0)`` and ``("A", 0)`` both mean invariant.  The rules are sufficient,
    not necessary: a tree typed ``None`` might still be invariant by accident,
    but a tree typed invariant always is (checked numerically in the tests).
    """
    op = node.op
    if op == CONST or op == "returns":
        return ("H", 0.0)
    if op in _PRICE_LEAVES:
        return ("H", 1.0)
    if op == "volume":
        return ("H", -1.0)
    args = [_scale_type(a) for a in node.args]
    if any(a is None for a in args):
        return None

    def additive(t):  # usable as "invariant plus k*log(c)"
        return t[0] == "A" or t[1] == 0.0

    def norm(kind, k):
        return ("H", 0.0) if k == 0.0 else (kind, float(k))

    if op in ("add", "sub"):
        a, b = args
        if a[0] == "H" and b[0] == "H" and a[1] == b[1]:
            return a
        if additive(a) and additive(b):
            return norm("A", a[1] + b[1] if op == "add" else a[1] - b[1])
        return None
    if op in ("mul", "div"):
        a, b = args
        if a[0] == "H" and b[0] == "H":
            return norm("H", a[1] + b[1] if op == "mul" else a[1] - b[1])
        # a log-type quantity may only be scaled by a numeric constant
        na, nb = node.args
        if a[0] == "A" and nb.op == CONST and (op == "mul" or nb.value != 0):
            return norm("A", a[1] * nb.value if op == "mul" else a[1] / nb.value)
        if op == "mul" and b[0] == "A" and na.op == CONST:
            return norm("A", b[1] * na.value)
        return None
    (a,) = args[:1]
    if op == "neg":
        return norm(a[0], -a[1]) if a[0] == "A" else a
    if op == "abs":
        return a if a[0] == "H" else None
    if op == "sign":
        return ("H", 0.0) if a[0] == "H" else None
    if op == "log":
        return norm("A", a[1]) if a[0] == "H" else None
    if op in ("ts_mean", "ts_min", "ts_max", "ts_delay"):
        return a
    if op == "ts_sum":
        return a if a[0] == "H" else norm("A", a[1] * int(node.window))
    if op in ("ts_std", "ts_delta"):
        return a if a[0] == "H" else ("H", 0.0)       # a constant shift cancels
    if op in ("ts_rank", "ts_zscore", "ts_corr"):
        return ("H", 0.0)                              # invariant to c**k > 0 and to shifts
    if op in ("cs_rank", "cs_zscore", "cs_demean"):
        return ("H", 0.0) if a[1] == 0.0 else None     # comparing levels across tickers
    return None  # pragma: no cover - every op is handled above


def is_scale_free(node: Union[Node, str]) -> bool:
    """True iff the signal does not depend on any ticker's price / volume scale.

    Precisely: the output is unchanged when one ticker's open / high / low /
    close are multiplied by ``c > 0`` and its volume is divided by ``c`` over
    its whole history.  That is the transformation relating a split-adjusted
    file to what was observable on the day, so a scale-free signal computed on
    back-adjusted data equals the point-in-time signal (see module docstring).
    """
    if isinstance(node, str):
        node = parse(node)
    t = _scale_type(node)
    return t is not None and t[1] == 0.0


def admissible(node: Union[Node, str], scale_free: bool = True,
               max_lookback: Union[int, None] = MAX_WINDOW) -> bool:
    """Search-space filter used by the generators: references data, is
    scale-free (if required) and needs at most ``max_lookback`` rows of history."""
    if isinstance(node, str):
        node = parse(node)
    if not leaves_used(node):
        return False
    if scale_free and not is_scale_free(node):
        return False
    return max_lookback is None or lookback(node) <= int(max_lookback)


# --------------------------------------------------------------------------- #
# Evaluation
# --------------------------------------------------------------------------- #
def _reference_frame(panel: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    if "close" in panel:
        return panel["close"]
    for v in panel.values():
        if isinstance(v, pd.DataFrame):
            return v
    raise DSLError("panel contains no DataFrame")


class _Evaluator:
    def __init__(self, panel: Mapping[str, pd.DataFrame]):
        self.panel = panel
        self.ref = _reference_frame(panel)
        self.shape = self.ref.shape
        self._leaf_cache: dict[str, np.ndarray] = {}
        self._memo: dict[Node, object] = {}

    def _field(self, name: str) -> np.ndarray:
        if name not in self.panel:
            raise DSLError(f"panel has no field {name!r}")
        df = self.panel[name]
        if df.shape != self.shape:
            raise DSLError(f"panel field {name!r} has shape {df.shape}, expected {self.shape}")
        return np.ascontiguousarray(df.to_numpy(dtype=float, na_value=np.nan))

    def leaf(self, name: str) -> np.ndarray:
        if name in self._leaf_cache:
            return self._leaf_cache[name]
        if name == "vwap_proxy":
            arr = (self.leaf("high") + self.leaf("low") + self.leaf("close")) / 3.0
        elif name == "returns" and "returns" not in self.panel:
            c = self.leaf("close")
            arr = np.full_like(c, np.nan)
            arr[1:] = c[1:] / c[:-1] - 1.0
        else:
            arr = self._field(name)
        arr = _clean(arr)
        self._leaf_cache[name] = arr
        return arr

    def _materialise(self, x) -> np.ndarray:
        if isinstance(x, np.ndarray):
            return x
        return np.full(self.shape, float(x))

    def compute(self, node: Node):
        if node in self._memo:
            return self._memo[node]
        if node.op == CONST:
            out = float(node.value)
        elif node.op in LEAVES:
            out = self.leaf(node.op)
        else:
            spec = OPS.get(node.op)
            if spec is None:
                raise DSLError(f"unknown operator {node.op!r}")
            args = [self.compute(a) for a in node.args]
            if spec.kind != "elementwise":
                args = [self._materialise(a) for a in args]
            if spec.windowed:
                out = spec.fn(*args, int(node.window))
            else:
                out = spec.fn(*args)
            if isinstance(out, np.ndarray) and out.ndim == 0:
                out = float(out)  # op applied to constants only, e.g. div(1, 0)
            out = _clean(out) if isinstance(out, np.ndarray) else _clean(float(out))
        self._memo[node] = out
        return out


def evaluate(node_or_str: Union[Node, str], panel: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    """Evaluate an expression on a panel -> DataFrame (dates x tickers).

    The result at date ``t`` depends only on panel rows ``<= t``.
    """
    node = parse(node_or_str)
    ev = _Evaluator(panel)
    with np.errstate(all="ignore"):
        out = ev._materialise(ev.compute(node))
        out = _clean(np.asarray(out, dtype=float))
    return pd.DataFrame(out, index=ev.ref.index, columns=ev.ref.columns)


# --------------------------------------------------------------------------- #
# Random generation, mutation, crossover
# --------------------------------------------------------------------------- #
_WINDOWS = (2, 3, 5, 10, 20, 40, 60, 120, 252)
_CONSTS = (0.5, 1.0, 2.0)
_TS_UNARY = tuple(n for n, s in OPS.items() if s.kind == "ts" and s.arity == 1)
_EW_UNARY = tuple(n for n, s in OPS.items() if s.kind == "elementwise" and s.arity == 1)
_EW_BINARY = tuple(n for n, s in OPS.items() if s.kind == "elementwise" and s.arity == 2)
_CS_UNARY = tuple(n for n, s in OPS.items() if s.kind == "cs")
# price-like leaves are oversampled slightly less than 'returns'/'volume' so that
# stationary inputs are common in random trees
_LEAF_POOL = ("close", "close", "open", "high", "low", "vwap_proxy",
              "volume", "volume", "returns", "returns", "returns")


def _as_rng(rng):
    if rng is None or isinstance(rng, (int, np.integer)):
        return np.random.default_rng(rng)
    return rng


def _randint(rng, n: int) -> int:
    """Uniform int in [0, n) for numpy Generators, RandomState or random.Random."""
    if hasattr(rng, "integers"):
        return int(rng.integers(0, n))
    if hasattr(rng, "randrange"):
        return int(rng.randrange(n))
    return int(rng.randint(0, n))  # legacy numpy RandomState (high exclusive)


def _rand(rng) -> float:
    return float(rng.random())


def _choice(rng, seq: Sequence):
    return seq[_randint(rng, len(seq))]


def _rand_window(rng, op: str) -> int:
    lo = max(OPS[op].min_window, 3 if op in ("ts_std", "ts_zscore", "ts_rank") else 1,
             5 if op == "ts_corr" else 1)
    pool = [w for w in _WINDOWS if w >= lo]
    if op in ("ts_delay", "ts_delta"):
        pool = [1] + pool
    return int(_choice(rng, pool))


def _rand_leaf(rng) -> Node:
    return Node(_choice(rng, _LEAF_POOL))


def _grow(rng, max_depth: int) -> Node:
    if max_depth <= 0 or _rand(rng) < 0.12:
        return _rand_leaf(rng)
    u = _rand(rng)
    if u < 0.45:
        op = _choice(rng, _TS_UNARY)
        return Node(op, (_grow(rng, max_depth - 1),), _rand_window(rng, op))
    if u < 0.70:
        op = _choice(rng, _EW_BINARY)
        left = _grow(rng, max_depth - 1)
        if _rand(rng) < 0.05:
            right = Node(CONST, value=float(_choice(rng, _CONSTS)))
        else:
            right = _grow(rng, max_depth - 1)
        return Node(op, (left, right))
    if u < 0.80:
        op = _choice(rng, _EW_UNARY)
        return Node(op, (_grow(rng, max_depth - 1),))
    if u < 0.92:
        op = _choice(rng, _CS_UNARY)
        return Node(op, (_grow(rng, max_depth - 1),))
    return Node("ts_corr", (_grow(rng, max_depth - 1), _grow(rng, max_depth - 1)),
                _rand_window(rng, "ts_corr"))


def random_expr(rng=None, max_depth: int = 3, *, scale_free: bool = True,
                max_lookback: Union[int, None] = MAX_WINDOW) -> Node:
    """Sample a random, grammatically valid expression of depth <= ``max_depth``.

    ``rng`` may be a ``numpy.random.Generator``, a ``random.Random``, an int
    seed or ``None``.  The tree always references at least one data field.

    By default the draw is restricted (by rejection) to the admissible search
    space: scale-free signals (see :func:`is_scale_free`) whose lookback is at
    most ``max_lookback`` rows.  Pass ``scale_free=False, max_lookback=None``
    for the unrestricted grammar.
    """
    rng = _as_rng(rng)
    max_depth = max(int(max_depth), 0)
    for _ in range(500):
        node = _grow(rng, max_depth)
        if not node.args and max_depth > 0:
            continue                      # a bare leaf only when nothing deeper is allowed
        if admissible(node, scale_free, max_lookback):
            return node
    return Node("returns")                # always admissible (lookback 1)


def _paths(node: Node, prefix: tuple = ()) -> Iterator[tuple]:
    yield prefix
    for i, a in enumerate(node.args):
        yield from _paths(a, prefix + (i,))


def _get(node: Node, path: tuple) -> Node:
    for i in path:
        node = node.args[i]
    return node


def _replace(node: Node, path: tuple, new: Node) -> Node:
    if not path:
        return new
    i = path[0]
    args = list(node.args)
    args[i] = _replace(args[i], path[1:], new)
    return Node(node.op, tuple(args), node.window, node.value)


def _same_signature_ops(op: str) -> list[str]:
    s = OPS[op]
    return [n for n, o in OPS.items()
            if n != op and o.arity == s.arity and o.windowed == s.windowed]


def _mutate_once(node: Node, rng) -> Node:
    paths = list(_paths(node))
    kind = _choice(rng, ("window", "window", "op", "op", "leaf", "subtree", "wrap", "hoist"))
    if kind == "window":
        cands = [p for p in paths if _get(node, p).window is not None]
        if cands:
            p = _choice(rng, cands)
            t = _get(node, p)
            lo = OPS[t.op].min_window
            if _rand(rng) < 0.5:
                w = _rand_window(rng, t.op)
            else:
                factor = _choice(rng, (0.5, 0.75, 1.5, 2.0))
                w = int(round(t.window * factor))
            w = int(min(max(w, lo, MIN_WINDOW), MAX_WINDOW))
            return _replace(node, p, Node(t.op, t.args, w))
        kind = "op"
    if kind == "op":
        cands = [p for p in paths if _get(node, p).op in OPS and _same_signature_ops(_get(node, p).op)]
        if cands:
            p = _choice(rng, cands)
            t = _get(node, p)
            new_op = _choice(rng, _same_signature_ops(t.op))
            w = t.window
            if w is not None:
                w = max(int(w), OPS[new_op].min_window)
            return _replace(node, p, Node(new_op, t.args, w))
        kind = "leaf"
    if kind == "leaf":
        cands = [p for p in paths if _get(node, p).op in LEAVES]
        if cands:
            p = _choice(rng, cands)
            old = _get(node, p).op
            pool = [l for l in LEAVES if l != old]
            return _replace(node, p, Node(_choice(rng, pool)))
        kind = "subtree"
    if kind == "hoist":
        cands = [p for p in paths if _get(node, p).args]
        if cands:
            p = _choice(rng, cands)
            t = _get(node, p)
            return _replace(node, p, _choice(rng, t.args))
        kind = "wrap"
    if kind == "wrap":
        p = _choice(rng, paths)
        t = _get(node, p)
        op = _choice(rng, _TS_UNARY + _CS_UNARY + _EW_UNARY)
        w = _rand_window(rng, op) if OPS[op].windowed else None
        return _replace(node, p, Node(op, (t,), w))
    # subtree replacement
    p = _choice(rng, paths)
    return _replace(node, p, random_expr(rng, 2))


def mutate(node: Union[Node, str], rng=None, *, scale_free: bool = True,
           max_lookback: Union[int, None] = MAX_WINDOW) -> Node:
    """Return a mutated copy (window / operator / leaf / subtree / wrap / hoist).

    The result is always a valid expression that references at least one data
    field, differs from the input where possible, has complexity
    <= ``_MAX_SEARCH_COMPLEXITY`` and is admissible (scale-free, lookback
    <= ``max_lookback``; see :func:`admissible`).  If no admissible mutant is
    found a fresh random expression is returned.
    """
    node = parse(node)
    rng = _as_rng(rng)
    base = to_str(node)
    for _ in range(60):
        cand = _mutate_once(node, rng)
        if (to_str(cand) != base and complexity(cand) <= _MAX_SEARCH_COMPLEXITY
                and admissible(cand, scale_free, max_lookback)):
            return cand
    return random_expr(rng, 2, scale_free=scale_free, max_lookback=max_lookback)


def crossover(a: Union[Node, str], b: Union[Node, str], rng=None, *, scale_free: bool = True,
              max_lookback: Union[int, None] = MAX_WINDOW) -> Node:
    """Replace a random subtree of ``a`` with a random subtree of ``b``.

    The child is admissible (see :func:`admissible`); if none is found, an
    admissible parent (or, failing that, a fresh random expression) is returned.
    """
    a = parse(a)
    b = parse(b)
    rng = _as_rng(rng)
    pa = list(_paths(a))
    pb = list(_paths(b))
    # prefer grafting below the root of ``a`` so that the child keeps part of ``a``
    inner_a = [p for p in pa if p] or pa
    for _ in range(60):
        p = _choice(rng, inner_a)
        donor = _get(b, _choice(rng, pb))
        child = _replace(a, p, donor)
        if complexity(child) <= _MAX_SEARCH_COMPLEXITY and admissible(child, scale_free, max_lookback):
            return child
    for parent in (a, b):
        if admissible(parent, scale_free, max_lookback):
            return parent
    return random_expr(rng, 2, scale_free=scale_free, max_lookback=max_lookback)
