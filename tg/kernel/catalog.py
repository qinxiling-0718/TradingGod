"""Dataset catalog and ingest-run ledger."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import datetime
from typing import Optional

import pandas as pd

from tg.kernel.contracts import DATASETS, KERNEL_DATASETS
from tg.kernel.store import DuckDBStore


def init_kernel(store: DuckDBStore) -> None:
    """Create all canonical and kernel tables if missing."""
    for spec in KERNEL_DATASETS.values():
        store.ensure_table(spec)
    for spec in DATASETS.values():
        store.ensure_table(spec)


def spec_hash(spec) -> str:
    payload = json.dumps(asdict(spec), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def register_dataset(
    store: DuckDBStore,
    dataset: str,
    *,
    version: int = 1,
    status: str = "ok",
) -> dict:
    """Refresh the catalog row for one dataset from its actual table.

    A new version is appended only when row count or max knowledge time
    changes, so backtests can pin a reproducible dataset version.
    """
    spec = DATASETS[dataset]
    store.ensure_table(KERNEL_DATASETS["dataset_catalog"])
    row_count = 0
    max_knowledge: Optional[datetime] = None
    if store.table_exists(dataset):
        row = store.query(
            f'SELECT count(*) AS n, max("knowledge_time") AS mk FROM "{dataset}"'
        ).iloc[0]
        row_count = int(row["n"])
        max_knowledge = row["mk"]

    current = store.query(
        "SELECT * FROM dataset_catalog WHERE dataset = ? "
        "ORDER BY version DESC LIMIT 1",
        [dataset],
    )
    if not current.empty:
        latest = current.iloc[0].to_dict()
        same_rows = int(latest.get("row_count") or 0) == row_count
        same_knowledge = (
            (pd.isna(latest.get("max_knowledge_time")) and pd.isna(max_knowledge))
            or latest.get("max_knowledge_time") == max_knowledge
        )
        same_spec = latest.get("spec_hash") == spec_hash(spec)
        if same_rows and same_knowledge and same_spec:
            store.execute(
                "UPDATE dataset_catalog SET created_at = ?, status = ? "
                "WHERE dataset = ? AND version = ?",
                [datetime.now(), status, dataset, int(latest["version"])],
            )
            return {**latest, "status": status}

    next_version = (
        int(current.iloc[0]["version"]) + 1 if not current.empty else version
    )
    record = {
        "dataset": dataset,
        "version": next_version,
        "spec_hash": spec_hash(spec),
        "row_count": row_count,
        "max_knowledge_time": max_knowledge,
        "created_at": datetime.now(),
        "status": status,
    }
    store.upsert_df("dataset_catalog", pd.DataFrame([record]))
    return record


def refresh_catalog(store: DuckDBStore) -> pd.DataFrame:
    for dataset in DATASETS:
        if store.table_exists(dataset):
            register_dataset(store, dataset)
    return store.read_df("dataset_catalog", order_by="dataset")


def catalog_snapshot(store: DuckDBStore) -> list[dict]:
    if not store.table_exists("dataset_catalog"):
        return []
    df = store.read_df("dataset_catalog", order_by="dataset")
    return df.to_dict("records")
