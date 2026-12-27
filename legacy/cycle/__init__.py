"""Supply-demand cycle state machine for growth/prosperity investing.

Public API:
    from cycle import CCL_PCB_CHAIN, EvidenceLedger, classify

    ledger = EvidenceLedger()
    ledger.sync_seed()
    evidence = ledger.all("ccl_pcb")
    assessment = classify(evidence)
    print(assessment.phase, assessment.confidence)
"""

from cycle.chain import CCL_PCB_CHAIN, ChainDefinition, CheckItem, IndicatorRule
from cycle.classifier import PhaseAssessment, classify
from cycle.ledger import EvidenceLedger
from cycle.models import (
    Direction,
    EVIDENCE_WEIGHTS,
    Evidence,
    Phase,
    Signal,
    Verification,
    next_phase,
)

__all__ = [
    "CCL_PCB_CHAIN",
    "ChainDefinition",
    "CheckItem",
    "Direction",
    "EVIDENCE_WEIGHTS",
    "Evidence",
    "EvidenceLedger",
    "IndicatorRule",
    "Phase",
    "PhaseAssessment",
    "Signal",
    "Verification",
    "classify",
    "next_phase",
]
