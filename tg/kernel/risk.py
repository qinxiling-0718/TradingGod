"""Two-book risk limits. Limits are per desk; never aggregate across desks."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RiskLimits:
    desk: str
    max_position_pct: float
    max_sector_pct: float
    max_drawdown: float
    max_annual_turnover: float


DESK_LIMITS: dict[str, RiskLimits] = {
    "trend": RiskLimits(
        desk="trend",
        max_position_pct=0.10,
        max_sector_pct=0.35,
        max_drawdown=0.20,
        max_annual_turnover=6.0,
    ),
    "growth": RiskLimits(
        desk="growth",
        max_position_pct=0.15,
        max_sector_pct=0.40,
        max_drawdown=0.30,
        max_annual_turnover=2.0,
    ),
}


def limits_for(desk: str) -> RiskLimits:
    if desk not in DESK_LIMITS:
        raise ValueError(f"Unknown desk: {desk}")
    return DESK_LIMITS[desk]
