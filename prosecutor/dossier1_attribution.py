"""Dossier 1 (Priority #2): Dual-Core Attribution Stripping & Free-Rider Lie Detector.

Answers the capital user's #1 macro question:
  "TradingGod claims +12.0% annualized return (+14.1% in 2022-2026 OOS) with Excess Sharpe
   +0.79 to +0.94 on the zero-bias Dual-Core ETF base. How much of that came from genuine
   A-share 4-Factor timing skill, and how much was simply free-riding Nasdaq (`513100.SH`,
   up 5.1x) + Gold (`518880.SH`) bull markets that ANY static dumb portfolio would capture?"
"""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from prosecutor.loader import MacroMarketBundle
from tg.kernel.backtest import BacktestCosts, run_daily_backtest, summarize_daily_returns
from tg.kernel.regime import (
    DUAL_CORE_A_ETFS,
    DUAL_CORE_GLOBAL_ETFS,
    compute_four_factor_frame,
)
from tg.kernel.strategies.dual_core import (
    DUAL_CORE_COLS,
    DualCoreParams,
    generate_dual_core_signals,
)
from tg.kernel.universe import load_universe


def _build_static_weights(
    cal: pd.DatetimeIndex,
    weight_map: dict[str, float],
    cols: list[str],
) -> pd.DataFrame:
    w = pd.DataFrame(0.0, index=cal, columns=cols)
    for code, val in weight_map.items():
        if code in w.columns:
            w[code] = float(val)
    return w


def _build_simple_ma200_weights(
    etf_adj_close: pd.DataFrame,
    cols: list[str],
    deadband: float = 0.06,
) -> pd.DataFrame:
    """Zero-magic 1-line rule: hold equal cap-respecting slots whenever Close > MA200, else Cash."""
    cal = etf_adj_close.index
    ec = etf_adj_close.reindex(cal)[cols]
    ma200 = ec.rolling(200, min_periods=120).mean()
    above = (ec > ma200) & ec.notna()

    # Ex-ante simple slot weights: 4 A-share ETFs max 15% each (60% total), Gold 20%, Nasdaq 20%
    slot_w = {
        "510300.SH": 0.15,
        "159915.SZ": 0.15,
        "588000.SH": 0.15,
        "510880.SH": 0.15,
        "518880.SH": 0.20,
        "513100.SH": 0.20,
    }
    raw = pd.DataFrame(0.0, index=cal, columns=cols)
    for c in cols:
        raw[c] = np.where(above[c], slot_w.get(c, 0.15), 0.0)

    arr = raw.to_numpy(dtype=float)
    out = np.zeros_like(arr)
    cur = arr[0].copy()
    for i in range(len(cal)):
        if i == 0 or (np.abs(arr[i] - cur).sum() / 2.0) >= deadband:
            cur = arr[i].copy()
        out[i] = cur
    return pd.DataFrame(out, index=cal, columns=cols)


def run_attribution_and_lie_detector(
    bundle: MacroMarketBundle,
    *,
    start: date = date(2016, 1, 1),
    end: date = date(2026, 12, 30),
    oos_start: date = date(2022, 1, 1),
    n_placebo_trials: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Execute full sleeve PnL decomposition, stripped A-share test, naive baseline duel & placebo test."""
    uni = load_universe()
    cols = list(DUAL_CORE_COLS)
    a_cols = list(DUAL_CORE_A_ETFS)
    g_cols = list(DUAL_CORE_GLOBAL_ETFS)
    kinds = {c: "etf" for c in cols}
    costs = BacktestCosts(min_trade_weight=0.02, cash_annual_rate=0.018)
    hs300_bm = bundle.index_close["000300.SH"]

    ff = compute_four_factor_frame(
        bundle.index_close,
        bundle.industry_close,
        bundle.industry_amount,
        etf_adj_close=bundle.etf_adj_close,
        alla_pe_median=bundle.alla_pe,
        cyb_pe=bundle.cyb_pe,
        hs300_pe=bundle.hs300_pe,
        cn10y=bundle.cn10y,
    )
    dc_params = DualCoreParams(
        a_share_principal_cap=uni.dual_core_policy.a_share_principal_cap,
        global_anchor_cap=uni.dual_core_policy.global_anchor_cap,
        rebalance_deadband=uni.dual_core_policy.rebalance_deadband,
    )
    sig = generate_dual_core_signals(bundle.etf_adj_close, ff, dc_params)
    w_dual = sig.target_weights[cols].copy()

    def _run_bt(w: pd.DataFrame):
        return run_daily_backtest(
            w[cols],
            bundle.etf_adj_open[cols],
            bundle.etf_adj_close[cols],
            bundle.etf_volume[cols].fillna(0.0),
            kinds,
            start=start,
            end=end,
            oos_start=oos_start,
            benchmark_close=hs300_bm,
            execution="next_open",
            costs=costs,
        )

    bt_dual = _run_bt(w_dual)

    # ── 1. Exact Sleeve Return Attribution Decomposition ──
    # Decompose held weights * daily asset close-to-close return (approximate additive sleeve attribution)
    sim_dates = bt_dual.nav.index
    etf_rets = bundle.etf_adj_close[cols].reindex(sim_dates).pct_change().fillna(0.0)
    held_w = bt_dual.weights_held[cols].shift(1).reindex(sim_dates).fillna(0.0)
    cash_w = (1.0 - held_w.sum(axis=1)).clip(lower=0.0)

    contrib_by_asset = held_w * etf_rets
    cash_daily_contrib = cash_w * (costs.cash_annual_rate / 252.0)

    n_years = len(sim_dates) / 252.0
    total_arith_pts = float(contrib_by_asset.sum().sum() + cash_daily_contrib.sum())
    asset_breakdown: dict[str, dict[str, float]] = {}
    for c in cols:
        pts = float(contrib_by_asset[c].sum())
        asset_breakdown[c] = {
            "avg_weight_pct": round(float(bt_dual.weights_held[c].mean() * 100.0), 1),
            "annual_arith_contrib_pct": round((pts / n_years) * 100.0, 2),
            "share_of_gross_return_pct": round((pts / max(total_arith_pts, 1e-9)) * 100.0, 1),
        }

    a_pts = float(contrib_by_asset[a_cols].sum().sum())
    gold_pts = float(contrib_by_asset["518880.SH"].sum())
    ndx_pts = float(contrib_by_asset["513100.SH"].sum())
    cash_pts = float(cash_daily_contrib.sum())

    # Also compute OOS (2022-2026) sleeve contribution shares!
    oos_mask = sim_dates >= pd.Timestamp(oos_start)
    oos_years = max(int(oos_mask.sum()) / 252.0, 1e-6)
    oos_tot_pts = float(
        contrib_by_asset.loc[oos_mask].sum().sum() + cash_daily_contrib.loc[oos_mask].sum()
    )
    oos_a_pts = float(contrib_by_asset.loc[oos_mask, a_cols].sum().sum())
    oos_g_pts = float(contrib_by_asset.loc[oos_mask, g_cols].sum().sum())

    sleeve_attribution = {
        "full_2016_2026": {
            "a_share_sleeve_ann_contrib_pct": round((a_pts / n_years) * 100.0, 2),
            "gold_etf_ann_contrib_pct": round((gold_pts / n_years) * 100.0, 2),
            "nasdaq_etf_ann_contrib_pct": round((ndx_pts / n_years) * 100.0, 2),
            "cash_yield_ann_contrib_pct": round((cash_pts / n_years) * 100.0, 2),
            "a_share_share_of_return_pct": round(a_pts / max(total_arith_pts, 1e-9) * 100.0, 1),
            "global_gold_ndx_share_of_return_pct": round(
                (gold_pts + ndx_pts) / max(total_arith_pts, 1e-9) * 100.0, 1
            ),
        },
        "oos_2022_2026": {
            "a_share_sleeve_ann_contrib_pct": round((oos_a_pts / oos_years) * 100.0, 2),
            "global_gold_ndx_ann_contrib_pct": round((oos_g_pts / oos_years) * 100.0, 2),
            "a_share_share_of_return_pct": round(oos_a_pts / max(oos_tot_pts, 1e-9) * 100.0, 1),
            "global_gold_ndx_share_of_return_pct": round(oos_g_pts / max(oos_tot_pts, 1e-9) * 100.0, 1),
        },
        "per_asset": asset_breakdown,
    }

    # ── 2. Stripped Pure A-Share Test & Zero-IQ Naive Benchmarks ──
    cal = w_dual.index
    # Pure A-share 4-factor (idle cash stays in 1.8% cash; Gold & Nasdaq zeroed!)
    w_pure_a = w_dual.copy()
    w_pure_a[g_cols] = 0.0
    bt_pure_a = _run_bt(w_pure_a)

    # Pure A-share rescaled to 100% cap (if user had no global ETFs and allowed A-share up to 100%)
    dc_pure_a_100 = generate_dual_core_signals(
        bundle.etf_adj_close,
        ff,
        DualCoreParams(a_share_principal_cap=1.0, global_anchor_cap=0.0, rebalance_deadband=0.06),
    ).target_weights[cols]
    bt_pure_a_100 = _run_bt(dc_pure_a_100)

    # Matched average A-share static exposure (no timing! Same ~45% avg A-share weight split across 4 A-ETFs + cash)
    avg_a_exp = float(bt_pure_a.weights_held[a_cols].sum(axis=1).mean())
    w_static_a_matched = _build_static_weights(
        cal,
        {"510300.SH": avg_a_exp * 0.25, "159915.SZ": avg_a_exp * 0.25, "588000.SH": avg_a_exp * 0.15, "510880.SH": avg_a_exp * 0.35},
        cols,
    )
    bt_static_a_matched = _run_bt(w_static_a_matched)

    # Ex-ante Naive Global Static 1: Simple All-Weather 40% A-Share (20% Div + 10% 300 + 10% CYB) + 25% Nasdaq + 25% Gold + 10% Cash
    w_naive_allweather = _build_static_weights(
        cal,
        {"510880.SH": 0.20, "510300.SH": 0.10, "159915.SZ": 0.10, "513100.SH": 0.25, "518880.SH": 0.25},
        cols,
    )
    bt_naive_allweather = _run_bt(w_naive_allweather)

    # Ex-post Matched Static Weights (exact same 11Y average weight per ETF, zero dynamic timing)
    matched_map = {c: float(bt_dual.weights_held[c].mean()) for c in cols}
    w_matched_static = _build_static_weights(cal, matched_map, cols)
    bt_matched_static = _run_bt(w_matched_static)

    # Simple 1-line Close > MA200 across the 6 ETFs
    w_ma200 = _build_simple_ma200_weights(bundle.etf_adj_close, cols, deadband=0.06)
    bt_ma200 = _run_bt(w_ma200)

    benchmarks_comparison = {
        "CoreV2_DualCore_Full": {"full": bt_dual.summary["full"], "oos": bt_dual.summary["oos"]},
        "Stripped_Pure_AShare_70Cap_CashIdle": {"full": bt_pure_a.summary["full"], "oos": bt_pure_a.summary["oos"]},
        "Stripped_Pure_AShare_100Cap_CashIdle": {"full": bt_pure_a_100.summary["full"], "oos": bt_pure_a_100.summary["oos"]},
        "Static_Pure_AShare_MatchedExposure": {"full": bt_static_a_matched.summary["full"], "oos": bt_static_a_matched.summary["oos"]},
        "Naive_ExAnte_40A_25NDX_25Gold_10Cash": {"full": bt_naive_allweather.summary["full"], "oos": bt_naive_allweather.summary["oos"]},
        "Static_Matched_AvgWeights_ZeroTiming": {"full": bt_matched_static.summary["full"], "oos": bt_matched_static.summary["oos"]},
        "Simple_1Line_MA200_6ETFs": {"full": bt_ma200.summary["full"], "oos": bt_ma200.summary["oos"]},
    }

    # ── 3. 1,000-Trial Circular Block-Bootstrap Timing Placebo Test ──
    # Preserve exact marginal weight trajectories, autocorrelation & turnover, but break calendar alignment!
    rng = np.random.default_rng(seed)
    w_sim = bt_dual.weights_held[cols].reindex(sim_dates).fillna(0.0).to_numpy(dtype=float)
    r_sim = etf_rets.to_numpy(dtype=float)
    to_mean_cost = float(bt_dual.total_cost / float(bt_dual.nav.iloc[0])) / len(sim_dates)

    # Actual fast daily return vector (verify correlation > 0.999 with exact share backtester)
    def _fast_ex_sharpe(w_mat: np.ndarray) -> tuple[float, float, float]:
        # w_mat[t-1] earns r_sim[t]
        w_lag = np.vstack([np.zeros((1, w_mat.shape[1])), w_mat[:-1]])
        cash_lag = np.clip(1.0 - w_lag.sum(axis=1), 0.0, 1.0)
        port_r = (w_lag * r_sim).sum(axis=1) + cash_lag * (costs.cash_annual_rate / 252.0) - to_mean_cost * 0.1
        n = len(port_r)
        tot = float(np.prod(1.0 + port_r) - 1.0)
        ann = float((1.0 + tot) ** (252.0 / n) - 1.0)
        vol = float(np.std(port_r, ddof=1) * np.sqrt(252.0))
        ex_sh = (ann - costs.cash_annual_rate) / vol if vol > 0 else 0.0
        nav = np.cumprod(1.0 + port_r)
        mdd = float(np.min(nav / np.maximum.accumulate(nav) - 1.0))
        return ann, ex_sh, mdd

    actual_ann, actual_ex_sh, actual_mdd = _fast_ex_sharpe(w_sim)
    # Also test pure A-share timing placebo separately!
    w_a_only = w_sim.copy()
    w_a_only[:, 4:] = 0.0
    actual_a_ann, actual_a_sh, _ = _fast_ex_sharpe(w_a_only)

    n_days = len(sim_dates)
    placebo_sharpes = np.empty(n_placebo_trials, dtype=float)
    placebo_anns = np.empty(n_placebo_trials, dtype=float)
    placebo_a_sharpes = np.empty(n_placebo_trials, dtype=float)

    for k in range(n_placebo_trials):
        shift_a = int(rng.integers(125, n_days - 125))
        shift_g = int(rng.integers(125, n_days - 125))
        w_perm = np.empty_like(w_sim)
        w_perm[:, :4] = np.roll(w_sim[:, :4], shift_a, axis=0)
        w_perm[:, 4:] = np.roll(w_sim[:, 4:], shift_g, axis=0)
        row_sum = w_perm.sum(axis=1)
        over = row_sum > 1.0
        if np.any(over):
            w_perm[over] /= row_sum[over, None]
        p_ann, p_sh, _ = _fast_ex_sharpe(w_perm)
        placebo_anns[k] = p_ann
        placebo_sharpes[k] = p_sh

        w_pa = np.zeros_like(w_sim)
        w_pa[:, :4] = np.roll(w_a_only[:, :4], shift_a, axis=0)
        _, pa_sh, _ = _fast_ex_sharpe(w_pa)
        placebo_a_sharpes[k] = pa_sh

    p_val_full = float(np.mean(placebo_sharpes >= actual_ex_sh))
    p_val_pure_a = float(np.mean(placebo_a_sharpes >= actual_a_sh))

    placebo_test = {
        "n_trials": n_placebo_trials,
        "dual_core_actual_ex_sharpe": round(actual_ex_sh, 3),
        "dual_core_placebo_median_ex_sharpe": round(float(np.median(placebo_sharpes)), 3),
        "dual_core_placebo_p95_ex_sharpe": round(float(np.percentile(placebo_sharpes, 95)), 3),
        "dual_core_placebo_median_ann_ret_pct": round(float(np.median(placebo_anns) * 100.0), 2),
        "dual_core_timing_p_value": round(p_val_full, 4),
        "pure_a_actual_ex_sharpe": round(actual_a_sh, 3),
        "pure_a_placebo_median_ex_sharpe": round(float(np.median(placebo_a_sharpes)), 3),
        "pure_a_placebo_p95_ex_sharpe": round(float(np.percentile(placebo_a_sharpes, 95)), 3),
        "pure_a_timing_p_value": round(p_val_pure_a, 4),
    }

    # ── 4. Nasdaq QDII / Overseas Zero-Real-Return Stress Test ──
    # What if 513100.SH & 518880.SH delivered only cash rate (1.8%/yr) instead of a historic super-bull?
    stress_close = bundle.etf_adj_close[cols].copy()
    stress_open = bundle.etf_adj_open[cols].copy()
    flat_growth = (1.0 + 0.018 / 252.0) ** np.arange(len(stress_close))
    for gc in g_cols:
        base0 = float(stress_close[gc].dropna().iloc[0])
        s_flat = pd.Series(base0 * flat_growth, index=stress_close.index)
        stress_close[gc] = s_flat
        stress_open[gc] = s_flat
    ff_stress = compute_four_factor_frame(
        bundle.index_close,
        bundle.industry_close,
        bundle.industry_amount,
        etf_adj_close=stress_close,
        alla_pe_median=bundle.alla_pe,
        cyb_pe=bundle.cyb_pe,
        hs300_pe=bundle.hs300_pe,
        cn10y=bundle.cn10y,
    )
    sig_stress = generate_dual_core_signals(stress_close, ff_stress, dc_params)
    bt_stress = run_daily_backtest(
        sig_stress.target_weights[cols],
        stress_open,
        stress_close,
        bundle.etf_volume[cols].fillna(0.0),
        kinds,
        start=start,
        end=end,
        oos_start=oos_start,
        benchmark_close=hs300_bm,
        execution="next_open",
        costs=costs,
    )

    return {
        "sleeve_attribution": sleeve_attribution,
        "benchmarks_comparison": benchmarks_comparison,
        "timing_placebo_test": placebo_test,
        "overseas_zero_alpha_stress_test": {
            "full": bt_stress.summary["full"],
            "oos": bt_stress.summary["oos"],
        },
    }
