"""Migration idempotency test."""

from __future__ import annotations

from datetime import date

import pandas as pd

from tg.ingest.migrate_legacy import migrate_industry_prices


def test_migrate_industry_prices_is_idempotent(store):
    source = pd.DataFrame(
        [
            {
                "代码": "801081",
                "date": pd.Timestamp("2026-01-05"),
                "收盘": 1000.0,
                "开盘": 990.0,
                "最高": 1010.0,
                "最低": 980.0,
                "成交量": 10.0,
                "成交额": 1000.0,
                "sw_code": "801081",
                "sector_code": "sw_semiconductor",
                "sector_name": "半导体",
            },
            {
                "代码": "801081",
                "date": pd.Timestamp("2026-01-06"),
                "收盘": 1010.0,
                "开盘": 1000.0,
                "最高": 1020.0,
                "最低": 995.0,
                "成交量": 11.0,
                "成交额": 1100.0,
                "sw_code": "801081",
                "sector_code": "sw_semiconductor",
                "sector_name": "半导体",
            },
        ]
    )
    store.write_df("sw_index_daily", source)

    first = migrate_industry_prices(store)
    second = migrate_industry_prices(store)

    count = store.query("SELECT count(*) AS n FROM industry_price_daily").iloc[0]["n"]
    assert len(first) == 2
    assert len(second) == 2
    assert count == 2
    latest = store.query(
        "SELECT max(trade_date) AS d FROM industry_price_daily"
    ).iloc[0]["d"]
    assert pd.Timestamp(latest).date() == date(2026, 1, 6)
