"""Proposer agents: where candidate factors come from.

* :class:`ClassicFactorProposer`  - seeds textbook anomalies (priors, not search)
* :class:`RandomGrammarProposer`  - uniform draws from the DSL grammar (the null search)
* :class:`EvolutionaryProposer`   - mutate / crossover the best-by-TRAIN trials
* :class:`LLMProposer`            - Claude reads the ledger summary and proposes
                                    expressions (no-op without credentials)

All proposers are handed the ledger as TRAIN views (``Trial.train_view()``:
validation metrics and validation-dependent outcomes are stripped by the
research loop before the call); every expression they emit is counted as a
trial by the orchestrator whatever happens to it.

Search space.  The random and evolutionary proposers only emit *admissible*
expressions (``dsl.admissible``): scale-free per ticker, and with a lookback
no longer than ``max_lookback`` rows.  Both are properties of the formula
alone, so filtering on them consults no data and is not a trial.  Anything
else that reaches the critic (an LLM or a hand-written proposal that breaks
either rule) is rejected there and counted.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
from collections import Counter
from typing import Optional, Sequence

import numpy as np

from .base import Trial, get_dsl, metric

__all__ = ["RandomGrammarProposer", "EvolutionaryProposer", "ClassicFactorProposer", "LLMProposer",
           "CLASSIC_FACTORS", "DEFAULT_LLM_MODEL"]

log = logging.getLogger("aqr.agents")

DEFAULT_LLM_MODEL = "claude-opus-5-5"


def _history_keys(history: Sequence[Trial]) -> set[str]:
    seen = set()
    for t in history:
        if t.canonical:
            seen.add(t.canonical)
        if t.expr:
            seen.add(t.expr)
    return seen


def _canon(dsl, expr: str) -> Optional[str]:
    try:
        return dsl.to_str(dsl.parse(expr))
    except Exception:
        return None


def _tighten(constraints: dict, max_lookback: Optional[int]) -> None:
    if max_lookback is not None:
        cur = constraints.get("max_lookback")
        constraints["max_lookback"] = int(max_lookback) if cur is None else int(min(cur, max_lookback))


def _gen(fn, *args, scale_free: bool = True, max_lookback: Optional[int] = 252):
    """Call a DSL generator with the search-space constraints (a stub DSL
    without those keyword arguments is called without them)."""
    try:
        return fn(*args, scale_free=scale_free, max_lookback=max_lookback)
    except TypeError:
        return fn(*args)


# --------------------------------------------------------------------------- #
# classics
# --------------------------------------------------------------------------- #
#: name -> (expression, one-line rationale).  Signs are chosen so that a HIGHER
#: signal predicts HIGHER future returns according to the published anomaly.
CLASSIC_FACTORS: dict[str, tuple[str, str]] = {
    "short_term_reversal_5d": ("neg(ts_sum(returns, 5))",
                               "Jegadeesh (1990) / Lehmann (1990): last week's losers bounce"),
    "momentum_12_1": ("div(ts_delay(close, 21), ts_delay(close, 252))",
                      "Jegadeesh & Titman (1993): 12-month return skipping the last month"),
    "low_volatility_60d": ("neg(ts_std(returns, 60))",
                           "Ang et al. (2006) / Blitz & van Vliet (2007): low-vol anomaly"),
    "volume_shock_5_60": ("div(ts_mean(volume, 5), ts_mean(volume, 60))",
                          "Gervais, Kaniel & Mingelgrin (2001): high-volume return premium"),
    "amihud_illiquidity_21d": ("ts_mean(div(abs(returns), mul(close, volume)), 21)",
                               "Amihud (2002): |return| per dollar volume; illiquidity premium"),
    "reversal_1d": ("neg(returns)", "one-day reversal (bid-ask bounce / liquidity provision)"),
    "max_effect_21d": ("neg(ts_max(returns, 21))", "Bali, Cakici & Whitelaw (2011): lottery-stock MAX effect"),
    "high_52w_proximity": ("div(close, ts_max(high, 252))", "George & Hwang (2004): nearness to 52-week high"),
    "price_volume_corr_10d": ("neg(ts_corr(close, volume, 10))",
                              "Kakushadze (2016) 101 Alphas style price-volume divergence"),
    "zscore_reversal_20d": ("neg(ts_zscore(close, 20))", "Bollinger-style mean reversion to the 20d mean"),
    "intraday_position": ("neg(div(sub(close, low), sub(high, low)))",
                          "close location in the day's range; closes near the high revert"),
    "momentum_6_1": ("div(ts_delay(close, 21), ts_delay(close, 126))", "6-month momentum skipping a month"),
}


class ClassicFactorProposer:
    """Seeds well-known factors.  Emits each at most once, in a fixed order, and
    returns [] once exhausted (it does not search)."""

    def __init__(self, factors: Optional[dict] = None, name: str = "classic", dsl=None):
        self.name = name
        src = factors if factors is not None else CLASSIC_FACTORS
        self.factors: list[tuple[str, str]] = [
            (k, v[0] if isinstance(v, (tuple, list)) else v) for k, v in src.items()
        ]
        self._emitted: set[str] = set()
        self._dsl = dsl

    def propose(self, history: list[Trial], n: int) -> list[str]:
        seen = _history_keys(history)
        try:
            dsl = get_dsl(self._dsl)
        except Exception:
            dsl = None
        out = []
        for fname, expr in self.factors:
            if len(out) >= n:
                break
            canon = _canon(dsl, expr) if dsl is not None else expr
            if expr in self._emitted or expr in seen or (canon and canon in seen):
                continue
            self._emitted.add(expr)
            out.append(expr)
        return out


# --------------------------------------------------------------------------- #
# random grammar
# --------------------------------------------------------------------------- #
class RandomGrammarProposer:
    """Uniform random expressions from the DSL grammar: the 'monkey' baseline.
    Anything it gets accepted is the benchmark for what blind search finds."""

    def __init__(self, seed: int = 0, max_depth: int = 3, name: str = "random", dsl=None,
                 scale_free: bool = True, max_lookback: Optional[int] = 252):
        self.name = name
        self.max_depth = int(max_depth)
        self.rng = np.random.default_rng(seed)
        self._dsl = dsl
        self.constraints = {"scale_free": bool(scale_free), "max_lookback": max_lookback}

    def set_search_space(self, max_lookback: Optional[int] = None) -> None:
        """Called by the research loop: never emit a formula needing more history than its burn-in."""
        _tighten(self.constraints, max_lookback)

    def propose(self, history: list[Trial], n: int) -> list[str]:
        dsl = get_dsl(self._dsl)
        seen = _history_keys(history)
        out: list[str] = []
        for _ in range(max(20, 20 * n)):
            if len(out) >= n:
                break
            s = dsl.to_str(_gen(dsl.random_expr, self.rng, self.max_depth, **self.constraints))
            if s in seen:
                continue
            seen.add(s)
            out.append(s)
        return out


# --------------------------------------------------------------------------- #
# evolutionary
# --------------------------------------------------------------------------- #
def _strip_neg(expr: str) -> Optional[str]:
    """'neg(X)' -> 'X' if the outer call is neg(...) wrapping the whole string."""
    s = expr.strip()
    if not (s.startswith("neg(") and s.endswith(")")):
        return None
    depth = 0
    for i, ch in enumerate(s):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and i != len(s) - 1:
                return None
    return s[4:-1].strip()


class EvolutionaryProposer:
    """Genetic search over expressions, using TRAIN fitness only.

    Parents: the ``pool_size`` evaluated trials with the largest |fitness|
    (default fitness = train rank-IC NW t-stat).  Children come from
    ``dsl.mutate`` / ``dsl.crossover`` (tournament selection), plus *sign
    flips*: a parent with a strongly negative fitness is re-proposed as
    ``neg(parent)`` - an explicit, counted trial rather than a silent
    orientation step.  Falls back to random expressions with no usable history.
    """

    def __init__(self, seed: int = 0, max_depth: int = 3, pool_size: int = 20, p_crossover: float = 0.3,
                 tournament: int = 3, flip_threshold: float = 1.5, fitness_key: str = "ic_tstat_nw",
                 name: str = "evolutionary", dsl=None, scale_free: bool = True,
                 max_lookback: Optional[int] = 252):
        self.constraints = {"scale_free": bool(scale_free), "max_lookback": max_lookback}
        self.name = name
        self.max_depth = int(max_depth)
        self.pool_size = int(pool_size)
        self.p_crossover = float(p_crossover)
        self.tournament = int(tournament)
        self.flip_threshold = float(flip_threshold)
        self.fitness_key = fitness_key
        self.rng = np.random.default_rng(seed)
        self._dsl = dsl

    def set_search_space(self, max_lookback: Optional[int] = None) -> None:
        """Called by the research loop: never emit a formula needing more history than its burn-in."""
        _tighten(self.constraints, max_lookback)

    # -- selection ---------------------------------------------------------- #
    def _pool(self, history: Sequence[Trial]) -> list[tuple[str, float]]:
        best: dict[str, float] = {}
        for t in history:
            f = metric(t.metrics_train, self.fitness_key)
            if not math.isfinite(f):
                continue
            key = t.canonical or t.expr
            if key not in best or abs(f) > abs(best[key]):
                best[key] = f
        ranked = sorted(best.items(), key=lambda kv: -abs(kv[1]))
        return ranked[: self.pool_size]

    def _pick(self, pool: list[tuple[str, float]]) -> tuple[str, float]:
        k = min(self.tournament, len(pool))
        idx = self.rng.choice(len(pool), size=k, replace=False)
        return max((pool[int(i)] for i in idx), key=lambda kv: abs(kv[1]))

    def propose(self, history: list[Trial], n: int) -> list[str]:
        dsl = get_dsl(self._dsl)
        seen = _history_keys(history)
        pool = self._pool(history)
        out: list[str] = []

        def _emit(s: Optional[str]) -> None:
            if s and s not in seen and len(out) < n:
                seen.add(s)
                out.append(s)

        if not pool:
            for _ in range(20 * max(n, 1)):
                if len(out) >= n:
                    break
                _emit(dsl.to_str(_gen(dsl.random_expr, self.rng, self.max_depth, **self.constraints)))
            return out

        # 1) sign flips of strongly negative parents (at most ~1/3 of the batch)
        max_flips = max(1, n // 3)
        for expr, fit in pool:
            if len(out) >= max_flips:
                break
            if fit <= -self.flip_threshold:
                inner = _strip_neg(expr)
                _emit(_canon(dsl, inner if inner is not None else f"neg({expr})"))

        # 2) mutation / crossover
        for _ in range(30 * max(n, 1)):
            if len(out) >= n:
                break
            try:
                pa, _ = self._pick(pool)
                if len(pool) >= 2 and self.rng.random() < self.p_crossover:
                    pb, _ = self._pick(pool)
                    child = _gen(dsl.crossover, dsl.parse(pa), dsl.parse(pb), self.rng, **self.constraints)
                else:
                    child = _gen(dsl.mutate, dsl.parse(pa), self.rng, **self.constraints)
                _emit(dsl.to_str(child))
            except Exception as e:  # a broken parent string must not kill the round
                log.debug("evolutionary operator failed: %s", e)
        return out


# --------------------------------------------------------------------------- #
# LLM
# --------------------------------------------------------------------------- #
_STATIC_GRAMMAR = """Expressions are nested function calls; no infix operators.
Leaves: open, high, low, close, volume, returns, vwap_proxy, or a numeric constant.
Window d is an integer literal in [1, 252] and is always the LAST argument.
Ops: add(x,y) sub(x,y) mul(x,y) div(x,y) neg(x) abs(x) log(x) sign(x)
     ts_mean(x,d) ts_std(x,d) ts_sum(x,d) ts_min(x,d) ts_max(x,d) ts_rank(x,d)
     ts_delta(x,d) ts_delay(x,d) ts_corr(x,y,d) ts_zscore(x,d)
     cs_rank(x) cs_zscore(x) cs_demean(x)
Examples: "cs_rank(neg(div(ts_delta(close, 5), close)))", "div(ts_mean(volume, 5), ts_mean(volume, 60))"
Signals must be scale-free per ticker (unchanged if one stock's prices are multiplied by c and its volumes
divided by c): no raw price or volume levels compared across stocks.  Total lookback <= 252 days.
"""

_SYSTEM_PROMPT = """You are a quantitative researcher proposing formulaic cross-sectional equity factors \
for a daily long-short strategy on US stocks (signal known at the close of day t, traded with a one-day lag, \
top-minus-bottom quintile, dollar neutral, transaction costs charged on turnover).

Every expression you propose is backtested on a TRAIN period and logged in an append-only ledger. The ledger \
counts every trial - including yours that fail - and the final result is deflated for the total number of \
trials (deflated Sharpe ratio), so spraying near-duplicates or parameter sweeps is penalised. Prefer a small \
number of economically motivated, mutually different ideas over variations of one idea.

A critic then gates each expression: it must parse, stay under the complexity limit, be scale-free per \
ticker (see the grammar), keep its total lookback within the limit, have enough coverage, and show a POSITIVE \
train rank-IC t-stat above the threshold (a higher signal must predict higher returns - wrap in neg(...) if \
your idea predicts lower returns). Expressions that clear the train gate are then checked for redundancy and \
on held-out data; those outcomes are deliberately never shown to you, so treat every factor listed as having \
passed the train gate as something a new proposal must not be redundant with.

DSL grammar (the only syntax that parses):
{grammar}

Rules:
- Use only the ops and leaves above; windows are integer literals in [1, 252] as the last argument.
- Only daily OHLCV is available: no fundamentals, no sector data, no market index.
- Never compare a raw price or volume level across stocks (cs_rank(close), neg(volume), ...): the data is \
split-adjusted, so levels embed future split factors. Use returns, ratios, ts_rank / ts_zscore / ts_corr, \
log differences or dollar volume mul(close, volume).
- Do not repeat any expression that already appears in the ledger summary.
- Give each expression a one-sentence economic rationale."""

_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "expressions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"expr": {"type": "string"}, "rationale": {"type": "string"}},
                "required": ["expr", "rationale"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["expressions"],
    "additionalProperties": False,
}


class LLMProposer:
    """Claude as a proposer (Anthropic Python SDK, Messages API).

    Given a summary of the ledger (TRAIN information only: see
    :meth:`ledger_summary`) and the DSL grammar it returns new expressions.  Degrades gracefully: with no ``ANTHROPIC_API_KEY``
    (and no injected ``client``), with the SDK not installed, or on any API
    error, ``propose`` returns ``[]`` and records why in ``last_error`` - the
    loop simply continues with the other proposers.

    Notes on the request (claude-opus-5-5): thinking is adaptive (always on for
    this model; depth via ``output_config.effort``), sampling parameters are not
    sent, the reply is constrained to JSON with ``output_config.format``, and
    by default the request opts in to server-side refusal fallbacks
    (``client.beta.messages.create`` with beta ``server-side-fallback-2026-07-01``
    and ``fallbacks="default"``); set ``refusal_fallback=False`` to use the
    plain ``client.messages.create``.
    """

    FALLBACK_BETA = "server-side-fallback-2026-07-01"

    def __init__(self, model: str = DEFAULT_LLM_MODEL, client=None, max_tokens: int = 16000,
                 effort: str = "medium", top_k: int = 20, n_recent_rejects: int = 15,
                 refusal_fallback: bool = True, name: str = "llm", dsl=None, critic_config: Optional[dict] = None):
        self.name = name
        self.model = model
        self.max_tokens = int(max_tokens)
        self.effort = effort
        self.top_k = int(top_k)
        self.n_recent_rejects = int(n_recent_rejects)
        self.refusal_fallback = bool(refusal_fallback)
        self.critic_config = critic_config or {}
        self._client = client
        self._dsl = dsl
        self._warned = False
        self.last_error: Optional[str] = None
        self.last_rationales: dict[str, str] = {}
        self.n_calls = 0
        self.usage = {"input_tokens": 0, "output_tokens": 0}
        self.max_lookback: Optional[int] = None

    def set_search_space(self, max_lookback: Optional[int] = None) -> None:
        """Called by the research loop with its train burn-in; quoted in the prompt."""
        if max_lookback is not None:
            self.max_lookback = int(max_lookback)

    # -- availability ------------------------------------------------------- #
    @property
    def available(self) -> bool:
        if self._client is not None:
            return True
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return False
        try:
            import anthropic  # noqa: F401
        except Exception:
            return False
        return True

    def _get_client(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
        return self._client

    # -- prompt ------------------------------------------------------------- #
    def system_prompt(self) -> str:
        grammar = _STATIC_GRAMMAR
        try:
            d = get_dsl(self._dsl)
            if hasattr(d, "grammar_description"):
                grammar = d.grammar_description()
        except Exception:
            pass
        return _SYSTEM_PROMPT.format(grammar=grammar)

    def ledger_summary(self, history: Sequence[Trial]) -> str:
        """Compact text view of the ledger built from TRAIN information only.

        Every trial is first reduced to its :meth:`Trial.train_view`, so the
        prompt cannot contain a validation number, a validation rejection, or
        which factors were accepted (acceptance requires passing validation,
        and a "too correlated with library factor X" rejection would reveal
        that X did).  The model sees which trials cleared the train
        significance gate and nothing about what happened to them afterwards.
        Validation thresholds are left out of the quoted critic config too.
        """
        hist = [t.train_view() for t in history if not t.is_duplicate]
        evaluated = [t for t in hist if t.evaluated and math.isfinite(t.train("ic_tstat_nw"))]
        passed = [t for t in hist if t.stage == "passed_train"]
        lines = [f"Trials so far: {len(hist)} (backtested: {len(evaluated)}, "
                 f"cleared the train significance gate: {len(passed)})."]
        cfg = {k: v for k, v in self.critic_config.items() if "valid" not in k.lower()}
        if self.max_lookback is not None:
            cfg["max_lookback"] = self.max_lookback
        if cfg:
            lines.append("Critic thresholds (train gates): " + json.dumps(cfg, sort_keys=True))
        stages = Counter(t.stage for t in hist if t.stage != "passed_train")
        if stages:
            lines.append("Rejections by train gate: " + ", ".join(f"{k}={v}" for k, v in stages.most_common()))

        def row(t: Trial) -> str:
            return (f"  {t.canonical or t.expr} | rank_ic={t.train('rank_ic_mean'):+.4f} "
                    f"t={t.train('ic_tstat_nw'):+.2f} net_sharpe={t.train('ls_sharpe'):+.2f} "
                    f"turnover={t.train('turnover'):.2f}")

        if passed:
            lines.append("Cleared the train significance gate (new factors must not be redundant with these):")
            lines += [row(t) for t in passed]
        if evaluated:
            top = sorted(evaluated, key=lambda t: -t.train("ic_tstat_nw"))[: self.top_k]
            lines.append(f"Top {len(top)} trials by TRAIN rank-IC t-stat:")
            lines += [row(t) + (" | cleared train gate" if t.stage == "passed_train" else f" | rejected: {t.stage}")
                      for t in top]
            bottom = sorted(evaluated, key=lambda t: t.train("ic_tstat_nw"))[: max(3, self.top_k // 4)]
            lines.append("Most NEGATIVE train t-stats (their negation may be a candidate):")
            lines += [row(t) for t in bottom]
        rejects = [t for t in hist if t.stage != "passed_train"][-self.n_recent_rejects:]
        if rejects:
            lines.append("Most recent train-gate rejections:")
            lines += [f"  {t.expr[:160]} -> {t.reason[:120]}" for t in rejects]
        return "\n".join(lines)

    def user_prompt(self, history: Sequence[Trial], n: int) -> str:
        return (f"{self.ledger_summary(history)}\n\n"
                f"Propose exactly {n} new factor expressions in the DSL. Return JSON matching the schema: "
                f'{{"expressions": [{{"expr": "...", "rationale": "..."}}]}}.')

    # -- parsing ------------------------------------------------------------ #
    @staticmethod
    def parse_response_text(text: str) -> list[tuple[str, str]]:
        """Extract (expr, rationale) pairs from the model's reply.  Tolerates a
        bare JSON list, fenced JSON, or one expression per line."""
        text = (text or "").strip()
        m = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
        candidates = [text] + ([m.group(1).strip()] if m else [])
        b0, b1 = text.find("{"), text.rfind("}")
        if 0 <= b0 < b1:
            candidates.append(text[b0:b1 + 1])
        l0, l1 = text.find("["), text.rfind("]")
        if 0 <= l0 < l1:
            candidates.append(text[l0:l1 + 1])
        for cand in candidates:
            try:
                data = json.loads(cand)
            except (json.JSONDecodeError, TypeError):
                continue
            items = data.get("expressions", data.get("factors", [])) if isinstance(data, dict) else data
            out = []
            if isinstance(items, list):
                for it in items:
                    if isinstance(it, str):
                        out.append((it.strip(), ""))
                    elif isinstance(it, dict) and isinstance(it.get("expr", it.get("expression")), str):
                        out.append((it.get("expr", it.get("expression")).strip(), str(it.get("rationale", ""))))
            if out:
                return out
        # last resort: lines that look like DSL calls
        out = []
        for line in text.splitlines():
            line = line.strip().strip("`\",- ").strip()
            if re.fullmatch(r"[a-z_]+\(.*\)", line):
                out.append((line, ""))
        return out

    # -- the call ----------------------------------------------------------- #
    def _request_kwargs(self, history: Sequence[Trial], n: int) -> dict:
        return dict(
            model=self.model,
            max_tokens=self.max_tokens,
            system=self.system_prompt(),
            messages=[{"role": "user", "content": self.user_prompt(history, n)}],
            thinking={"type": "adaptive"},
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": _OUTPUT_SCHEMA}},
        )

    def _call(self, client, kwargs: dict):
        if self.refusal_fallback:
            return client.beta.messages.create(betas=[self.FALLBACK_BETA], fallbacks="default", **kwargs)
        return client.messages.create(**kwargs)

    def propose(self, history: list[Trial], n: int) -> list[str]:
        self.last_error = None
        if n <= 0:
            return []
        if not self.available:
            self.last_error = "LLM proposer disabled: ANTHROPIC_API_KEY not set or anthropic SDK not installed"
            if not self._warned:
                log.warning(self.last_error)
                self._warned = True
            return []
        try:
            client = self._get_client()
            response = self._guarded_call(client, self._request_kwargs(history, n))
        except Exception as e:  # construction / unexpected failure: degrade, never crash the loop
            self.last_error = f"{type(e).__name__}: {str(e)[:300]}"
            log.warning("LLM proposer failed: %s", self.last_error)
            return []
        if response is None:
            return []
        self.n_calls += 1
        usage = getattr(response, "usage", None)
        for k in self.usage:
            self.usage[k] += int(getattr(usage, k, 0) or 0)
        if getattr(response, "stop_reason", None) == "refusal":
            self.last_error = "model refused the request"
            log.warning("LLM proposer: %s", self.last_error)
            return []
        text = next((b.text for b in getattr(response, "content", []) if getattr(b, "type", None) == "text"), "")
        pairs = self.parse_response_text(text)
        if not pairs:
            self.last_error = "no expressions found in model output" + (
                " (hit max_tokens)" if getattr(response, "stop_reason", None) == "max_tokens" else "")
            return []
        seen = _history_keys(history)
        out: list[str] = []
        for expr, why in pairs:
            if expr and expr not in seen and expr not in out:
                out.append(expr)
                self.last_rationales[expr] = why
            if len(out) >= n:
                break
        return out

    def _guarded_call(self, client, kwargs: dict):
        """Run the request; map SDK errors to ``last_error`` and return None."""
        try:
            import anthropic
        except Exception:
            anthropic = None  # injected fake client without the SDK installed
        if anthropic is None:
            return self._call(client, kwargs)
        try:
            return self._call(client, kwargs)
        except anthropic.BadRequestError as e:
            self.last_error = f"bad request: {e.message}"
        except anthropic.AuthenticationError:
            self.last_error = "authentication failed: check ANTHROPIC_API_KEY"
        except anthropic.PermissionDeniedError:
            self.last_error = "permission denied for this API key / model"
        except anthropic.NotFoundError:
            self.last_error = f"model or endpoint not found: {self.model}"
        except anthropic.RateLimitError:
            self.last_error = "rate limited after SDK retries"
        except anthropic.APIStatusError as e:
            self.last_error = f"API error {e.status_code}: {e.message}"
        except anthropic.APIConnectionError:
            self.last_error = "network error reaching the Anthropic API"
        log.warning("LLM proposer: %s", self.last_error)
        return None
