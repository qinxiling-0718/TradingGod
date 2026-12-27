"""Performance attribution scorecard tests."""

from __future__ import annotations

import json
from datetime import date, datetime

import pandas as pd

from tg.agents.backoffice.performance_attribution import run, score_metrics
from tg.kernel.asof import AsOf

GOOD_METRICS = {
    "oos": {
        "sharpe": 1.5,
        "max_drawdown": -0.10,
        "annualized_turnover": 3.0,
        "hit_rate": 0.60,
        "rank_ic": 0.05,
        "annualized_excess": 0.05,
        "weeks": 100,
    }
}


def test_score_metrics_good_candidate():
    scored = score_metrics(GOOD_METRICS, data_score=100.0)
    assert scored["objective_score"] > 70
    assert "high_turnover" not in scored["flags"]
    assert scored["promotion_recommendation"] == "promote"


def test_score_metrics_flags_bad_candidate():
    metrics = {
        "oos": {
            "sharpe": 0.1,
            "max_drawdown": -0.50,
            "annualized_turnover": 12.0,
            "hit_rate": 0.45,
            "rank_ic": -0.02,
            "annualized_excess": -0.10,
            "weeks": 30,
        }
    }
    scored = score_metrics(metrics, data_score=60.0)
    assert "low_sample" in scored["flags"]
    assert "high_turnover" in scored["flags"]
    assert "deep_drawdown" in scored["flags"]
    assert scored["promotion_recommendation"] == "insufficient_evidence"


def _catalog_row(dataset: str) -> dict:
    return {
        "dataset": dataset,
        "version": 2,
        "spec_hash": "test",
        "row_count": 100,
        "max_knowledge_time": datetime(2026, 12, 9),
        "created_at": datetime.now(),
        "status": "ok",
    }


def _experiment_row() -> dict:
    return {
        "experiment_id": "E0001",
        "batch_id": "B_TEST",
        "desk": "trend",
        "artifact_id": "v0",
        "artifact_hash": "abc",
        "dataset_version": 2,
        "start_date": date(2015, 1, 1),
        "end_date": date(2026, 12, 10),
        "status": "evaluated",
        "metrics_json": json.dumps(GOOD_METRICS),
        "created_at": datetime.now(),
    }


def test_run_writes_desk_scorecard(store):
    from tg.agents.backoffice.performance_attribution import DATA_DATASETS

    store.upsert_df(
        "dataset_catalog",
        pd.DataFrame([_catalog_row(name) for name in DATA_DATASETS]),
    )
    store.upsert_df("experiment", pd.DataFrame([_experiment_row()]))

    payload = run(store, AsOf(date(2026, 12, 10)))

    assert payload["status"] == "ok"
    assert len(payload["scorecards"]) == 1
    scorecard = payload["scorecards"][0]
    assert scorecard["experiment_id"] == "E0001"
    assert scorecard["objective_score"] > 70
    assert scorecard["promotion_recommendation"] == "promote"
    assert "peer_review_missing" in scorecard["flags"]
    assert payload["desks"][1]["status"] == "no_experiment"
