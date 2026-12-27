"""Promotion gates. Conservative by design; v1 requires human approval."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

MIN_OOS_SHARPE_UPLIFT = 0.15
MIN_FIRST_SHARPE = 1.0
MAX_DRAWDOWN = 0.25
MAX_DRAWDOWN_SLIPPAGE = 0.03
MAX_TURNOVER = 6.0
MAX_TURNOVER_RATIO = 1.3
MIN_STABILITY_RATIO = 0.60
STABILITY_BAND = 0.50
MAX_P_VALUE = 0.10


@dataclass(frozen=True)
class GateCheck:
    name: str
    passed: bool
    value: float
    threshold: float

    def as_dict(self) -> dict:
        return {
            "passed": self.passed,
            "value": round(self.value, 4),
            "threshold": self.threshold,
        }


@dataclass(frozen=True)
class GateResult:
    passed: bool
    checks: dict[str, GateCheck]
    reason: str

    def as_dict(self) -> dict:
        return {
            "passed": self.passed,
            "reason": self.reason,
            "checks": {name: check.as_dict() for name, check in self.checks.items()},
        }


def _metric(metrics: Optional[dict], path: list[str], default: float = 0.0) -> float:
    current = metrics or {}
    for key in path:
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
    try:
        return float(current)
    except (TypeError, ValueError):
        return default


def evaluate_gates(
    candidate: dict,
    champion: Optional[dict],
    *,
    batch_sharpes: list[float],
    n_trials: int,
    weeks: int,
    pit_ok: bool = True,
    scope_ok: bool = True,
) -> GateResult:
    oos_sharpe = _metric(candidate, ["oos", "sharpe"])
    oos_mdd = _metric(candidate, ["oos", "max_drawdown"])
    oos_turnover = _metric(candidate, ["oos", "annualized_turnover"])
    champion_sharpe = _metric(champion, ["oos", "sharpe"])
    champion_mdd = _metric(champion, ["oos", "max_drawdown"])
    champion_turnover = _metric(champion, ["oos", "annualized_turnover"])

    checks: dict[str, GateCheck] = {}

    uplift = oos_sharpe - champion_sharpe if champion else oos_sharpe - MIN_FIRST_SHARPE
    checks["oos_sharpe_uplift"] = GateCheck(
        "oos_sharpe_uplift",
        uplift >= MIN_OOS_SHARPE_UPLIFT,
        uplift,
        MIN_OOS_SHARPE_UPLIFT,
    )

    drawdown_limit = -MAX_DRAWDOWN
    if champion:
        drawdown_limit = max(drawdown_limit, champion_mdd - MAX_DRAWDOWN_SLIPPAGE)
    checks["max_drawdown"] = GateCheck(
        "max_drawdown",
        oos_mdd >= drawdown_limit,
        oos_mdd,
        drawdown_limit,
    )

    turnover_limit = MAX_TURNOVER
    if champion:
        turnover_limit = min(
            turnover_limit, max(champion_turnover, 1e-9) * MAX_TURNOVER_RATIO
        )
    checks["turnover"] = GateCheck(
        "turnover",
        oos_turnover <= turnover_limit,
        oos_turnover,
        turnover_limit,
    )

    neighbors = [
        value
        for value in batch_sharpes
        if abs(value - oos_sharpe) <= STABILITY_BAND
    ]
    stability_ratio = len(neighbors) / max(len(batch_sharpes), 1)
    checks["parameter_stability"] = GateCheck(
        "parameter_stability",
        stability_ratio >= MIN_STABILITY_RATIO,
        stability_ratio,
        MIN_STABILITY_RATIO,
    )

    if weeks > 0:
        deflated = oos_sharpe - math.sqrt(
            2.0 * math.log(max(n_trials, 1)) / weeks
        )
    else:
        deflated = -1.0
    checks["multiple_testing"] = GateCheck(
        "multiple_testing",
        deflated > 0.0,
        deflated,
        0.0,
    )

    checks["data_pit"] = GateCheck(
        "data_pit", bool(pit_ok), 1.0 if pit_ok else 0.0, 1.0
    )
    checks["scope"] = GateCheck(
        "scope", bool(scope_ok), 1.0 if scope_ok else 0.0, 1.0
    )

    passed = all(check.passed for check in checks.values())
    failed = [name for name, check in checks.items() if not check.passed]
    reason = "all gates passed" if passed else "failed: " + ", ".join(failed)
    return GateResult(passed=passed, checks=checks, reason=reason)
