"""Tests for etf_share_daily PIT ingestion, split neutralization, and 5th-dimension National Team panel."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from tg.api.market import get_etf_share_daily
from tg.ingest.sources.akshare_source import normalize_etf_share_daily
from tg.kernel.asof import AsOf
from tg.kernel.contracts import DATASETS
from tg.kernel.regime import (
    compute_national_team_frame,
    latest_four_factor_dashboard,
    load_national_team_snapshot,
)
from tg.kernel.store import DuckDBStore


def test_etf_share_daily_split_neutralization_and_pit(tmp_path):
    """T+1 reverse-split consolidation (like 510310 2024-09-20) must NOT create a fake outflow."""
    raw = pd.DataFrame(
        {
            "trade_date": [
                date(2024, 9, 18),
                date(2024, 9, 19),
                date(2024, 9, 20),
                date(2024, 9, 23),
            ],
            "code": ["510310"] * 4,
            "name": ["HS300ETF"] * 4,
            "shares": [1.20e11, 1.22e11, 0.61e11, 0.63e11],
        }
    )
    px = pd.DataFrame(
        {
            "trade_date": [
                date(2024, 9, 18),
                date(2024, 9, 19),
                date(2024, 9, 20),
                date(2024, 9, 23),
            ],
            "code": ["510310"] * 4,
            "close": [1.58, 1.59, 1.60, 3.21],
            "volume": [1e9, 1e9, 1e9, 5e8],
        }
    )
    norm = normalize_etf_share_daily(raw, px, run_id="test-split")
    assert len(norm) == 4
    assert norm["ts_code"].iloc[0] == "510310.SH"
    assert norm["etf_group"].iloc[0] == "HS300"
    # 2024-09-19 genuine +2B shares * 1.59 = +31.8亿
    row19 = norm[norm["trade_date"] == date(2024, 9, 19)].iloc[0]
    assert abs(row19["net_flow_cny"] / 1e8 - 31.8) < 0.1
    # 2024-09-20 2:1 reverse split must be neutralized to 0.0
    row20 = norm[norm["trade_date"] == date(2024, 9, 20)].iloc[0]
    assert row20["net_flow_cny"] == 0.0
    # 2024-09-23 genuine +2B shares * 3.21 = +64.2亿
    row23 = norm[norm["trade_date"] == date(2024, 9, 23)].iloc[0]
    assert abs(row23["net_flow_cny"] / 1e8 - 64.2) < 0.1

    # Verify PIT T+1 08:30 visibility in DuckDB
    store = DuckDBStore(tmp_path / "pit_etf.duckdb")
    try:
        store.ensure_table(DATASETS["etf_share_daily"])
        store.upsert_df("etf_share_daily", norm)
        # On 2024-09-20 EOD (as_of=2024-09-20), 2024-09-20 shares (knowledge_time=09-21 08:30) must NOT leak!
        df_20 = get_etf_share_daily(AsOf.parse("2024-09-20"), store)
        dates_20 = {pd.Timestamp(d).date() for d in df_20["trade_date"]}
        assert dates_20 == {date(2024, 9, 18), date(2024, 9, 19)}
        df_21 = get_etf_share_daily(AsOf.parse("2024-09-21"), store)
        dates_21 = {pd.Timestamp(d).date() for d in df_21["trade_date"]}
        assert date(2024, 9, 20) in dates_21
    finally:
        store.close()


def test_national_team_cooling_alert_and_volume_fallback():
    """Verify both cooling-exit detection (<=-800亿) and volume-only fallback mode."""
    dates = pd.bdate_range("2025-10-01", periods=80)
    hs300 = pd.Series(np.linspace(4000.0, 4200.0, len(dates)), index=dates)
    # Construct massive 20-day redemption (-60亿/day * 20 = -1200亿)
    rows = []
    for i, dt in enumerate(dates):
        flow = -60e8 if i >= 60 else 10e8
        rows.append(
            {
                "ts_code": "510300.SH",
                "etf_group": "HS300",
                "trade_date": dt.date(),
                "net_flow_cny": flow,
                "aum_cny": max(1000e8, 4000e8 + i * flow * 0.1),
                "amount": 120e8 if i >= 60 else 50e8,
            }
        )
    frame = compute_national_team_frame(
        pd.DataFrame(rows),
        hs300,
        mkt_amount_yi=pd.Series(20000.0, index=dates),
        sse_margin_yi=pd.Series(np.linspace(10000.0, 10500.0, len(dates)), index=dates),
    )
    assert frame["broad_20d_yi"].iloc[-1] <= -800.0
    assert frame["vol_pulse_5d"].iloc[-1] > 2.0

    # Volume-only fallback (no share data) still computes down-day volume pulse cleanly
    hs_down = hs300.copy()
    hs_down.iloc[-5:] = hs_down.iloc[-6] * np.array([0.99, 0.98, 0.97, 0.96, 0.95])
    fb_amt = pd.Series(40.0, index=dates)
    fb_amt.iloc[-5:] = 100.0
    fb_frame = compute_national_team_frame(
        pd.DataFrame(),
        hs_down,
        mkt_amount_yi=pd.Series(18000.0, index=dates),
        fallback_etf_amt_yi=fb_amt,
    )
    assert fb_frame["share_source"].iloc[-1] == "volume_proxy_fallback"
    assert pd.isna(fb_frame["broad_20d_yi"].iloc[-1])
    assert fb_frame["down_day_vol_pulse_20d"].iloc[-1] >= 2.0


def test_live_db_national_team_2026_jan_cooling_and_dec_floor():
    """Smoke-test real DuckDB PIT snapshots: 2026-01-31 must fire NT_COOLING_EXIT; 2026-12-27 must show NT_SOLO_FLOOR."""
    store = DuckDBStore()
    try:
        if not store.table_exists("etf_share_daily"):
            return
        # Historical PIT replay on 2026-01-31 (right after the -1.0万亿 Jan 2026 cooling exit!)
        jan_dash = latest_four_factor_dashboard(store, AsOf.parse("2026-01-31"))
        assert jan_dash["status"] == "ok"
        assert jan_dash["regime_cn"] == "右侧主升进攻期"
        assert jan_dash["margin_gate"] == "FORBIDDEN_NT_COOLING"
        assert "国家队强降温" in jan_dash["margin_gate_cn"]
        assert jan_dash["national_team"]["nt_phase"] == "NT_COOLING_EXIT"
        assert jan_dash["national_team"]["nt_phase_cn"] == "平准基金强降温大撤退"
        assert jan_dash["national_team"]["nt_cooling_alert"] is True

        # Current live snapshot on 2026-12-27 (National Team buying floor while margin still falling!)
        dec_snap = load_national_team_snapshot(store, AsOf.parse("2026-12-27"))
        assert dec_snap["status"] == "ok"
        assert dec_snap["nt_phase"] == "NT_SOLO_FLOOR"
        assert dec_snap["nt_phase_cn"] == "平准基金孤军焊地板"
        assert dec_snap["flows_yi"]["broad_60d"] > 5000.0
    finally:
        store.close()
