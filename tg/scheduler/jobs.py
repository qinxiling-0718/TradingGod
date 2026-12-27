"""Fixed-cadence jobs. No daemon: an external scheduler calls `tg schedule due`."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import yaml

from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore
from tg.scheduler import state

SCHEDULE_PATH = Path("config/schedule.yaml")


def load_schedule() -> list[dict]:
    payload = yaml.safe_load(SCHEDULE_PATH.read_text(encoding="utf-8")) or {}
    return payload.get("jobs", [])


def due_jobs(day: date) -> list[dict]:
    due: list[dict] = []
    for job in load_schedule():
        freq = str(job.get("freq", "")).lower()
        if freq == "daily":
            due.append(job)
        elif freq == "weekly" and day.weekday() == int(job.get("weekday", 4)):
            due.append(job)
        elif freq == "monthly" and day.day == int(job.get("day", 1)):
            due.append(job)
        elif (
            freq == "quarterly"
            and day.day == int(job.get("day", 1))
            and day.month in {1, 4, 7, 10}
        ):
            due.append(job)
    return due


def run_due(
    store: DuckDBStore,
    *,
    day: date,
    dry_run: bool = False,
) -> list[dict]:
    results: list[dict] = []
    for job in due_jobs(day):
        name = str(job["name"])
        if state.already_ran(store, name, day):
            results.append({"job": name, "status": "skipped"})
            continue
        if dry_run:
            results.append({"job": name, "status": "due"})
            continue

        started = datetime.now()
        try:
            detail = _dispatch(store, job, day)
            state.record(
                store,
                job_name=name,
                run_date=day,
                status="success",
                started_at=started,
                detail=detail,
            )
            results.append({"job": name, "status": "success", "detail": detail})
        except Exception as exc:  # noqa: BLE001 - job ledger must capture failures
            state.record(
                store,
                job_name=name,
                run_date=day,
                status="failed",
                started_at=started,
                detail=str(exc)[:500],
            )
            results.append({"job": name, "status": "failed", "detail": str(exc)})
    return results


def _dispatch(store: DuckDBStore, job: dict, day: date) -> str:
    from tg.agents import runtime

    name = str(job["name"])
    as_of = AsOf(day)

    if name in ("data_quality", "morning_data_sync"):
        _, payload = runtime.run_role(store, role="data_steward", as_of=as_of)
        return f"stale={payload['datasets_stale']} missing={payload['datasets_missing']}"

    if name in ("market_regime", "morning_order_push"):
        _, payload = runtime.run_role(store, role="trend_market_regime", as_of=as_of)
        return f"regime={payload.get('regime')} confidence={payload.get('confidence')}"

    if name == "performance_review":
        _, payload = runtime.run_role(store, role="performance_attribution", as_of=as_of)
        return f"scorecards={len(payload.get('scorecards', []))}"

    if name in ("trend_eval", "walk_forward"):
        from tg.evolution import ledger
        from tg.kernel.evaluation import evaluate_trend

        champion = ledger.get_champion(store, "trend")
        artifact = "champion" if champion else "v0"
        result = evaluate_trend(
            store,
            as_of=as_of,
            artifact=artifact,
            start=date(2015, 1, 1),
            end=day,
        )
        experiment_id = ledger.save_experiment(store, result)
        return f"experiment={experiment_id} oos_sharpe={result.metrics['oos']['sharpe']:.2f}"

    if name == "methodology_review":
        _, payload = runtime.run_role(store, role="growth_pm", as_of=as_of)
        return "growth memo written; human review required"

    return f"no-op: {name}"
