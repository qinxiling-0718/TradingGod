"""Bounded evolution loop: propose -> evaluate -> select -> promote."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from tg.evolution import ledger
from tg.evolution.gates import evaluate_gates
from tg.kernel.asof import AsOf
from tg.kernel.evaluation import evaluate_trend
from tg.kernel.store import DuckDBStore


def _manifest(batch_id: str) -> dict:
    path = Path("methodology/candidates") / batch_id / "manifest.json"
    if not path.exists():
        raise FileNotFoundError(f"Batch manifest not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def run_batch(
    store: DuckDBStore,
    *,
    batch_id: str,
    as_of: AsOf,
    start: date,
    end: date,
    oos_start: Optional[date] = None,
) -> list[str]:
    manifest = _manifest(batch_id)
    evaluated: list[tuple[str, dict]] = []

    for candidate in manifest["candidates"]:
        result = evaluate_trend(
            store,
            as_of=as_of,
            artifact=candidate["artifact_path"],
            start=start,
            end=end,
            oos_start=oos_start,
        )
        experiment_id = ledger.save_experiment(store, result, batch_id=batch_id)
        evaluated.append((experiment_id, result.metrics))

    sharpes = [float(metrics["oos"]["sharpe"]) for _, metrics in evaluated]
    for experiment_id, metrics in evaluated:
        candidate_sharpe = float(metrics["oos"]["sharpe"])
        neighbors = [
            value
            for value in sharpes
            if abs(value - candidate_sharpe) <= 0.50
        ]
        ratio = len(neighbors) / max(len(sharpes), 1)
        ledger.update_metrics(
            store, experiment_id, {"stability_ratio": round(ratio, 4)}
        )

    return [experiment_id for experiment_id, _ in evaluated]


def promote(
    store: DuckDBStore,
    *,
    experiment_id: str,
    approve: bool,
) -> tuple[bool, str, int]:
    experiment = ledger.get_experiment(store, experiment_id)
    if experiment is None:
        return False, f"experiment not found: {experiment_id}", 2

    desk = str(experiment["desk"])
    candidate = json.loads(experiment["metrics_json"] or "{}")
    champion = ledger.get_champion(store, desk)
    champion_metrics = ledger.champion_metrics(store, desk)
    champion_artifact = champion["artifact_id"] if champion else None

    batch_id = experiment.get("batch_id")
    if batch_id:
        batch = ledger.batch_experiments(store, batch_id)
    else:
        batch = [experiment]
    batch_sharpes = [
        float(json.loads(row["metrics_json"] or "{}")["oos"]["sharpe"])
        for row in batch
        if row.get("metrics_json")
    ]

    weeks = int(candidate.get("oos", {}).get("weeks", 0))
    pit_ok = _catalog_ok(store, "industry_price_daily")
    gates = evaluate_gates(
        candidate,
        champion_metrics,
        batch_sharpes=batch_sharpes,
        n_trials=len(batch),
        weeks=weeks,
        pit_ok=pit_ok,
        scope_ok=True,
    )

    decision_id = f"D{datetime.now():%Y%m%d%H%M%S%f}"[:20]
    approved = bool(approve and gates.passed)
    ledger.record_decision(
        store,
        decision_id=decision_id,
        desk=desk,
        experiment_id=experiment_id,
        champion_before=champion_artifact,
        candidate_artifact=str(experiment["artifact_id"]),
        gate_json=gates.as_dict(),
        approved=approved,
        approver="human" if approve else "not-approved",
    )

    if not approve:
        return False, "human approval required (--approve)", 3
    if not gates.passed:
        return False, gates.reason, 1

    ledger.set_champion(
        store,
        desk=desk,
        artifact_id=str(experiment["artifact_id"]),
        artifact_hash=str(experiment["artifact_hash"] or ""),
        params=candidate.get("params", {}),
        source_dir=(
            Path("methodology") / "candidates" / str(batch_id) / str(experiment["artifact_id"])
            if batch_id
            else None
        ),
    )
    return True, f"promoted {experiment['artifact_id']} for {desk}", 0


def _catalog_ok(store: DuckDBStore, dataset: str) -> bool:
    if not store.table_exists("dataset_catalog"):
        return True
    df = store.query(
        "SELECT status FROM dataset_catalog WHERE dataset = ? "
        "ORDER BY version DESC LIMIT 1",
        [dataset],
    )
    if df.empty:
        return True
    return str(df.iloc[0]["status"]) == "ok"
