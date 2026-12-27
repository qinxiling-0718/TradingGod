"""Experiment ledger, champion registry, and promotion decisions."""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

from tg.kernel.catalog import init_kernel
from tg.kernel.evaluation import EvaluationResult
from tg.kernel.store import DuckDBStore


def _ensure(store: DuckDBStore) -> None:
    init_kernel(store)


def next_experiment_id(store: DuckDBStore) -> str:
    _ensure(store)
    row = store.query("SELECT count(*) AS n FROM experiment").iloc[0]
    return f"E{int(row['n']) + 1:04d}"


def save_experiment(
    store: DuckDBStore,
    result: EvaluationResult,
    *,
    batch_id: Optional[str] = None,
) -> str:
    _ensure(store)
    experiment_id = next_experiment_id(store)
    row = {
        "experiment_id": experiment_id,
        "batch_id": batch_id,
        "desk": result.desk,
        "artifact_id": result.artifact_id,
        "artifact_hash": result.artifact_hash,
        "dataset_version": result.dataset_version,
        "start_date": result.start,
        "end_date": result.end,
        "status": "evaluated",
        "metrics_json": result.metrics_json(),
        "created_at": datetime.now(),
    }
    store.upsert_df("experiment", pd.DataFrame([row]))
    if result.folds:
        folds = pd.DataFrame(
            [
                {
                    "experiment_id": experiment_id,
                    "fold_name": fold["fold_name"],
                    "start_date": fold.get("start_date"),
                    "end_date": fold.get("end_date"),
                    "metrics_json": json.dumps(
                        fold.get("metrics", {}), ensure_ascii=False, sort_keys=True
                    ),
                }
                for fold in result.folds
            ]
        )
        store.upsert_df("experiment_fold", folds)
    return experiment_id


def get_experiment(store: DuckDBStore, experiment_id: str) -> Optional[dict]:
    _ensure(store)
    df = store.query("SELECT * FROM experiment WHERE experiment_id = ?", [experiment_id])
    return df.iloc[0].to_dict() if not df.empty else None


def batch_experiments(store: DuckDBStore, batch_id: str) -> list[dict]:
    _ensure(store)
    df = store.query(
        "SELECT * FROM experiment WHERE batch_id = ? ORDER BY experiment_id",
        [batch_id],
    )
    return df.to_dict("records")


def update_metrics(
    store: DuckDBStore, experiment_id: str, extra: dict
) -> None:
    record = get_experiment(store, experiment_id)
    if record is None:
        return
    metrics = json.loads(record["metrics_json"] or "{}")
    metrics.update(extra)
    store.execute(
        "UPDATE experiment SET metrics_json = ? WHERE experiment_id = ?",
        [json.dumps(metrics, ensure_ascii=False, sort_keys=True), experiment_id],
    )


def get_champion(store: DuckDBStore, desk: str) -> Optional[dict]:
    _ensure(store)
    df = store.query(
        "SELECT * FROM methodology_registry WHERE desk = ? AND status = 'active' "
        "ORDER BY activated_at DESC LIMIT 1",
        [desk],
    )
    return df.iloc[0].to_dict() if not df.empty else None


def champion_metrics(store: DuckDBStore, desk: str) -> Optional[dict]:
    champion = get_champion(store, desk)
    if not champion:
        return None
    df = store.query(
        "SELECT metrics_json FROM experiment WHERE artifact_id = ? "
        "AND desk = ? ORDER BY created_at DESC LIMIT 1",
        [champion["artifact_id"], desk],
    )
    if df.empty:
        return None
    return json.loads(df.iloc[0]["metrics_json"] or "{}")


def set_champion(
    store: DuckDBStore,
    *,
    desk: str,
    artifact_id: str,
    artifact_hash: str,
    params: dict,
    rules_hash: str = "",
    prompts_hash: str = "",
    source_dir: Optional[Path] = None,
) -> None:
    _ensure(store)
    store.execute(
        "UPDATE methodology_registry SET status = 'retired' "
        "WHERE desk = ? AND status = 'active'",
        [desk],
    )
    store.upsert_df(
        "methodology_registry",
        pd.DataFrame(
            [
                {
                    "desk": desk,
                    "artifact_id": artifact_id,
                    "artifact_hash": artifact_hash,
                    "status": "active",
                    "params_json": json.dumps(
                        params, ensure_ascii=False, sort_keys=True
                    ),
                    "rules_hash": rules_hash,
                    "prompts_hash": prompts_hash,
                    "activated_at": datetime.now(),
                }
            ]
        ),
    )

    # Materialize a stable champion artifact so the scheduler does not depend
    # on a candidate directory that may be pruned later.
    if source_dir and source_dir.exists():
        champion_dir = Path("methodology") / "desks" / desk / "champion"
        champion_dir.mkdir(parents=True, exist_ok=True)
        (champion_dir / "params.json").write_text(
            json.dumps(params, indent=2, sort_keys=True), encoding="utf-8"
        )
        for name in ("rules.md",):
            source = source_dir / name
            if source.exists():
                shutil.copy2(source, champion_dir / name)
        prompts = source_dir / "prompts"
        if prompts.exists():
            shutil.copytree(prompts, champion_dir / "prompts", dirs_exist_ok=True)


def record_decision(
    store: DuckDBStore,
    *,
    decision_id: str,
    desk: str,
    experiment_id: str,
    champion_before: Optional[str],
    candidate_artifact: str,
    gate_json: dict,
    approved: bool,
    approver: str,
) -> None:
    _ensure(store)
    store.upsert_df(
        "promotion_decision",
        pd.DataFrame(
            [
                {
                    "decision_id": decision_id,
                    "desk": desk,
                    "experiment_id": experiment_id,
                    "champion_before": champion_before,
                    "candidate_artifact": candidate_artifact,
                    "gate_json": json.dumps(
                        gate_json, ensure_ascii=False, sort_keys=True
                    ),
                    "approved": approved,
                    "approver": approver,
                    "created_at": datetime.now(),
                }
            ]
        ),
    )
