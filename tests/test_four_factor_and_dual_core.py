"""Unit tests for Constitution v2.0: PIT market valuation, 4-Factor Big-Cycle Dashboard, and Dual-Core Base."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from tg.api.market import get_market_valuation
from tg.ingest.sources.akshare_source import normalize_market_valuation
from tg.kernel.asof import AsOf, AsOfRequiredError
from tg.kernel.regime import (
    DUAL_CORE_A_ETFS,
    DUAL_CORE_GLOBAL_ETFS,
    compute_four_factor_frame,
)
from tg.kernel.strategies.dual_core import DualCoreParams, generate_dual_core_signals
from tg.kernel.universe import load_universe


def test_market_valuation_daily_pit(store):
    alla = pd.DataFrame(
        [
            {"date": "2026-12-24", "averagePETTM": 22.0, "middlePETTM": 31.5, "middlePELYR": 32.0},
            {"date": "2026-12-25", "averagePETTM": 21.8, "middlePETTM": 31.3, "middlePELYR": 31.8},
        ]
    )
    hs300 = pd.DataFrame(
        [{"日期": "2026-12-25", "滚动市盈率": 12.6, "静态市盈率": 12.9, "静态市盈率中位数": 18.0}]
    )
    cyb = pd.DataFrame([{"日期": "2026-12-25", "平均市盈率": 32.4}])
    norm = normalize_market_valuation(alla, hs300, cyb, "test-mv")
    store.upsert_df("market_valuation_daily", norm)

    day24 = get_market_valuation(AsOf(date(2026, 12, 24)), store)
    assert len(day24) == 1
    assert day24.iloc[0]["index_code"] == "ALL_A"
    assert day24.iloc[0]["pe_median"] == pytest.approx(31.5)

    day25 = get_market_valuation(AsOf(date(2026, 12, 25)), store)
    assert set(day25["index_code"]) == {"ALL_A", "000300.SH", "399006.SZ"}

    with pytest.raises(AsOfRequiredError):
        get_market_valuation(None, store)


def test_universe_v2_policy_and_hk_non_independent():
    u = load_universe()
    assert u.dual_core_policy.a_share_principal_cap == pytest.approx(0.70)
    assert u.dual_core_policy.allow_broad_etf_margin is False
    assert u.dual_core_policy.allow_stock_alpha_margin is True
    tradable_etfs = set(u.etf_codes(tradable_only=True))
    # HK Tech & KWEB excluded from independent tradable base
    assert "513180.SH" not in tradable_etfs
    assert "513050.SH" not in tradable_etfs
    for core_etf in (*DUAL_CORE_A_ETFS, *DUAL_CORE_GLOBAL_ETFS):
        assert core_etf in tradable_etfs


def test_four_factor_no_lookahead_and_dual_core_constitutional_caps():
    dates = pd.bdate_range("2023-01-03", periods=400)
    t = np.arange(len(dates), dtype=float)
    # Build rally -> climax top -> deep crash -> bottom
    wave = np.concatenate(
        [
            np.linspace(100.0, 170.0, 220),
            np.linspace(170.0, 105.0, 180),
        ]
    )
    idx_close = pd.DataFrame(
        {"000300.SH": wave, "399006.SZ": wave * 1.05, "000015.SH": 100.0 + 0.05 * t},
        index=dates,
    )
    ind_close = pd.DataFrame(
        {f"sw_s{i}": wave * (1.0 + 0.002 * i) for i in range(8)}, index=dates
    )
    ind_close["sw_electronics"] = wave * 1.1
    ind_close["sw_telecom_l1"] = wave * 1.08
    ind_close["sw_computer_l1"] = wave * 1.04
    ind_close["sw_media"] = wave * 0.98

    amt_base = np.concatenate([np.linspace(50.0, 140.0, 220), np.linspace(140.0, 45.0, 180)])
    ind_amt = pd.DataFrame({c: amt_base for c in ind_close.columns}, index=dates)

    etf_close = pd.DataFrame(
        {
            "510300.SH": wave / 100.0,
            "159915.SZ": wave / 80.0,
            "588000.SH": wave / 90.0,
            "510880.SH": 1.0 + 0.0005 * t,
            "518880.SH": 4.0 + 0.004 * t,
            "513100.SH": 1.0 + 0.002 * t,
        },
        index=dates,
    )
    alla_pe = pd.Series(wave * 0.35, index=dates)
    cyb_pe = pd.Series(wave * 0.40, index=dates)
    hs_pe = pd.Series(wave * 0.12, index=dates)
    cn10y = pd.Series(2.0, index=dates)

    ff1 = compute_four_factor_frame(
        idx_close,
        ind_close,
        ind_amt,
        etf_adj_close=etf_close,
        alla_pe_median=alla_pe,
        cyb_pe=cyb_pe,
        hs300_pe=hs_pe,
        cn10y=cn10y,
    )
    # 1. Strict PIT no-lookahead check: mutate future after day 260 -> <= 260 bit-identical
    cut = dates[260]
    idx_mut = idx_close.copy()
    idx_mut.loc[idx_mut.index > cut] *= 3.0
    ind_mut = ind_close.copy()
    ind_mut.loc[ind_mut.index > cut] *= 2.5
    amt_mut = ind_amt.copy()
    amt_mut.loc[amt_mut.index > cut] *= 5.0
    etf_mut = etf_close.copy()
    etf_mut.loc[etf_mut.index > cut] *= 2.0
    alla_mut = alla_pe.copy()
    alla_mut.loc[alla_mut.index > cut] *= 3.0

    ff2 = compute_four_factor_frame(
        idx_mut,
        ind_mut,
        amt_mut,
        etf_adj_close=etf_mut,
        alla_pe_median=alla_mut,
        cyb_pe=cyb_pe,
        hs300_pe=hs_pe,
        cn10y=cn10y,
    )
    pd.testing.assert_frame_equal(ff1.loc[:cut], ff2.loc[:cut])

    # 2. All scores bounded in [0, 1]
    for col in ("S_trend", "S_odds", "S_brake", "S_style", "S_gold", "S_ndx", "a_share_exposure"):
        assert ff1[col].min() >= -1e-9
        assert ff1[col].max() <= 1.0 + 1e-9

    # 3. Dual-Core strategy enforces A-share principal cap <= 0.70, gross <= 1.0, and zero HK slots
    dc_params = DualCoreParams(a_share_principal_cap=0.70, global_anchor_cap=0.75, rebalance_deadband=0.06)
    sig = generate_dual_core_signals(etf_close, ff1, dc_params)
    w = sig.target_weights
    assert list(w.columns) == list(DUAL_CORE_A_ETFS + DUAL_CORE_GLOBAL_ETFS)
    assert w[list(DUAL_CORE_A_ETFS)].sum(axis=1).max() <= 0.70 + 1e-9
    assert w[list(DUAL_CORE_GLOBAL_ETFS)].sum(axis=1).max() <= 0.75 + 1e-9
    assert w.sum(axis=1).max() <= 1.0 + 1e-9
    # When A-share crashes late, uptrending Gold + Nasdaq must absorb idle cash (> 30%)
    assert w[list(DUAL_CORE_GLOBAL_ETFS)].iloc[-1].sum() > 0.30
