"""Agentic alpha research: proposers -> critic -> ledger/library -> one-shot test.

    from aqr.agents import (ResearchLoop, Critic, TrialLedger, FactorLibrary, final_evaluation,
                            ClassicFactorProposer, RandomGrammarProposer, EvolutionaryProposer, LLMProposer)

    loop = ResearchLoop(train, valid,
                        proposers=[ClassicFactorProposer(), RandomGrammarProposer(seed=1),
                                   EvolutionaryProposer(seed=2), LLMProposer()],
                        critic=Critic(min_tstat=2.5), budget=300, seed=0,
                        ledger=TrialLedger("runs/ledger.jsonl", mode="fresh"))
    result = loop.run()                       # never sees the test panel
    report = final_evaluation(result.library, test, result.ledger,
                              panel_train=train, panel_valid=valid, loop_result=result)
"""
from .base import Proposer, Trial, scalar_metrics
from .critic import Critic, Verdict
from .ledger import TrialLedger
from .library import FactorLibrary, FactorRecord, cs_rank_centered, signal_correlation
from .orchestrator import LoopResult, ResearchLoop, concat_panels, final_evaluation, format_report
from .proposers import (CLASSIC_FACTORS, DEFAULT_LLM_MODEL, ClassicFactorProposer, EvolutionaryProposer,
                        LLMProposer, RandomGrammarProposer)

__all__ = [
    "Proposer", "Trial", "scalar_metrics",
    "Critic", "Verdict",
    "TrialLedger",
    "FactorLibrary", "FactorRecord", "signal_correlation", "cs_rank_centered",
    "ResearchLoop", "LoopResult", "final_evaluation", "format_report", "concat_panels",
    "ClassicFactorProposer", "RandomGrammarProposer", "EvolutionaryProposer", "LLMProposer",
    "CLASSIC_FACTORS", "DEFAULT_LLM_MODEL",
]
