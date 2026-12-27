"""Memo schemas shared by all agent roles."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any


@dataclass
class DataQualityMemo:
    as_of: str
    generated_at: str
    datasets_ok: int
    datasets_stale: int
    datasets_missing: int
    datasets_empty: int = 0
    stale_names: list[str] = field(default_factory=list)
    missing_names: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TrendMemo:
    as_of: str
    generated_at: str
    desk: str
    champion: str | None
    experiment_id: str | None
    oos_sharpe: float | None
    oos_max_drawdown: float | None
    oos_turnover: float | None
    invalidation: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CycleMemo:
    as_of: str
    generated_at: str
    desk: str
    phase: str | None
    evidence_balance: dict[str, int] = field(default_factory=dict)
    what_changed: list[str] = field(default_factory=list)
    what_unverified: list[str] = field(default_factory=list)
    next_checkpoints: list[str] = field(default_factory=list)
    invalidation: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
