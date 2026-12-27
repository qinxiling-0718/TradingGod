"""Trend desk PM: converts the latest experiment into a memo."""

from __future__ import annotations

import json
from datetime import datetime

from tg.agents.schemas import TrendMemo
from tg.evolution import ledger
from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore


def run(store: DuckDBStore, as_of: AsOf) -> dict:
    champion = ledger.get_champion(store, "trend")
    if not store.table_exists("experiment"):
        return TrendMemo(
            as_of=str(as_of),
            generated_at=datetime.now().isoformat(timespec="seconds"),
            desk="trend",
            champion=champion["artifact_id"] if champion else None,
            experiment_id=None,
            oos_sharpe=None,
            oos_max_drawdown=None,
            oos_turnover=None,
            notes=["no experiment yet; run `tg eval run` or `tg evolve run`"],
        ).to_dict()

    artifact_filter = champion["artifact_id"] if champion else "v0"
    df = store.query(
        "SELECT * FROM experiment WHERE desk = 'trend' AND artifact_id = ? "
        "ORDER BY created_at DESC LIMIT 1",
        [artifact_filter],
    )
    if df.empty:
        return TrendMemo(
            as_of=str(as_of),
            generated_at=datetime.now().isoformat(timespec="seconds"),
            desk="trend",
            champion=champion["artifact_id"] if champion else None,
            experiment_id=None,
            oos_sharpe=None,
            oos_max_drawdown=None,
            oos_turnover=None,
            notes=[f"no trend experiment recorded for artifact={artifact_filter}"],
        ).to_dict()

    row = df.iloc[0].to_dict()
    metrics = json.loads(row.get("metrics_json") or "{}")
    oos = metrics.get("oos", {})
    return TrendMemo(
        as_of=str(as_of),
        generated_at=datetime.now().isoformat(timespec="seconds"),
        desk="trend",
        champion=champion["artifact_id"] if champion else None,
        experiment_id=str(row["experiment_id"]),
        oos_sharpe=oos.get("sharpe"),
        oos_max_drawdown=oos.get("max_drawdown"),
        oos_turnover=oos.get("annualized_turnover"),
        invalidation=[
            "OOS Sharpe falls below the active champion",
            "OOS max drawdown exceeds 25%",
            "turnover exceeds 6x annualized",
        ],
        notes=[
            f"artifact={row['artifact_id']}",
            f"dataset_version={row['dataset_version']}",
        ],
    ).to_dict()
