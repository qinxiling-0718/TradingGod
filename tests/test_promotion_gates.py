"""Promotion gate and human-approval tests."""

from __future__ import annotations

import json
from datetime import date, datetime

import pandas as pd

from tg.evolution import ledger
from tg.evolution.gates import evaluate_gates
from tg.evolution.loop import promote


def _candidate() -> dict:
    return {
        "oos": {
            "sharpe": 1.5,
            "max_drawdown": -0.15,
            "annualized_turnover": 3.0,
            "weeks": 100,
        },
        "params": {"lookback_weeks": 12},
    }


def test_gates_pass_well_formed_candidate():
    result = evaluate_gates(
        _candidate(),
        None,
        batch_sharpes=[1.5, 1.45, 1.40],
        n_trials=3,
        weeks=100,
    )
    assert result.passed


def test_gates_reject_high_turnover():
    candidate = _candidate()
    candidate["oos"]["annualized_turnover"] = 9.0
    result = evaluate_gates(
        candidate,
        None,
        batch_sharpes=[1.5],
        n_trials=1,
        weeks=100,
    )
    assert not result.passed
    assert "turnover" in result.reason


def _insert_experiment(store, experiment_id: str = "E0001") -> None:
    row = {
        "experiment_id": experiment_id,
        "batch_id": "B_TEST",
        "desk": "trend",
        "artifact_id": "candidate_a",
        "artifact_hash": "abc",
        "dataset_version": 1,
        "start_date": date(2015, 1, 1),
        "end_date": date(2026, 5, 29),
        "status": "evaluated",
        "metrics_json": json.dumps(_candidate()),
        "created_at": datetime.now(),
    }
    store.upsert_df("experiment", pd.DataFrame([row]))
    store.upsert_df(
        "dataset_catalog",
        pd.DataFrame(
            [
                {
                    "dataset": "industry_price_daily",
                    "version": 1,
                    "spec_hash": "x",
                    "row_count": 1,
                    "max_knowledge_time": None,
                    "created_at": datetime.now(),
                    "status": "ok",
                }
            ]
        ),
    )


def test_promote_requires_human_approval(store):
    _insert_experiment(store)
    ok, message, exit_code = promote(store, experiment_id="E0001", approve=False)
    assert not ok
    assert exit_code == 3
    assert "approval" in message
    decision = store.query("SELECT approved FROM promotion_decision").iloc[0]
    assert not decision["approved"]


def test_promote_with_approval_sets_champion(store):
    _insert_experiment(store)
    ok, _, exit_code = promote(store, experiment_id="E0001", approve=True)
    assert ok
    assert exit_code == 0
    champion = ledger.get_champion(store, "trend")
    assert champion is not None
    assert champion["artifact_id"] == "candidate_a"
