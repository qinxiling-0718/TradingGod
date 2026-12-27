"""Core data model for the supply-demand cycle ledger.

The ledger records *timestamped, sourced* evidence, not opinions. Phase
classification is deliberately deterministic and explainable: every phase
decision can be traced back to a small number of signal buckets.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class Phase(str, Enum):
    """Supply-demand cycle phases, ordered."""

    GERMINATION = "萌芽"
    VALIDATION = "验证"
    ACCELERATION = "加速"
    CROWDING = "拥挤"
    REVERSAL = "反转"


PHASE_ORDER: tuple[Phase, ...] = (
    Phase.GERMINATION,
    Phase.VALIDATION,
    Phase.ACCELERATION,
    Phase.CROWDING,
    Phase.REVERSAL,
)


def next_phase(phase: Phase | None) -> Phase | None:
    """Return the next phase in the linear sequence (None at the end)."""
    if phase is None:
        return Phase.GERMINATION
    index = PHASE_ORDER.index(phase)
    if index + 1 >= len(PHASE_ORDER):
        return None
    return PHASE_ORDER[index + 1]


class Signal(str, Enum):
    """Mechanical signal bucket used by the phase classifier."""

    DEMAND_UP = "需求上行"
    PRICE_UP = "涨价"
    TIGHTNESS = "供给紧张"
    SUPPLY_DISCIPLINE = "对手扩产受约束"
    EXPANSION_ANNOUNCED = "扩产公告"
    EXPANSION_ONLINE = "新产能投产"
    EASING = "供给缓和"


class Direction(str, Enum):
    """Impact of an evidence item on the up-cycle thesis."""

    POSITIVE = "利好景气"
    NEGATIVE = "利空景气"
    NEUTRAL = "中性"


class Verification(str, Enum):
    """How well an evidence item has been verified."""

    CONFIRMED = "已确认"
    PARTIAL = "部分确认"
    UNVERIFIED = "待核实"


# Weight of each verification level when classifying phases.
EVIDENCE_WEIGHTS: dict[Verification, float] = {
    Verification.CONFIRMED: 1.0,
    Verification.PARTIAL: 0.5,
    Verification.UNVERIFIED: 0.0,
}


@dataclass(frozen=True)
class Evidence:
    """One timestamped, sourced observation about a chain node."""

    evidence_id: str
    chain_id: str
    node: str
    indicator: str
    statement: str
    signal: Signal
    direction: Direction
    verification: Verification
    observed_at: str = "待核实"
    source: str = "待补"
    source_type: str = "待补"
    note: str = ""

    def to_row(self) -> dict[str, Any]:
        """Flatten to a row for DuckDB storage."""
        return {
            "evidence_id": self.evidence_id,
            "chain_id": self.chain_id,
            "node": self.node,
            "indicator": self.indicator,
            "statement": self.statement,
            "signal": self.signal.value,
            "direction": self.direction.value,
            "verification": self.verification.value,
            "observed_at": self.observed_at,
            "source": self.source,
            "source_type": self.source_type,
            "note": self.note,
        }

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "Evidence":
        """Rebuild an Evidence object from a stored row."""
        return cls(
            evidence_id=str(row["evidence_id"]),
            chain_id=str(row["chain_id"]),
            node=str(row["node"]),
            indicator=str(row["indicator"]),
            statement=str(row["statement"]),
            signal=Signal(str(row["signal"])),
            direction=Direction(str(row["direction"])),
            verification=Verification(str(row["verification"])),
            observed_at=str(row.get("observed_at", "待核实")),
            source=str(row.get("source", "待补")),
            source_type=str(row.get("source_type", "待补")),
            note=str(row.get("note", "")),
        )
