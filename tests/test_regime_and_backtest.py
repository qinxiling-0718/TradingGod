"""Unit tests for Iteration 2: 4-pillar regime engine, T+1 A-share backtester, and role-bucket strategy."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from tg.kernel.backtest import BacktestCosts, price_limit_pct, run_daily_backtest
from tg.kernel.regime import RegimeParams, compute_regime_frame
from tg.kernel.strategies.role_rotation import (
    RoleRotationParams,
    generate_role_rotation_signals,
)
from tg.kernel.universe import UniverseConfig


def _synthetic_universe() -> UniverseConfig:
    return UniverseConfig.model_validate(
        {
            "bucket_caps": {
                "a_offense_etf": {"ignition": 0.70, "normal": 0.50, "crowded": 0.35, "defense": 0.00},
                "tech_offense": {"ignition": 0.55, "normal": 0.40, "crowded": 0.25, "defense": 0.00},
                "safe_gold_etf": {"ignition": 0.30, "normal": 0.40, "crowded": 0.45, "defense": 0.50},
            },
            "single_asset_caps": {"etf": 0.45, "etf_ignition": 0.50, "stock": 0.15, "stock_defensive": 0.20},
            "etfs": [
                {"ts_code": "159915.SZ", "name": "创业板ETF", "bucket": "a_offense_etf", "role": "a_offense"},
                {"ts_code": "518880.SH", "name": "黄金ETF", "bucket": "safe_gold_etf", "role": "safe_gold"},
            ],
            "stocks": [
                {"ts_code": "300308.SZ", "name": "中际旭创", "bucket": "tech_offense", "role": "optical"},
                {"ts_code": "002463.SZ", "name": "沪电股份", "bucket": "tech_offense", "role": "pcb"},
                {"ts_code": "688256.SH", "name": "寒武纪", "bucket": "tech_offense", "role": "compute"},
                {"ts_code": "688120.SH", "name": "华海清科", "bucket": "tech_offense", "role": "semi_eq"},
            ],
        }
    )


def test_regime_engine_no_lookahead_and_states():
    dates = pd.bdate_range("2024-01-02", periods=220)
    # Build steady rise -> sharp crash -> sharp volume/breadth ignition
    base = np.concatenate(
        [
            np.linspace(100.0, 130.0, 100),  # uptrend
            np.linspace(130.0, 85.0, 60),    # defense bear
            np.linspace(85.0, 115.0, 60),    # rebound + ignition
        ]
    )
    idx_close = pd.DataFrame(
        {
            "000300.SH": base,
            "399006.SZ": base * 1.02,
            "000905.SH": base * 0.98,
            "000852.SH": base * 1.01,
        },
        index=dates,
    )
    vol = np.full(len(dates), 100.0)
    vol[160:175] = 220.0  # liquidity ignition thrust!
    idx_vol = pd.DataFrame({"000001.SH": vol, "399001.SZ": vol}, index=dates)
    ind_close = pd.DataFrame(
        {f"sw_{i}": base * (1.0 + 0.001 * i) for i in range(10)}, index=dates
    )

    first = compute_regime_frame(idx_close, idx_vol, ind_close)
    assert "defense" in set(first["state"].iloc[115:160])
    assert "ignition" in set(first["state"].iloc[160:190])

    # Mutate future after day 140 -> history <= day 140 must be bit-for-bit identical
    cut = dates[140]
    idx_mut = idx_close.copy()
    idx_mut.loc[idx_mut.index > cut] *= 4.0
    vol_mut = idx_vol.copy()
    vol_mut.loc[vol_mut.index > cut] *= 10.0
    ind_mut = ind_close.copy()
    ind_mut.loc[ind_mut.index > cut] *= 3.0

    second = compute_regime_frame(idx_mut, vol_mut, ind_mut)
    pd.testing.assert_frame_equal(first.loc[:cut], second.loc[:cut])


def test_backtest_limit_up_and_limit_down_and_suspension_guards():
    dates = pd.bdate_range("2025-01-02", periods=6)
    # Day 0: base=10; Day 1: opens at +10% limit up (11.0 -> BUY blocked!);
    # Day 2: normal open 10.5 (BUY fills!);
    # Day 3: opens at -10% limit down (9.45 -> SELL blocked!);
    # Day 4: suspended (volume=0 -> SELL still blocked!);
    # Day 5: normal open 10.0 (SELL fills!)
    close = pd.DataFrame({"600036.SH": [10.0, 11.0, 10.5, 9.45, 9.45, 10.0]}, index=dates)
    op = pd.DataFrame({"600036.SH": [10.0, 11.0, 10.5, 9.45, 9.45, 10.0]}, index=dates)
    vol = pd.DataFrame({"600036.SH": [1e6, 1e6, 1e6, 1e6, 0.0, 1e6]}, index=dates)
    tw = pd.DataFrame({"600036.SH": [1.0, 1.0, 0.0, 0.0, 0.0, 0.0]}, index=dates)

    res = run_daily_backtest(
        tw,
        op,
        close,
        vol,
        {"600036.SH": "stock"},
        start=dates[0].date(),
        end=dates[-1].date(),
        oos_start=dates[0].date(),
        execution="next_open",
        costs=BacktestCosts(cash_annual_rate=0.0),
    )
    # 3 blocked events: Day 1 limit-up BUY, Day 3 limit-down SELL, Day 4 suspended SELL
    assert res.blocked_trades == 3
    filled = res.trades[res.trades["status"] == "filled"]
    assert list(filled["side"]) == ["BUY", "SELL"]
    assert filled.iloc[0]["date"] == dates[2].date()
    assert filled.iloc[1]["date"] == dates[5].date()


def test_price_limit_pct_rules():
    assert price_limit_pct("600036.SH", pd.Timestamp("2025-01-01"), "stock") == 0.10
    assert price_limit_pct("688120.SH", pd.Timestamp("2025-01-01"), "stock") == 0.20
    assert price_limit_pct("300308.SZ", pd.Timestamp("2020-08-23"), "stock") == 0.10
    assert price_limit_pct("300308.SZ", pd.Timestamp("2020-08-24"), "stock") == 0.20
    assert price_limit_pct("159915.SZ", pd.Timestamp("2025-01-01"), "etf") == 0.20
    assert price_limit_pct("510300.SH", pd.Timestamp("2025-01-01"), "etf") == 0.10


def test_role_rotation_enforces_bucket_caps_and_defense_zero_and_no_lookahead():
    u = _synthetic_universe()
    dates = pd.bdate_range("2024-01-02", periods=180)
    # All 4 tech stocks + 159915 + 518880 rising steadily (within anti-chasing threshold)
    t = np.arange(len(dates), dtype=float)
    close = pd.DataFrame(
        {
            "159915.SZ": 100.0 * np.exp(0.0010 * t),
            "518880.SH": 100.0 * np.exp(0.0008 * t),
            "300308.SZ": 100.0 * np.exp(0.0014 * t),
            "002463.SZ": 100.0 * np.exp(0.0013 * t),
            "688256.SH": 100.0 * np.exp(0.0012 * t),
            "688120.SH": 100.0 * np.exp(0.0011 * t),
        },
        index=dates,
    )
    states = ["normal"] * 150 + ["defense"] * 30
    regime = pd.DataFrame(
        {"state": states, "trigger": ["normal"] * 150 + ["defense_trigger"] * 30},
        index=dates,
    )
    params = RoleRotationParams(
        ma_trend=30,
        mom_fast=10,
        mom_slow=30,
        mom_long=60,
        min_history_days=40,
        reb_days=10,
        top_k=6,
        max_stocks_held=4,
    )
    sig = generate_role_rotation_signals(close, regime, u, params)
    w = sig.target_weights

    # 1. tech_offense bucket cap <= 0.40 in normal state
    tech_cols = ["300308.SZ", "002463.SZ", "688256.SH", "688120.SH"]
    assert w.iloc[:150][tech_cols].sum(axis=1).max() <= 0.40 + 1e-9

    # 2. In defense state (days 150..179), ALL offensive buckets MUST be exact 0.0
    assert w.iloc[150:][tech_cols + ["159915.SZ"]].sum(axis=1).max() == 0.0
    # Safe gold ETF still allowed in defense (<= 0.50 cap)
    assert w.iloc[150:]["518880.SH"].max() <= 0.50 + 1e-9

    # 3. Strict no-lookahead check
    cut = dates[130]
    mut = close.copy()
    mut.loc[mut.index > cut, "300308.SZ"] *= 0.2
    sig2 = generate_role_rotation_signals(mut, regime, u, params)
    pd.testing.assert_frame_equal(w.loc[:cut], sig2.target_weights.loc[:cut])


def test_role_rotation_anti_chasing_and_ipo_warmup():
    u = _synthetic_universe()
    dates = pd.bdate_range("2024-01-02", periods=100)
    t = np.arange(len(dates), dtype=float)
    # 300308 stays flat at 100 through bar 90 (unheld on rebalance day 90), then
    # spikes vertically >35% above MA30 by rebalance day 95 -> anti-chasing must block new entry!
    # 688120 only has 20 bars (IPO warmup < 40 -> must stay 0!)
    spike = np.concatenate([np.full(91, 100.0), np.linspace(125.0, 165.0, 9)])
    ipo = np.concatenate([np.full(80, np.nan), np.linspace(50.0, 60.0, 20)])
    close = pd.DataFrame(
        {
            "159915.SZ": 100.0 * np.exp(0.001 * t),
            "518880.SH": 100.0 * np.exp(0.001 * t),
            "300308.SZ": spike,
            "688120.SH": ipo,
        },
        index=dates,
    )
    regime = pd.DataFrame(
        {"state": ["normal"] * len(dates), "trigger": ["normal"] * len(dates)},
        index=dates,
    )
    params = RoleRotationParams(
        ma_trend=30,
        mom_fast=10,
        mom_slow=30,
        mom_long=60,
        min_history_days=40,
        reb_days=5,
        top_k=4,
        stock_max_extension=0.25,
    )
    sig = generate_role_rotation_signals(close, regime, u, params)
    w = sig.target_weights
    assert w["688120.SH"].max() == 0.0
    assert w["300308.SZ"].max() == 0.0


def test_role_rotation_enforces_state_domestic_cap_in_defense():
    u = UniverseConfig.model_validate(
        {
            "state_domestic_caps": {"ignition": 1.0, "normal": 0.85, "crowded": 0.25, "defense": 0.20},
            "bucket_caps": {
                "a_dividend_etf": {"ignition": 0.30, "normal": 0.40, "crowded": 0.25, "defense": 0.20},
                "defensive_dividend": {"ignition": 0.30, "normal": 0.40, "crowded": 0.25, "defense": 0.20},
                "safe_gold_etf": {"ignition": 0.30, "normal": 0.40, "crowded": 0.45, "defense": 0.45},
            },
            "etfs": [
                {"ts_code": "510880.SH", "name": "红利ETF", "bucket": "a_dividend_etf", "role": "a_dividend"},
                {"ts_code": "518880.SH", "name": "黄金ETF", "bucket": "safe_gold_etf", "role": "safe_gold"},
            ],
            "stocks": [
                {"ts_code": "600036.SH", "name": "招商银行", "bucket": "defensive_dividend", "role": "defensive"},
                {"ts_code": "601919.SH", "name": "中远海控", "bucket": "defensive_dividend", "role": "defensive"},
            ],
        }
    )
    dates = pd.bdate_range("2024-01-02", periods=100)
    t = np.arange(len(dates), dtype=float)
    close = pd.DataFrame(
        {
            "510880.SH": 100.0 * np.exp(0.0012 * t),
            "518880.SH": 100.0 * np.exp(0.0005 * t),
            "600036.SH": 100.0 * np.exp(0.0011 * t),
            "601919.SH": 100.0 * np.exp(0.0010 * t),
        },
        index=dates,
    )
    regime = pd.DataFrame(
        {"state": ["defense"] * len(dates), "trigger": ["defense_hold"] * len(dates)},
        index=dates,
    )
    params = RoleRotationParams(
        ma_trend=20, mom_fast=10, mom_slow=20, mom_long=30, min_history_days=30, reb_days=10, top_k=4
    )
    sig = generate_role_rotation_signals(close, regime, u, params)
    w = sig.target_weights
    dom_sum = w[["510880.SH", "600036.SH", "601919.SH"]].sum(axis=1)
    assert dom_sum.max() <= 0.20 + 1e-9
    assert dom_sum.iloc[-1] > 0.15  # domestic defensive still participates up to 20%
    assert w["518880.SH"].iloc[-1] <= 0.45 + 1e-9  # non-domestic gold NOT squeezed by domestic cap
    assert w["518880.SH"].iloc[-1] > 0.20
