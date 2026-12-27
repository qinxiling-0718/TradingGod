"""Dataset catalog versioning tests."""

from __future__ import annotations

from datetime import date

import pandas as pd

from tg.kernel.catalog import register_dataset


def _row(day: str, close: float) -> dict:
    return {
        "sector_code": "sw_semiconductor",
        "sector_name": "半导体",
        "trade_date": date.fromisoformat(day),
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "volume": 1.0,
        "amount": 1.0,
        "sw_code": "801081",
        "event_time": date.fromisoformat(day),
        "knowledge_time": pd.Timestamp(day) + pd.Timedelta(hours=15),
        "source": "test",
        "quality_flag": "ok",
        "ingest_run_id": "t",
        "schema_version": 1,
    }


def test_catalog_bumps_only_when_data_changes(store):
    first = register_dataset(store, "industry_price_daily")
    assert first["version"] == 1

    store.upsert_df("industry_price_daily", pd.DataFrame([_row("2026-12-09", 100.0)]))
    second = register_dataset(store, "industry_price_daily")
    assert second["version"] == 2

    third = register_dataset(store, "industry_price_daily")
    assert third["version"] == 2

    store.upsert_df("industry_price_daily", pd.DataFrame([_row("2026-12-10", 101.0)]))
    fourth = register_dataset(store, "industry_price_daily")
    assert fourth["version"] == 3
