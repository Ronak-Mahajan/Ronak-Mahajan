"""aqr -- agentic alpha research harness.

An auditable loop in which proposer agents generate formulaic cross-sectional
equity factors, a critic gates them, and EVERY trial is counted so that
selection bias can be deflated.

Core (no optional dependencies):
    aqr.data      panels: real S&P 500 OHLCV or synthetic with a planted signal
    aqr.dsl       causal formulaic-factor language
    aqr.backtest  IC / long-short evaluation with explicit timing
    aqr.stats     Sharpe inference, deflated Sharpe, PBO, multiple testing
    aqr.agents    proposers, critic, library, ledger, orchestrator

Sub-modules are imported lazily so that ``import aqr`` stays cheap and never
fails because an optional piece (e.g. the anthropic SDK) is missing.
"""

from __future__ import annotations

import importlib

__version__ = "0.1.0"

_SUBMODULES = ("data", "dsl", "backtest", "stats", "agents")

_EXPORTS = {
    "load_panel": "data",
    "make_synthetic_panel": "data",
    "split_panel": "data",
    "Panel": "data",
    "parse": "dsl",
    "evaluate": "dsl",
    "to_str": "dsl",
    "complexity": "dsl",
    "evaluate_factor": "backtest",
}

__all__ = ["__version__", *_SUBMODULES, *_EXPORTS]


def __getattr__(name: str):
    if name in _SUBMODULES:
        return importlib.import_module(f"{__name__}.{name}")
    if name in _EXPORTS:
        return getattr(importlib.import_module(f"{__name__}.{_EXPORTS[name]}"), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(__all__)
