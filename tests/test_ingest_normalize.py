"""Normalization tests for live source adapters (no network)."""

from __future__ import annotations

from datetime import date

import pandas as pd

from tg.ingest.sources.akshare_source import (
    normalize_adj_factor,
    normalize_dividends,
    normalize_income,
)
from tg.ingest.sources.tushare_source import normalize_daily


def test_tushare_daily_units_and_dates():
    raw = pd.DataFrame(
        [
            {
                "ts_code": "002463.SZ",
                "trade_date": "20261209",
                "open": 10.0,
                "high": 11.0,
                "low": 9.5,
                "close": 10.5,
                "pre_close": 10.0,
                "vol": 100.0,
                "amount": 1000.0,
            }
        ]
    )
    out = normalize_daily(raw, "test")
    assert out.iloc[0]["trade_date"] == date(2026, 12, 9)
    assert out.iloc[0]["volume"] == 10000.0  # 手 -> shares
    assert out.iloc[0]["amount"] == 1_000_000.0  # 千元 -> CNY
    assert out.iloc[0]["quality_flag"] == "ok"


def test_sina_income_uses_update_date_for_pit():
    raw = pd.DataFrame(
        [
            {
                "报告日": "20241231",
                "公告日期": "20260325",  # vendor field is unreliable
                "更新日期": "2025-03-25T20:37:11",
                "类型": "合并期末",
                "营业总收入": 100.0,
                "归属于母公司所有者的净利润": 10.0,
                "基本每股收益": 1.0,
            }
        ]
    )
    out = normalize_income(raw, "002463.SZ", "test")
    assert out.iloc[0]["report_period"] == date(2024, 12, 31)
    assert out.iloc[0]["ann_date"] == date(2025, 3, 26)
    assert str(out.iloc[0]["knowledge_time"]).startswith("2025-03-26 18:00")
    assert out.iloc[0]["quality_flag"] == "ok"


def test_adj_factor_and_dividend_normalization():
    factors = normalize_adj_factor(
        pd.DataFrame([{"date": "2026-05-08", "hfq_factor": "3.2583"}]),
        "002463.SZ",
        "test",
    )
    assert factors.iloc[0]["adj_factor"] == 3.2583
    assert factors.iloc[0]["trade_date"] == date(2026, 5, 8)

    dividends = normalize_dividends(
        pd.DataFrame(
            [
                {
                    "实施方案公告日期": date(2024, 4, 1),
                    "送股比例": 1.0,
                    "转增比例": 1.0,
                    "派息比例": 2.0,
                    "股权登记日": date(2024, 4, 10),
                    "除权日": date(2024, 4, 11),
                }
            ]
        ),
        "002463.SZ",
        "test",
    )
    assert set(dividends["action_type"]) == {"cash_dividend", "stock_split"}
    cash = dividends[dividends["action_type"] == "cash_dividend"].iloc[0]
    split = dividends[dividends["action_type"] == "stock_split"].iloc[0]
    assert cash["cash_div"] == 0.2  # 2元/10股
    assert split["split_ratio"] == 0.2  # (1送+1转)/10
    assert cash["ex_date"] == date(2024, 4, 11)
