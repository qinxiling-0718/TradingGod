"""Independent performance attribution scorecards.

Objective-only in v1: peer and manager inputs are not populated yet, so the
scorecard reports coverage explicitly instead of inventing neutral scores.
"""

from __future__ import annotations

import json
import math
from datetime import datetime

from tg.evolution import ledger
from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore

DATA_DATASETS = (
    "industry_price_daily",
    "index_daily_bar",
    "equity_bar",
    "income_q",
)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _num(mapping: dict, key: str, default: float = 0.0) -> float:
    value = mapping.get(key, default)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _catalog(store: DuckDBStore) -> tuple[float, dict, dict]:
    if not store.table_exists("dataset_catalog"):
        return 0.0, {}, {}
    df = store.query(
        "SELECT dataset, version, status, row_count FROM dataset_catalog "
        "ORDER BY version"
    )
    latest: dict[str, dict] = {}
    for row in df.to_dict("records"):
        latest[str(row["dataset"])] = row
    statuses = {
        name: (
            "empty"
            if int(row.get("row_count") or 0) == 0
            else str(row["status"])
        )
        for name, row in latest.items()
    }
    versions = {
        name: int(latest[name]["version"]) for name in DATA_DATASETS if name in latest
    }
    relevant = [statuses.get(name, "missing") for name in DATA_DATASETS]
    if all(status == "ok" for status in relevant):
        score = 100.0
    elif any(status == "missing" for status in relevant):
        score = 0.0
    else:
        score = 60.0
    return score, statuses, versions


def score_metrics(metrics: dict, data_score: float = 100.0) -> dict:
    oos = metrics.get("oos", {}) if isinstance(metrics, dict) else {}
    sharpe = _num(oos, "sharpe")
    max_drawdown = _num(oos, "max_drawdown")
    turnover = _num(oos, "annualized_turnover")
    hit_rate = _num(oos, "hit_rate")
    rank_ic = _num(oos, "rank_ic")
    excess = _num(oos, "annualized_excess")
    weeks = int(_num(oos, "weeks"))

    components = {
        "sharpe": _clamp(50.0 + 25.0 * sharpe),
        "drawdown": _clamp(100.0 - abs(max_drawdown) * 200.0),
        "excess": _clamp(50.0 + excess * 200.0),
        "calibration": _clamp(
            (50.0 + (hit_rate - 0.5) * 100.0) * 0.5
            + (50.0 + rank_ic * 300.0) * 0.5
        ),
        "turnover": _clamp(100.0 - max(0.0, turnover - 2.0) * 10.0),
        "data": float(data_score),
    }
    objective = (
        components["sharpe"] * 0.35
        + components["drawdown"] * 0.20
        + components["excess"] * 0.15
        + components["calibration"] * 0.15
        + components["turnover"] * 0.10
        + components["data"] * 0.05
    )

    flags: list[str] = []
    if weeks < 52:
        flags.append("low_sample")
    if turnover > 6.0:
        flags.append("high_turnover")
    if abs(max_drawdown) > 0.25:
        flags.append("deep_drawdown")
    if excess < 0:
        flags.append("negative_excess")
    if data_score < 100:
        flags.append("data_incomplete")

    severe = {
        "low_sample",
        "high_turnover",
        "deep_drawdown",
        "data_incomplete",
        "negative_excess",
    }
    if weeks < 52 or data_score == 0:
        recommendation = "insufficient_evidence"
    elif objective >= 75.0 and not (set(flags) & severe):
        recommendation = "promote"
    elif objective < 30.0 and weeks >= 52:
        recommendation = "retire"
    else:
        recommendation = "hold"

    return {
        "objective_score": round(objective, 1),
        "components": {key: round(value, 1) for key, value in components.items()},
        "metrics": {
            "sharpe": sharpe,
            "max_drawdown": max_drawdown,
            "annualized_turnover": turnover,
            "hit_rate": hit_rate,
            "rank_ic": rank_ic,
            "annualized_excess": excess,
            "weeks": weeks,
        },
        "flags": flags,
        "promotion_recommendation": recommendation,
    }


def _latest_experiment(store: DuckDBStore, desk: str) -> tuple[dict | None, dict | None]:
    champion = ledger.get_champion(store, desk)
    artifact = champion["artifact_id"] if champion else "v0"
    if not store.table_exists("experiment"):
        return champion, None
    df = store.query(
        "SELECT * FROM experiment WHERE desk = ? AND artifact_id = ? "
        "ORDER BY created_at DESC LIMIT 1",
        [desk, artifact],
    )
    if df.empty:
        df = store.query(
            "SELECT * FROM experiment WHERE desk = ? "
            "ORDER BY created_at DESC LIMIT 1",
            [desk],
        )
    return champion, (df.iloc[0].to_dict() if not df.empty else None)


def run(store: DuckDBStore, as_of: AsOf) -> dict:
    data_score, statuses, versions = _catalog(store)
    scorecards: list[dict] = []
    desks: list[dict] = []
    all_flags: set[str] = set()

    for desk in ("trend", "growth"):
        champion, experiment = _latest_experiment(store, desk)
        if experiment is None:
            desks.append(
                {
                    "desk": desk,
                    "status": "no_experiment",
                    "champion": champion["artifact_id"] if champion else None,
                }
            )
            continue

        metrics = json.loads(experiment.get("metrics_json") or "{}")
        scored = score_metrics(metrics, data_score)
        flags = list(scored["flags"])
        if champion is None:
            flags.append("no_champion")
        flags.append("peer_review_missing")
        flags.append("manager_review_missing")
        all_flags.update(flags)

        scorecard = {
            "agent_id": f"desk:{desk}",
            "scope": "desk",
            "desk": desk,
            "period": {
                "start": str(experiment.get("start_date"))[:10],
                "end": str(experiment.get("end_date"))[:10],
            },
            "as_of": str(as_of),
            "experiment_id": str(experiment.get("experiment_id")),
            "artifact_id": str(experiment.get("artifact_id")),
            "dataset_version": experiment.get("dataset_version"),
            "objective_score": scored["objective_score"],
            "peer_score": None,
            "manager_score": None,
            "total_score": scored["objective_score"],
            "score_scope": "objective_only",
            "coverage": 0.6,
            "confidence": "low" if scored["metrics"]["weeks"] < 52 else "medium",
            "components": scored["components"],
            "metrics": scored["metrics"],
            "flags": sorted(set(flags)),
            "promotion_recommendation": scored["promotion_recommendation"],
            "evidence_refs": [str(experiment.get("experiment_id"))],
        }
        scorecards.append(scorecard)
        desks.append(
            {
                "desk": desk,
                "status": "scored",
                "champion": champion["artifact_id"] if champion else None,
                "experiment_id": experiment.get("experiment_id"),
                "objective_score": scored["objective_score"],
                "recommendation": scored["promotion_recommendation"],
            }
        )

    notes = [
        "v1 scorecard is objective-only; peer and manager inputs are not populated.",
        "total_score equals objective_score until the missing inputs exist.",
    ]
    if data_score < 100:
        notes.append("some datasets are stale, empty, or missing; data quality score is reduced.")

    return {
        "as_of": str(as_of),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "status": "ok" if scorecards else "no_experiment",
        "coverage": {"objective": 0.6, "peer": 0.0, "manager": 0.0},
        "scorecards": scorecards,
        "desks": desks,
        "flags": sorted(all_flags),
        "notes": notes,
        "data_versions": versions,
        "dataset_status": statuses,
    }
