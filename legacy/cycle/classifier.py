"""Deterministic phase classifier with explicit conditions.

Rules are ordered from most advanced/risky to earliest. Each rule lists
required signal thresholds, an optional "any of" group, and optional maximum
thresholds (used to stop a stale signal from blocking a reversal call).

Verification weights:
  - 已确认 = 1.0
  - 部分确认 = 0.5
  - 待核实 = 0.0 in strict mode, 0.5 in scenario mode
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from cycle.models import (
    EVIDENCE_WEIGHTS,
    Evidence,
    Phase,
    Signal,
    Verification,
)

UNVERIFIED_SCENARIO_WEIGHT = 0.5


@dataclass(frozen=True)
class PhaseAssessment:
    """Explainable result of one classification run."""

    phase: Optional[Phase]
    confidence: float
    coverage: float
    support_quality: float
    signals: dict[Signal, float]
    matched: tuple[str, ...]
    missing: tuple[str, ...]

    @property
    def is_conclusive(self) -> bool:
        return self.phase is not None


# (phase, required thresholds, any-of thresholds, max thresholds)
_RULES: tuple[
    tuple[
        Phase,
        tuple[tuple[Signal, float], ...],
        tuple[tuple[Signal, float], ...],
        tuple[tuple[Signal, float], ...],
    ],
    ...,
] = (
    (
        Phase.REVERSAL,
        ((Signal.EASING, 2.0),),
        (),
        ((Signal.PRICE_UP, 1.0),),
    ),
    (
        Phase.ACCELERATION,
        (
            (Signal.PRICE_UP, 2.0),
            (Signal.TIGHTNESS, 1.0),
            (Signal.DEMAND_UP, 1.0),
            (Signal.EXPANSION_ANNOUNCED, 1.0),
        ),
        (),
        (),
    ),
    (
        Phase.CROWDING,
        (
            (Signal.EXPANSION_ONLINE, 1.0),
            (Signal.EXPANSION_ANNOUNCED, 2.0),
        ),
        (),
        ((Signal.PRICE_UP, 2.0),),
    ),
    (
        Phase.VALIDATION,
        ((Signal.DEMAND_UP, 1.0),),
        ((Signal.PRICE_UP, 1.0), (Signal.TIGHTNESS, 1.0)),
        (),
    ),
    (
        Phase.GERMINATION,
        ((Signal.DEMAND_UP, 1.0),),
        (),
        (),
    ),
)


def classify(
    evidence: list[Evidence],
    include_unverified: bool = False,
) -> PhaseAssessment:
    """Classify the cycle phase from evidence.

    Args:
        evidence: Evidence items for one chain.
        include_unverified: If True, unverified leads count at half weight
            (a scenario check, not a conclusion).
    """
    unverified_weight = (
        UNVERIFIED_SCENARIO_WEIGHT if include_unverified else 0.0
    )
    totals: dict[Signal, float] = {}
    verified: dict[Signal, float] = {}

    for item in evidence:
        weight = EVIDENCE_WEIGHTS[item.verification]
        if item.verification is Verification.UNVERIFIED:
            weight = unverified_weight
        if weight <= 0:
            continue

        totals[item.signal] = totals.get(item.signal, 0.0) + weight
        verified[item.signal] = verified.get(item.signal, 0.0) + EVIDENCE_WEIGHTS[
            item.verification
        ]

    for phase, required, any_of, maximums in _RULES:
        required_ok = all(
            totals.get(signal, 0.0) >= threshold
            for signal, threshold in required
        )
        if not required_ok:
            continue

        if any_of and not any(
            totals.get(signal, 0.0) >= threshold
            for signal, threshold in any_of
        ):
            continue

        if any(
            totals.get(signal, 0.0) >= threshold
            for signal, threshold in maximums
        ):
            continue

        return _build_assessment(
            phase=phase,
            totals=totals,
            verified=verified,
            required=required,
            any_of=any_of,
        )

    return PhaseAssessment(
        phase=None,
        confidence=0.0,
        coverage=0.0,
        support_quality=0.0,
        signals=totals,
        matched=(),
        missing=("没有足够的已确认或部分确认证据触发任何阶段规则",),
    )


def _build_assessment(
    phase: Phase,
    totals: dict[Signal, float],
    verified: dict[Signal, float],
    required: tuple[tuple[Signal, float], ...],
    any_of: tuple[tuple[Signal, float], ...],
) -> PhaseAssessment:
    matched: list[str] = []
    missing: list[str] = []
    coverages: list[float] = []

    for signal, threshold in required:
        value = totals.get(signal, 0.0)
        coverages.append(min(1.0, value / threshold))
        matched.append(f"{signal.value} {value:.1f}/{threshold:.1f}")

    if any_of:
        best_signal, best_threshold, best_value = max(
            ((s, t, totals.get(s, 0.0)) for s, t in any_of),
            key=lambda item: min(1.0, item[2] / item[1]),
        )
        if best_value >= best_threshold:
            coverages.append(1.0)
            matched.append(
                f"{best_signal.value} {best_value:.1f}/{best_threshold:.1f}"
            )
        else:
            coverages.append(0.0)
            options = " 或 ".join(s.value for s, _ in any_of)
            missing.append(f"{options} 均未达到阈值")

    coverage = sum(coverages) / len(coverages) if coverages else 0.0

    relevant = {signal for signal, _ in required} | {
        signal for signal, _ in any_of
    }
    total_weight = sum(totals.get(signal, 0.0) for signal in relevant)
    verified_weight = sum(verified.get(signal, 0.0) for signal in relevant)
    support_quality = (
        verified_weight / total_weight if total_weight > 0 else 0.0
    )

    confidence = coverage * (0.3 + 0.7 * support_quality)

    return PhaseAssessment(
        phase=phase,
        confidence=round(confidence, 2),
        coverage=round(coverage, 2),
        support_quality=round(support_quality, 2),
        signals=totals,
        matched=tuple(matched),
        missing=tuple(missing),
    )
