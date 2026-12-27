"""PIT visibility tests."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from tg.api.fundamentals import get_fundamentals
from tg.api.industry import get_industry_prices
from tg.kernel.asof import AsOf, AsOfRequiredError


def _income_row(rev: int, revenue: float, knowledge: str) -> dict:
    return {
        "ts_code": "600183.SH",
        "report_period": date(2024, 3, 31),
        "rev": rev,
        "ann_date": date(2024, 4, 30) if rev == 1 else date(2024, 8, 30),
        "revenue": revenue,
        "net_profit": revenue / 10,
        "eps": 0.1,
        "yoy": 0.2,
        "event_time": date(2024, 3, 31),
        "knowledge_time": pd.Timestamp(knowledge),
        "source": "test",
        "quality_flag": "ok",
        "ingest_run_id": "test",
        "schema_version": 1,
    }


def test_asof_hides_future_restatement(store):
    store.upsert_df(
        "income_q",
        pd.DataFrame(
            [
                _income_row(1, 100.0, "2024-04-30 18:00:00"),
                _income_row(2, 90.0, "2024-08-30 18:00:00"),
            ]
        ),
    )

    early = get_fundamentals(AsOf(date(2024, 5, 1)), store)
    assert len(early) == 1
    assert early.iloc[0]["revenue"] == 100.0

    late = get_fundamentals(AsOf(date(2024, 9, 1)), store)
    assert len(late) == 2
    assert set(late["rev"].tolist()) == {1, 2}


def test_asof_is_required(store):
    with pytest.raises(AsOfRequiredError):
        get_industry_prices(None, store)
