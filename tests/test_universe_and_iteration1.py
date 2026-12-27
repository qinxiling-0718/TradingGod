"""Tests for Iteration 1: declarative asset-role universe, ETF dividend adj, PIT margin/ETF APIs, 31 SW L1 sectors."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from tg.api.market import (
    get_equity_bars_adjusted,
    get_etf_bars,
    get_macro_rates,
    get_margin_daily,
)
from tg.ingest.sources.akshare_source import (
    SW_L1_SECTOR_CODES,
    SW_L1_SECTOR_MAP,
    compute_etf_adj_factor,
    normalize_etf_bars,
    normalize_macro_rates,
    normalize_margin_sse,
    normalize_sina_equity_bars,
)
from tg.kernel.asof import AsOf, AsOfRequiredError
from tg.kernel.universe import UniverseConfig, load_universe


def test_default_universe_yaml_integrity():
    cfg = load_universe()
    assert len(cfg.etfs) >= 8
    assert len(cfg.stocks) >= 30
    # Constitutional invariant: offensive A-share buckets must have 0.0 cap in defense regime
    assert cfg.bucket_cap("a_offense_etf", "defense") == 0.0
    assert cfg.bucket_cap("tech_offense", "defense") == 0.0
    assert cfg.bucket_cap("a_core_etf", "defense") == 0.0
    # Specific user-verified core tickers present
    codes = set(cfg.all_codes())
    for expected in (
        "588000.SH",
        "159915.SZ",
        "510300.SH",
        "510880.SH",
        "518880.SH",
        "513100.SH",
        "513180.SH",
        "513050.SH",
        "601899.SH",
        "601919.SH",
        "600036.SH",
        "688820.SH",
        "001270.SZ",
    ):
        assert expected in codes, f"missing expected ticker {expected}"


def test_universe_rejects_undeclared_bucket():
    with pytest.raises(ValueError, match="undeclared bucket"):
        UniverseConfig.model_validate(
            {
                "bucket_caps": {
                    "safe": {"ignition": 0.5, "normal": 0.5, "crowded": 0.5, "defense": 0.5}
                },
                "etfs": [
                    {
                        "ts_code": "518880.SH",
                        "name": "黄金ETF",
                        "bucket": "missing_bucket",
                        "role": "safe_gold",
                    }
                ],
                "stocks": [],
            }
        )


def test_sw_l1_has_exact_31_industries():
    assert len(SW_L1_SECTOR_MAP) == 31
    assert len(set(SW_L1_SECTOR_CODES)) == 31
    for key in ("sw_bank", "sw_coal", "sw_utilities", "sw_food_beverage", "sw_electronics"):
        assert key in SW_L1_SECTOR_CODES


def test_etf_adj_factor_eliminates_ex_dividend_drop():
    # Simulate 510880 paying a ~5% cash dividend on day 2: raw NAV drops 5%, total-return growth is 0%
    nav = pd.DataFrame(
        [
            {"净值日期": "2025-01-20", "单位净值": 3.00, "日增长率": 0.00},
            {"净值日期": "2025-01-21", "单位净值": 2.85, "日增长率": 0.00},
            {"净值日期": "2025-01-22", "单位净值": 2.8785, "日增长率": 1.00},
        ]
    )
    factors = compute_etf_adj_factor(nav)
    assert factors.iloc[0]["adj_factor"] == pytest.approx(1.0)
    assert factors.iloc[1]["adj_factor"] == pytest.approx(3.00 / 2.85, rel=1e-4)
    # Normal day stays piecewise constant
    assert factors.iloc[2]["adj_factor"] == pytest.approx(factors.iloc[1]["adj_factor"], rel=1e-6)

    sina = pd.DataFrame(
        [
            {"date": "2025-01-20", "open": 3.00, "high": 3.01, "low": 2.99, "close": 3.00, "volume": 1000},
            {"date": "2025-01-21", "open": 2.85, "high": 2.86, "low": 2.84, "close": 2.85, "volume": 1200},
            {"date": "2025-01-22", "open": 2.86, "high": 2.89, "low": 2.85, "close": 2.8785, "volume": 1100},
        ]
    )
    bars = normalize_etf_bars(sina, nav, "510880.SH", "红利ETF", "test-run")
    assert bars["quality_flag"].unique().tolist() == ["ok"]
    # Adjusted close has ZERO artificial ex-dividend drop on 2025-01-21
    assert bars.iloc[1]["adj_close"] == pytest.approx(bars.iloc[0]["adj_close"], rel=1e-4)
    assert bars.iloc[2]["adj_close"] == pytest.approx(bars.iloc[1]["adj_close"] * 1.01, rel=1e-4)


def test_etf_fallback_marks_partial_when_nav_missing():
    sina = pd.DataFrame(
        [{"date": "2025-01-20", "open": 1.0, "high": 1.1, "low": 0.9, "close": 1.05, "volume": 500}]
    )
    bars = normalize_etf_bars(sina, None, "588000.SH", "科创50ETF", "test-run")
    assert bars.iloc[0]["quality_flag"] == "partial"
    assert bars.iloc[0]["adj_factor"] == 1.0
    assert bars.iloc[0]["adj_close"] == 1.05


def test_margin_daily_enforces_next_morning_pit(store):
    raw = pd.DataFrame(
        [
            {
                "信用交易日期": "20261224",
                "融资余额": 9.5e11,
                "融资买入额": 5.0e10,
                "融券余量金额": 1.0e10,
                "融券卖出量": 1.0e7,
                "融资融券余额": 9.6e11,
            }
        ]
    )
    norm = normalize_margin_sse(raw, "test-margin")
    store.upsert_df("margin_daily", norm)

    # Not visible on trade_date itself (published next morning 08:30!)
    same_day = get_margin_daily(AsOf(date(2026, 12, 24)), store)
    assert same_day.empty

    # Visible next morning (2026-12-25)
    next_day = get_margin_daily(AsOf(date(2026, 12, 25)), store)
    assert len(next_day) == 1
    assert next_day.iloc[0]["margin_balance"] == pytest.approx(9.5e11)

    with pytest.raises(AsOfRequiredError):
        get_margin_daily(None, store)


def test_etf_and_adjusted_equity_and_macro_rates_pit(store):
    sina_eq = pd.DataFrame(
        [
            {"date": "2026-12-24", "open": 10.0, "high": 10.5, "low": 9.8, "close": 10.0, "volume": 1e6, "amount": 1e7},
            {"date": "2026-12-25", "open": 10.0, "high": 11.0, "low": 10.0, "close": 10.5, "volume": 1e6, "amount": 1.05e7},
        ]
    )
    eq_bars = normalize_sina_equity_bars(sina_eq, "600036.SH", "test-eq")
    store.upsert_df("equity_bar", eq_bars)
    store.upsert_df(
        "adj_factor",
        pd.DataFrame(
            [
                {
                    "ts_code": "600036.SH",
                    "trade_date": date(2026, 12, 24),
                    "adj_factor": 2.0,
                    "event_time": date(2026, 12, 24),
                    "knowledge_time": pd.Timestamp("2026-12-24 15:00:00"),
                    "source": "test",
                    "quality_flag": "ok",
                    "ingest_run_id": "t",
                    "schema_version": 1,
                }
            ]
        ),
    )

    adj_24 = get_equity_bars_adjusted(AsOf(date(2026, 12, 24)), store, ts_codes=["600036.SH"])
    assert len(adj_24) == 1
    assert adj_24.iloc[0]["adj_close"] == pytest.approx(20.0)

    adj_25 = get_equity_bars_adjusted(AsOf(date(2026, 12, 25)), store, ts_codes=["600036.SH"])
    assert len(adj_25) == 2
    # Forward-filled adj_factor applies cleanly to day 2
    assert adj_25.iloc[1]["adj_close"] == pytest.approx(21.0)

    rates = normalize_macro_rates(
        pd.DataFrame(
            [
                {
                    "日期": "2026-12-25",
                    "中国国债收益率2年": 1.35,
                    "中国国债收益率5年": 1.55,
                    "中国国债收益率10年": 1.75,
                    "中国国债收益率30年": 2.05,
                    "中国国债收益率10年-2年": 0.40,
                    "美国国债收益率10年": 4.20,
                }
            ]
        ),
        "test-rates",
    )
    store.upsert_df("macro_rate_daily", rates)
    assert get_macro_rates(AsOf(date(2026, 12, 24)), store).empty
    got_rates = get_macro_rates(AsOf(date(2026, 12, 25)), store)
    assert len(got_rates) == 1
    assert got_rates.iloc[0]["cn_10y"] == pytest.approx(1.75)

    etf_bars = normalize_etf_bars(
        pd.DataFrame(
            [{"date": "2026-12-25", "open": 3.4, "high": 3.5, "low": 3.3, "close": 3.47, "volume": 1e7}]
        ),
        None,
        "510880.SH",
        "红利ETF",
        "test-etf",
    )
    store.upsert_df("etf_bar", etf_bars)
    assert get_etf_bars(AsOf(date(2026, 12, 24)), store).empty
    assert len(get_etf_bars(AsOf(date(2026, 12, 25)), store)) == 1


def test_reusable_reports_and_macro_infra():
    from tg.ingest.macro import MACRO_INDICATORS, fetch_macro_indicator
    from tg.ingest.reports import bare_symbol, normalize_research_reports

    assert bare_symbol("601899.SH") == "601899"
    assert bare_symbol("sh600036") == "600036"

    raw = pd.DataFrame(
        [
            {
                "日期": "2026-12-20",
                "东财评级": "买入",
                "机构": "中信证券",
                "报告名称": "紫金矿业：铜金量价齐升",
                "行业": "有色金属",
                "报告PDF链接": "https://example.com/1.pdf",
            },
            {
                "日期": "2026-12-18",
                "东财评级": "增持",
                "机构": "中金公司",
                "报告名称": "产能爬坡点评",
                "行业": "有色金属",
                "报告PDF链接": "https://example.com/2.pdf",
            },
        ]
    )
    filtered = normalize_research_reports(raw, keyword="铜金", limit=5)
    assert len(filtered) == 1
    assert filtered.iloc[0]["institution"] == "中信证券"

    assert "money_supply_m2" in MACRO_INDICATORS
    assert "social_financing" in MACRO_INDICATORS
    with pytest.raises(ValueError, match="Unknown macro indicator"):
        fetch_macro_indicator("nonexistent_indicator")
