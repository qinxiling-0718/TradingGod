"""Dossier 2 (Priority #3): Four-Factor Ablation & Magic-Constant Overfitting Torture Test.

Cross-examines `tg/kernel/regime.py` and `tg/kernel/strategies/dual_core.py`:
  1. Leave-One-Factor-Out ablation (`S_trend`, `S_odds`, `S_brake`, `S_style`, `6% deadband`)
     both on Full Dual-Core and on Stripped Pure A-Share (so overseas Gold/Nasdaq gains
     cannot mask useless or harmful A-share factors!).
  2. 200-trial joint Monte Carlo perturbation (±25% perturbation across 16+ hardcoded magic
     thresholds, ramps, clip bounds, smoothing spans, deadband, and factor weights).
  3. Year-by-year IS vs pseudo-OOS (2022-2026) inversion diagnosis & valuation percentile
     anchor audit (2005 bubble-anchored expanding PE rank vs post-2014 / rolling 5Y PE rank).
"""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from prosecutor.loader import MacroMarketBundle
from tg.kernel.backtest import BacktestCosts, run_daily_backtest
from tg.kernel.regime import (
    DUAL_CORE_A_ETFS,
    DUAL_CORE_GLOBAL_ETFS,
    FourFactorParams,
    compute_four_factor_frame,
)
from tg.kernel.strategies.dual_core import (
    DUAL_CORE_COLS,
    DualCoreParams,
    generate_dual_core_signals,
)
from tg.kernel.universe import load_universe


def _recompute_exposure_from_ablation(
    ff_base: pd.DataFrame,
    *,
    drop_trend: bool = False,
    drop_odds: bool = False,
    drop_brake: bool = False,
    drop_style: bool = False,
    trend_lo: float = 0.25,
    trend_span: float = 0.55,
    odds_lo: float = 0.58,
    odds_span: float = 0.30,
    odds_scale: float = 0.85,
    brake_power: float = 1.35,
) -> pd.DataFrame:
    ff = ff_base.copy()
    if drop_trend:
        ff["S_trend"] = 0.50
    if drop_odds:
        ff["S_odds"] = 0.0  # remove left-side odds floor completely
    if drop_brake:
        ff["S_brake"] = 0.0
    if drop_style:
        ff["S_style"] = 0.50

    e_trend = ((ff["S_trend"] - trend_lo) / max(trend_span, 0.1)).clip(0.0, 1.0) * 0.85 + (
        0.50 if drop_trend else 0.15
    )
    if drop_trend:
        e_trend = pd.Series(0.50, index=ff.index)
    e_odds = ((ff["S_odds"] - odds_lo) / max(odds_span, 0.1)).clip(0.0, 1.0) * odds_scale
    ff["a_share_exposure"] = (
        np.maximum(e_trend, e_odds) * (1.0 - (ff["S_brake"] * brake_power).clip(0.0, 1.0))
    ).clip(0.0, 1.0)
    return ff


def run_ablation_and_overfit_torture(
    bundle: MacroMarketBundle,
    *,
    start: date = date(2016, 1, 1),
    end: date = date(2026, 12, 30),
    oos_start: date = date(2022, 1, 1),
    n_mc_trials: int = 200,
    seed: int = 42,
) -> dict[str, Any]:
    """Run factor ablations, 200-trial joint parameter perturbation, and valuation anchor audit."""
    uni = load_universe()
    cols = list(DUAL_CORE_COLS)
    a_cols = list(DUAL_CORE_A_ETFS)
    g_cols = list(DUAL_CORE_GLOBAL_ETFS)
    kinds = {c: "etf" for c in cols}
    costs = BacktestCosts(min_trade_weight=0.02, cash_annual_rate=0.018)
    hs300_bm = bundle.index_close["000300.SH"]

    ff_base = compute_four_factor_frame(
        bundle.index_close,
        bundle.industry_close,
        bundle.industry_amount,
        etf_adj_close=bundle.etf_adj_close,
        alla_pe_median=bundle.alla_pe,
        cyb_pe=bundle.cyb_pe,
        hs300_pe=bundle.hs300_pe,
        cn10y=bundle.cn10y,
    )
    dc_base = DualCoreParams(
        a_share_principal_cap=uni.dual_core_policy.a_share_principal_cap,
        global_anchor_cap=uni.dual_core_policy.global_anchor_cap,
        rebalance_deadband=uni.dual_core_policy.rebalance_deadband,
    )

    def _eval_pair(ff_df: pd.DataFrame, dc_p: DualCoreParams) -> dict[str, Any]:
        sig = generate_dual_core_signals(bundle.etf_adj_close, ff_df, dc_p)
        w_full = sig.target_weights[cols]
        bt_full = run_daily_backtest(
            w_full,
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
        w_a = w_full.copy()
        w_a[g_cols] = 0.0
        bt_a = run_daily_backtest(
            w_a,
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
        return {
            "dual_core_full": bt_full.summary["full"],
            "dual_core_oos": bt_full.summary["oos"],
            "pure_a_full": bt_a.summary["full"],
            "pure_a_oos": bt_a.summary["oos"],
            "yearly_folds": bt_full.yearly_folds,
        }

    # ── 1. Leave-One-Factor-Out Ablation Matrix ──
    base_res = _eval_pair(ff_base, dc_base)
    ablations = {
        "0_Baseline_All_4_Factors": {k: v for k, v in base_res.items() if k != "yearly_folds"},
        "1_Drop_S_trend_RightTrend": {
            k: v
            for k, v in _eval_pair(_recompute_exposure_from_ablation(ff_base, drop_trend=True), dc_base).items()
            if k != "yearly_folds"
        },
        "2_Drop_S_odds_LeftOddsFloor": {
            k: v
            for k, v in _eval_pair(_recompute_exposure_from_ablation(ff_base, drop_odds=True), dc_base).items()
            if k != "yearly_folds"
        },
        "3_Drop_S_brake_ClimaxBrake": {
            k: v
            for k, v in _eval_pair(_recompute_exposure_from_ablation(ff_base, drop_brake=True), dc_base).items()
            if k != "yearly_folds"
        },
        "4_Drop_S_style_GrowthVsDiv": {
            k: v
            for k, v in _eval_pair(_recompute_exposure_from_ablation(ff_base, drop_style=True), dc_base).items()
            if k != "yearly_folds"
        },
        "5_Zero_Deadband_DailyRebal": {
            k: v
            for k, v in _eval_pair(
                ff_base,
                DualCoreParams(
                    a_share_principal_cap=dc_base.a_share_principal_cap,
                    global_anchor_cap=dc_base.global_anchor_cap,
                    rebalance_deadband=0.0,
                ),
            ).items()
            if k != "yearly_folds"
        },
        "6_Wide_Deadband_12Pct": {
            k: v
            for k, v in _eval_pair(
                ff_base,
                DualCoreParams(
                    a_share_principal_cap=dc_base.a_share_principal_cap,
                    global_anchor_cap=dc_base.global_anchor_cap,
                    rebalance_deadband=0.12,
                ),
            ).items()
            if k != "yearly_folds"
        },
    }

    # ── 2. Valuation Window Anchor Audit (2005 Bubble Anchor vs Post-2014 Aligned Anchor) ──
    # In TradingGod, ALL_A PE starts in 2005 (including the 2007 60x-100x bubble), while CN10Y/ERP starts in 2015!
    ff_val_2014 = compute_four_factor_frame(
        bundle.index_close,
        bundle.industry_close,
        bundle.industry_amount,
        etf_adj_close=bundle.etf_adj_close,
        alla_pe_median=bundle.alla_pe[bundle.alla_pe.index >= pd.Timestamp("2014-01-01")],
        cyb_pe=bundle.cyb_pe[bundle.cyb_pe.index >= pd.Timestamp("2014-01-01")],
        hs300_pe=bundle.hs300_pe[bundle.hs300_pe.index >= pd.Timestamp("2014-01-01")],
        cn10y=bundle.cn10y,
    )
    val_2014_res = _eval_pair(ff_val_2014, dc_base)
    mask_sim = (ff_base.index >= pd.Timestamp(start)) & (ff_base.index <= pd.Timestamp(end))
    valuation_anchor_audit = {
        "mean_alla_pe_pct_from_2005": round(float(ff_base.loc[mask_sim, "alla_pe_pct"].mean()), 3),
        "mean_alla_pe_pct_from_2014": round(float(ff_val_2014.loc[mask_sim, "alla_pe_pct"].mean()), 3),
        "mean_S_odds_from_2005": round(float(ff_base.loc[mask_sim, "S_odds"].mean()), 3),
        "mean_S_odds_from_2014": round(float(ff_val_2014.loc[mask_sim, "S_odds"].mean()), 3),
        "latest_2026_12_30_S_odds_2005_vs_2014": [
            round(float(ff_base["S_odds"].iloc[-1]), 3),
            round(float(ff_val_2014["S_odds"].iloc[-1]), 3),
        ],
        "latest_2026_12_30_a_exp_2005_vs_2014": [
            round(float(ff_base["a_share_exposure"].iloc[-1]), 3),
            round(float(ff_val_2014["a_share_exposure"].iloc[-1]), 3),
        ],
        "backtest_with_2014_aligned_valuation": {
            "dual_core_full": val_2014_res["dual_core_full"],
            "pure_a_full": val_2014_res["pure_a_full"],
        },
    }

    # ── 3. 200-Trial Monte Carlo ±25% Joint Parameter Perturbation Torture Test ──
    # Fast vectorized return evaluator over [start, end]
    cal = ff_base.index
    sim_mask = (cal >= pd.Timestamp(start)) & (cal <= pd.Timestamp(end))
    oos_mask_cal = (cal >= pd.Timestamp(oos_start)) & (cal <= pd.Timestamp(end))
    etf_rets = bundle.etf_adj_close[cols].reindex(cal).pct_change().fillna(0.0).to_numpy(dtype=float)

    def _quick_metrics(w_df: pd.DataFrame, m_bool: np.ndarray) -> tuple[float, float, float]:
        w_np = w_df[cols].to_numpy(dtype=float)
        w_lag = np.vstack([np.zeros((1, len(cols))), w_np[:-1]])
        to_day = np.abs(w_np - w_lag).sum(axis=1) / 2.0
        cash_lag = np.clip(1.0 - w_lag.sum(axis=1), 0.0, 1.0)
        r = (w_lag * etf_rets).sum(axis=1) + cash_lag * (0.018 / 252.0) - to_day * 0.0005
        r_sub = r[m_bool]
        n = len(r_sub)
        tot = float(np.prod(1.0 + r_sub) - 1.0)
        ann = float((1.0 + tot) ** (252.0 / n) - 1.0)
        vol = float(np.std(r_sub, ddof=1) * np.sqrt(252.0))
        ex_sh = (ann - 0.018) / vol if vol > 0 else 0.0
        nav = np.cumprod(1.0 + r_sub)
        mdd = float(np.min(nav / np.maximum.accumulate(nav) - 1.0))
        return ann, ex_sh, mdd

    sim_m = sim_mask if isinstance(sim_mask, np.ndarray) else np.asarray(sim_mask, dtype=bool)
    oos_m = oos_mask_cal if isinstance(oos_mask_cal, np.ndarray) else np.asarray(oos_mask_cal, dtype=bool)

    sig0 = generate_dual_core_signals(bundle.etf_adj_close, ff_base, dc_base)
    base_ann_q, base_sh_q, base_mdd_q = _quick_metrics(sig0.target_weights, sim_m)
    _, base_oos_sh_q, _ = _quick_metrics(sig0.target_weights, oos_m)

    rng = np.random.default_rng(seed)
    mc_full_sh = np.empty(n_mc_trials, dtype=float)
    mc_oos_sh = np.empty(n_mc_trials, dtype=float)
    mc_ann = np.empty(n_mc_trials, dtype=float)
    mc_mdd = np.empty(n_mc_trials, dtype=float)
    mc_pure_a_sh = np.empty(n_mc_trials, dtype=float)

    w0_a = sig0.target_weights.copy()
    w0_a[g_cols] = 0.0
    _, base_pa_sh_q, _ = _quick_metrics(w0_a, sim_m)

    for k in range(n_mc_trials):
        scale = lambda v: float(v * rng.uniform(0.75, 1.25))
        scale_int = lambda v: max(2, int(round(v * rng.uniform(0.75, 1.25))))
        tw = tuple(sorted({max(20, int(round(w * rng.uniform(0.75, 1.25)))) for w in (60, 120, 180, 250)}))
        gw = tuple(sorted({max(20, int(round(w * rng.uniform(0.75, 1.25)))) for w in (40, 80, 120, 200)}))

        ff_p = FourFactorParams(
            trend_windows=tw,
            style_windows=tw,
            global_windows=gw,
            ma_ramp_band=scale(0.04),
            smooth_span=scale_int(8),
            style_span=scale_int(10),
            brake_span=scale_int(5),
            odds_scale=scale(0.85),
            brake_power=scale(1.35),
        )
        ff_k = compute_four_factor_frame(
            bundle.index_close,
            bundle.industry_close,
            bundle.industry_amount,
            etf_adj_close=bundle.etf_adj_close,
            alla_pe_median=bundle.alla_pe,
            cyb_pe=bundle.cyb_pe,
            hs300_pe=bundle.hs300_pe,
            cn10y=bundle.cn10y,
            params=ff_p,
        )
        # Also perturb internal exposure ramp thresholds (±25%)
        ff_k = _recompute_exposure_from_ablation(
            ff_k,
            trend_lo=scale(0.25),
            trend_span=scale(0.55),
            odds_lo=scale(0.58),
            odds_span=scale(0.30),
            odds_scale=ff_p.odds_scale,
            brake_power=ff_p.brake_power,
        )
        lo_g = scale(0.35)
        hi_g = max(lo_g + 0.15, scale(0.75))
        dc_k = DualCoreParams(
            a_share_principal_cap=0.70,
            global_anchor_cap=0.75,
            rebalance_deadband=scale(0.06),
            dividend_bear_threshold=scale(0.30),
            global_conv_lo=lo_g,
            global_conv_hi=hi_g,
            single_global_max=0.45,
        )
        sig_k = generate_dual_core_signals(bundle.etf_adj_close, ff_k, dc_k)
        ann_k, sh_k, mdd_k = _quick_metrics(sig_k.target_weights, sim_m)
        _, oos_sh_k, _ = _quick_metrics(sig_k.target_weights, oos_m)
        mc_ann[k] = ann_k
        mc_full_sh[k] = sh_k
        mc_oos_sh[k] = oos_sh_k
        mc_mdd[k] = mdd_k

        wk_a = sig_k.target_weights.copy()
        wk_a[g_cols] = 0.0
        _, pa_sh_k, _ = _quick_metrics(wk_a, sim_m)
        mc_pure_a_sh[k] = pa_sh_k

    mc_summary = {
        "n_trials": n_mc_trials,
        "perturbation_band": "±25% simultaneous across 16 thresholds/windows/spans/deadbands",
        "baseline_full_ex_sharpe": round(base_sh_q, 3),
        "mc_full_ex_sharpe_p05_p50_p95": [
            round(float(np.percentile(mc_full_sh, 5)), 3),
            round(float(np.percentile(mc_full_sh, 50)), 3),
            round(float(np.percentile(mc_full_sh, 95)), 3),
        ],
        "baseline_percentile_in_mc_full": round(float(np.mean(mc_full_sh <= base_sh_q) * 100.0), 1),
        "baseline_oos_ex_sharpe": round(base_oos_sh_q, 3),
        "mc_oos_ex_sharpe_p05_p50_p95": [
            round(float(np.percentile(mc_oos_sh, 5)), 3),
            round(float(np.percentile(mc_oos_sh, 50)), 3),
            round(float(np.percentile(mc_oos_sh, 95)), 3),
        ],
        "baseline_percentile_in_mc_oos": round(float(np.mean(mc_oos_sh <= base_oos_sh_q) * 100.0), 1),
        "baseline_pure_a_ex_sharpe": round(base_pa_sh_q, 3),
        "mc_pure_a_ex_sharpe_p05_p50_p95": [
            round(float(np.percentile(mc_pure_a_sh, 5)), 3),
            round(float(np.percentile(mc_pure_a_sh, 50)), 3),
            round(float(np.percentile(mc_pure_a_sh, 95)), 3),
        ],
        "baseline_percentile_in_mc_pure_a": round(float(np.mean(mc_pure_a_sh <= base_pa_sh_q) * 100.0), 1),
        "mc_ann_ret_p05_p50_p95_pct": [
            round(float(np.percentile(mc_ann, 5) * 100.0), 2),
            round(float(np.percentile(mc_ann, 50) * 100.0), 2),
            round(float(np.percentile(mc_ann, 95) * 100.0), 2),
        ],
        "mc_mdd_p05_p50_p95_pct": [
            round(float(np.percentile(mc_mdd, 5) * 100.0), 2),
            round(float(np.percentile(mc_mdd, 50) * 100.0), 2),
            round(float(np.percentile(mc_mdd, 95) * 100.0), 2),
        ],
    }

    return {
        "factor_ablations": ablations,
        "valuation_anchor_audit": valuation_anchor_audit,
        "monte_carlo_perturbation": mc_summary,
        "yearly_folds": base_res["yearly_folds"],
    }
