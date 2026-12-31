"""Dossier 3 (Priority #1): Prosecution of Daily Briefing, Weekly Review & Off-Backtest Patches.

Cross-examines the exact operational outputs that guide real user trades every day/week:
  1. Intra-system schizophrenia (`core/v2` vs `core/v1` vs `weekly_review` verbal overrides)
     and what happens to historical returns when daily/weekly report patches (Global Tail-Risk
     Red cap, 5th-Dim National Team cooling exit, Weekly MA60 ETF exit) are actually backtested.
  2. Non-overlapping episode forensics (true sample size N_episodes vs inflated N_days) for
     Global Tail-Risk Shield, 5th-Dim National Team phases, NT 5-ETF creation-VWAP cost lines,
     and `core/v1` `ignition` (+0.14 Sharpe trap).
  3. Blind cross-pool historical trial (`Core 41` 2026 hand-picked winners vs `Control 140`
     zero-hindsight IPO-stratified A-share cohort) of every stock rule in `daily_briefing.py`,
     `weekly_review.py`, and `stock_health_board.py` v3.0.
  4. Live second-opinion interrogation of today's reports and `config/holdings.yaml`.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

import numpy as np
import pandas as pd

from prosecutor.loader import MacroMarketBundle, StockPoolBundle
from tg.kernel.backtest import BacktestCosts, run_daily_backtest
from tg.kernel.regime import (
    DUAL_CORE_A_ETFS,
    DUAL_CORE_GLOBAL_ETFS,
    FourFactorParams,
    RegimeParams,
    compute_four_factor_frame,
    compute_national_team_frame,
    compute_regime_frame,
)
from tg.kernel.strategies.dual_core import (
    DUAL_CORE_COLS,
    DualCoreParams,
    generate_dual_core_signals,
)
from tg.kernel.strategies.role_rotation import (
    RoleRotationParams,
    generate_role_rotation_signals,
)
from tg.kernel.universe import load_universe
from tools.stock_health_board import (
    _compute_ttm_from_ytd,
    classify_decoupling_sonar,
    classify_odds_bet,
    compute_implied_cagr,
    detect_mirage_pe,
    evaluate_minefields,
)
from tools.weekly_review import load_holdings


# ── 1. Vectorized Daily Reconstruction of Off-Backtest Report Signals ───────


def reconstruct_global_tail_risk_series(bundle: MacroMarketBundle) -> pd.DataFrame:
    """Reconstruct `tools/daily_briefing.py:compute_global_tail_risk` causally on every trading day."""
    cal = bundle.index_close.index.sort_values()
    us10 = bundle.us10y.reindex(cal.union(bundle.us10y.index)).sort_index().ffill().reindex(cal)
    cn10 = bundle.cn10y.reindex(cal.union(bundle.cn10y.index)).sort_index().ffill().reindex(cal)

    ec = bundle.etf_adj_close.reindex(cal)
    gold = ec["518880.SH"] if "518880.SH" in ec.columns else pd.Series(np.nan, index=cal)
    ndx = ec["513100.SH"] if "513100.SH" in ec.columns else pd.Series(np.nan, index=cal)

    g_hi = gold.rolling(250, min_periods=60).max()
    g_ma60 = gold.rolling(60, min_periods=60).mean()
    g_dd = (gold / g_hi - 1.0) * 100.0
    g_above_ma60 = gold > g_ma60

    n_hi = ndx.rolling(250, min_periods=60).max()
    n_ma60 = ndx.rolling(60, min_periods=60).mean()
    n_dd = (ndx / n_hi - 1.0) * 100.0
    n_vs_ma60 = (ndx / n_ma60 - 1.0) * 100.0
    n_above_ma60 = ndx > n_ma60

    high_yield = us10 >= 4.80
    gold_broken = g_dd <= -15.0
    ndx_broken = (n_dd <= -10.0) & (n_vs_ma60 < 0.0)

    is_red = high_yield & (gold_broken | ndx_broken)
    is_caution = (~is_red) & ((us10 >= 4.60) | gold_broken | (n_vs_ma60 <= -3.0))

    codes = np.where(is_red, "TAIL_RISK_RED", np.where(is_caution, "CAUTION", "CALM"))
    return pd.DataFrame(
        {
            "alert_code": codes,
            "us_10y": us10,
            "cn_10y": cn10,
            "gold_dd_1y_pct": g_dd,
            "gold_above_ma60": g_above_ma60,
            "ndx_dd_1y_pct": n_dd,
            "ndx_vs_ma60_pct": n_vs_ma60,
            "ndx_above_ma60": n_above_ma60,
        },
        index=cal,
    )


def reconstruct_nt_phase_series(
    bundle: MacroMarketBundle,
    s_trend: pd.Series,
) -> pd.DataFrame:
    """Reconstruct daily 5th-Dim National Team phase over the available share history."""
    hs300 = bundle.index_close["000300.SH"].dropna()
    mkt_amt = bundle.industry_amount.sum(axis=1) if not bundle.industry_amount.empty else None
    sse_mgn_yi = (bundle.sse_margin / 1e8).shift(1) if not bundle.sse_margin.empty else None
    # Note: etf_share_daily has PIT knowledge_time = T+1 08:30, which is available BEFORE
    # day T+1 09:30 open execution! So signal decided for T+1 open sees day T share flow,
    # matching how `run_daily_backtest` shifts target_weights[t] -> executed at open[t+1].
    nt = compute_national_team_frame(
        bundle.etf_share_df,
        hs300,
        mkt_amount_yi=mkt_amt,
        sse_margin_yi=sse_mgn_yi,
    )
    if nt.empty:
        return nt

    phases: list[str] = []
    cooling: list[bool] = []
    st_aligned = s_trend.reindex(nt.index).fillna(0.5)
    for dt, row in nt.iterrows():
        b20 = None if pd.isna(row["broad_20d_yi"]) else float(row["broad_20d_yi"])
        b60 = None if pd.isna(row["broad_60d_yi"]) else float(row["broad_60d_yi"])
        m5 = None if pd.isna(row["sse_margin_5d_yi"]) else float(row["sse_margin_5d_yi"])
        m20 = None if pd.isna(row["sse_margin_20d_yi"]) else float(row["sse_margin_20d_yi"])
        h20 = None if pd.isna(row["hs300_20d_ret"]) else float(row["hs300_20d_ret"])
        st = float(st_aligned.loc[dt])

        is_cool = bool(b20 is not None and b20 <= -800.0)
        cooling.append(is_cool)
        if is_cool:
            phases.append("NT_COOLING_EXIT")
        elif b20 is not None and b20 <= -300.0 and h20 is not None and h20 > 0.03:
            phases.append("NT_DISTRIBUTING_INTO_RALLY")
        elif (
            b60 is not None
            and b60 >= 500.0
            and m5 is not None
            and m5 > 0.0
            and m20 is not None
            and m20 > 0.0
            and st >= 0.45
        ):
            phases.append("NT_HANDOFF_IGNITION")
        elif (b20 is not None and b20 >= 300.0) or (b60 is not None and b60 >= 1000.0):
            phases.append("NT_SOLO_FLOOR")
        else:
            phases.append("NT_NEUTRAL")

    nt = nt.copy()
    nt["nt_phase"] = phases
    nt["nt_cooling_alert"] = cooling
    return nt


# ── 2. Indictment 3.1: Module Schizophrenia & Off-Backtest Report Patches ──


def audit_schizophrenia_and_report_patches(
    bundle: MacroMarketBundle,
    core_stocks: StockPoolBundle,
    *,
    start: date = date(2016, 1, 1),
    end: date = date(2026, 12, 30),
    oos_start: date = date(2022, 1, 1),
) -> dict[str, Any]:
    """Compare `core/v2` vs `core/v1` vs `weekly_review` rules in live backtests."""
    uni = load_universe()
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
    dc_sig = generate_dual_core_signals(bundle.etf_adj_close, ff, dc_params)
    w_v2 = dc_sig.target_weights.copy()

    # Reconstruct core/v1 Role Rotation weights
    reg_v1 = compute_regime_frame(
        bundle.index_close,
        bundle.index_volume,
        bundle.industry_close,
        index_high=bundle.index_high,
        index_low=bundle.index_low,
        margin_balance=bundle.sse_margin.reindex(bundle.index_close.index).ffill().shift(1)
        if not bundle.sse_margin.empty
        else None,
        params=RegimeParams(),
    )
    comb_close = pd.concat(
        [bundle.etf_adj_close, core_stocks.adj_close], axis=1
    ).reindex(bundle.index_close.index)
    comb_close = comb_close.loc[:, ~comb_close.columns.duplicated()]
    rr_sig = generate_role_rotation_signals(comb_close, reg_v1, uni, RoleRotationParams())
    w_v1 = rr_sig.target_weights

    tail_df = reconstruct_global_tail_risk_series(bundle).reindex(w_v2.index)
    nt_df = reconstruct_nt_phase_series(bundle, ff["S_trend"]).reindex(w_v2.index)

    mask = (w_v2.index >= pd.Timestamp(start)) & (w_v2.index <= pd.Timestamp(end))
    sub_dates = w_v2.index[mask]

    # Domestic equity weights comparison: core/v2 vs core/v1
    dom_v2 = w_v2.loc[sub_dates, list(DUAL_CORE_A_ETFS)].sum(axis=1)
    dom_cols_v1 = [c for c in w_v1.columns if uni.is_domestic_equity(c)]
    dom_v1 = w_v1.reindex(sub_dates)[dom_cols_v1].fillna(0.0).sum(axis=1)
    diff_v2_v1 = (dom_v2 - dom_v1).abs()

    # Global ETF contradiction: core/v2 holds >5% Gold/Nasdaq on days weekly_review says EXIT (< MA60)!
    gold_contradict = (w_v2.loc[sub_dates, "518880.SH"] > 0.05) & (~tail_df.loc[sub_dates, "gold_above_ma60"].fillna(True))
    ndx_contradict = (w_v2.loc[sub_dates, "513100.SH"] > 0.05) & (~tail_df.loc[sub_dates, "ndx_above_ma60"].fillna(True))
    any_global_ma60_conflict = gold_contradict | ndx_contradict

    # Build Patched Weight Matrices reflecting actual Daily/Weekly Report instructions!
    a_cols = list(DUAL_CORE_A_ETFS)
    off_a_cols = ["588000.SH", "159915.SZ", "510300.SH"]

    # Variant 1: Apply Weekly Review's TAIL_RISK_RED cap (compress A-share <= 30%, excess to cash)
    w_tail = w_v2.copy()
    red_days = tail_df["alert_code"] == "TAIL_RISK_RED"
    a_sum = w_tail[a_cols].sum(axis=1)
    over_30 = red_days & (a_sum > 0.30)
    scale_30 = (0.30 / a_sum.replace(0.0, np.nan)).fillna(1.0)
    w_tail.loc[over_30, a_cols] = w_tail.loc[over_30, a_cols].mul(scale_30[over_30], axis=0)

    # Variant 2: Apply Weekly Review's Global ETF < MA60 -> EXIT rule (`evaluate_holding_stage:183`)
    w_ma60 = w_v2.copy()
    w_ma60.loc[~tail_df["gold_above_ma60"].fillna(True), "518880.SH"] = 0.0
    w_ma60.loc[~tail_df["ndx_above_ma60"].fillna(True), "513100.SH"] = 0.0

    # Variant 3: Apply 5th-Dim NT_COOLING_EXIT (`evaluate_holding_stage:180` -> EXIT 588000/159915/510300)
    w_nt = w_v2.copy()
    cool_days = nt_df["nt_cooling_alert"].fillna(False).astype(bool)
    w_nt.loc[cool_days, off_a_cols] = 0.0

    # Variant 4: Combined Weekly Review Actual Prescription (TailRisk Red + Global MA60 Exit + NT Cooling Exit)
    w_full_report = w_tail.copy()
    w_full_report.loc[~tail_df["gold_above_ma60"].fillna(True), "518880.SH"] = 0.0
    w_full_report.loc[~tail_df["ndx_above_ma60"].fillna(True), "513100.SH"] = 0.0
    w_full_report.loc[cool_days, off_a_cols] = 0.0

    etf_cols = list(DUAL_CORE_COLS)
    kinds = {c: "etf" for c in etf_cols}
    costs = BacktestCosts(min_trade_weight=0.02, cash_annual_rate=0.018)
    hs300_bm = bundle.index_close["000300.SH"]

    def _bt(weights: pd.DataFrame, s_dt: date, e_dt: date) -> dict[str, Any]:
        res = run_daily_backtest(
            weights[etf_cols],
            bundle.etf_adj_open[etf_cols],
            bundle.etf_adj_close[etf_cols],
            bundle.etf_volume[etf_cols].fillna(0.0),
            kinds,
            start=s_dt,
            end=e_dt,
            oos_start=oos_start,
            benchmark_close=hs300_bm,
            execution="next_open",
            costs=costs,
        )
        return {
            "full": res.summary["full"],
            "oos": res.summary["oos"],
        }

    variants_full = {
        "V0_CoreV2_Claimed_Backtest": _bt(w_v2, start, end),
        "V1_Plus_TailRisk_Red_Cap30": _bt(w_tail, start, end),
        "V2_Plus_Weekly_Global_MA60_Exit": _bt(w_ma60, start, end),
        "V3_Plus_NTCooling_Offense_Exit": _bt(w_nt, start, end),
        "V4_All_WeeklyReport_Rules_Combined": _bt(w_full_report, start, end),
    }

    # Sub-window 2023-11-01..2026-12-30 where National Team share ledger is active
    nt_start = date(2023, 11, 1)
    variants_nt_era = {
        name: _bt(w_mat, nt_start, end)["full"]
        for name, w_mat in (
            ("V0_CoreV2_Claimed", w_v2),
            ("V1_TailRisk_Cap30", w_tail),
            ("V3_NTCooling_Exit", w_nt),
            ("V4_All_Report_Rules", w_full_report),
        )
    }

    return {
        "period": f"{start} -> {end} ({len(sub_dates)} trading days)",
        "conflict_stats": {
            "v2_vs_v1_mean_abs_dom_diff_pct": round(float(diff_v2_v1.mean() * 100.0), 1),
            "v2_vs_v1_severe_conflict_ge20pct_days": int((diff_v2_v1 >= 0.20).sum()),
            "v2_vs_v1_severe_conflict_rate_pct": round(float((diff_v2_v1 >= 0.20).mean() * 100.0), 1),
            "v2_vs_v1_extreme_conflict_ge35pct_rate_pct": round(float((diff_v2_v1 >= 0.35).mean() * 100.0), 1),
            "global_etf_hold_vs_weekly_ma60_exit_conflict_days": int(any_global_ma60_conflict.sum()),
            "global_etf_conflict_rate_pct": round(float(any_global_ma60_conflict.mean() * 100.0), 1),
            "gold_conflict_days": int(gold_contradict.sum()),
            "ndx_conflict_days": int(ndx_contradict.sum()),
            "tail_risk_red_days": int((tail_df.loc[sub_dates, "alert_code"] == "TAIL_RISK_RED").sum()),
            "tail_risk_caution_days": int((tail_df.loc[sub_dates, "alert_code"] == "CAUTION").sum()),
            "nt_cooling_days_since_2023Q4": int(cool_days.loc[sub_dates].sum()),
        },
        "backtest_2016_2026": variants_full,
        "backtest_nt_era_2023Q4_2026": variants_nt_era,
    }


# ── 3. Indictment 3.2: True Independent Episode Forensics (Small-N Trial) ──


def _cluster_episodes(mask: pd.Series, cooldown_days: int = 10) -> list[tuple[pd.Timestamp, pd.Timestamp, int]]:
    """Cluster boolean trigger series into non-overlapping episodes separated by > cooldown_days."""
    active_idx = np.where(mask.fillna(False).to_numpy(dtype=bool))[0]
    if len(active_idx) == 0:
        return []
    dates = mask.index
    episodes: list[tuple[pd.Timestamp, pd.Timestamp, int]] = []
    ep_start = active_idx[0]
    ep_prev = active_idx[0]
    count = 1
    for pos in active_idx[1:]:
        if pos - ep_prev <= cooldown_days:
            ep_prev = pos
            count += 1
        else:
            episodes.append((dates[ep_start], dates[ep_prev], count))
            ep_start = pos
            ep_prev = pos
            count = 1
    episodes.append((dates[ep_start], dates[ep_prev], count))
    return episodes


def _evaluate_episodes_forward(
    mask: pd.Series,
    benchmarks: dict[str, pd.Series],
    *,
    horizons: tuple[int, ...] = (5, 20, 60, 120),
    cooldown_days: int = 10,
) -> dict[str, Any]:
    """Compute true independent episode count and forward T+1..T+h returns from episode onset."""
    cal = mask.index
    episodes = _cluster_episodes(mask, cooldown_days=cooldown_days)
    pos_map = {dt: i for i, dt in enumerate(cal)}

    ep_details: list[dict[str, Any]] = []
    fwd_by_bm: dict[str, dict[int, list[float]]] = {
        bm: {h: [] for h in horizons} for bm in benchmarks
    }

    for s_dt, e_dt, n_active in episodes:
        i0 = pos_map[s_dt]
        # Execute at T+1 close (or T close -> T+h close strictly after signal day T)
        rec: dict[str, Any] = {
            "onset_date": str(s_dt.date()),
            "end_date": str(e_dt.date()),
            "active_days": int(n_active),
        }
        for bm_name, s_px in benchmarks.items():
            px = s_px.reindex(cal).ffill()
            if i0 + 1 >= len(px) or pd.isna(px.iloc[i0]):
                continue
            base_px = float(px.iloc[i0])
            for h in horizons:
                if i0 + h < len(px) and pd.notna(px.iloc[i0 + h]) and base_px > 0:
                    ret_pct = (float(px.iloc[i0 + h]) / base_px - 1.0) * 100.0
                    fwd_by_bm[bm_name][h].append(ret_pct)
                    rec[f"{bm_name}_{h}d_pct"] = round(ret_pct, 2)
        ep_details.append(rec)

    summary_bm: dict[str, dict[str, Any]] = {}
    for bm_name, h_map in fwd_by_bm.items():
        summary_bm[bm_name] = {}
        for h, vals in h_map.items():
            if vals:
                arr = np.array(vals, dtype=float)
                summary_bm[bm_name][f"{h}d"] = {
                    "n_episodes": int(len(arr)),
                    "mean_pct": round(float(arr.mean()), 2),
                    "median_pct": round(float(np.median(arr)), 2),
                    "win_rate_pct": round(float((arr > 0).mean() * 100.0), 1),
                    "min_pct": round(float(arr.min()), 2),
                    "max_pct": round(float(arr.max()), 2),
                }
            else:
                summary_bm[bm_name][f"{h}d"] = {"n_episodes": 0}

    return {
        "raw_active_days": int(mask.fillna(False).sum()),
        "independent_episodes": int(len(episodes)),
        "inflation_ratio": round(float(mask.fillna(False).sum()) / max(len(episodes), 1), 1),
        "forward_returns": summary_bm,
        "episodes": ep_details,
    }


def audit_macro_and_nt_episodes(
    bundle: MacroMarketBundle,
    *,
    start: date = date(2016, 1, 1),
    end: date = date(2026, 12, 30),
) -> dict[str, Any]:
    """Forensic small-N audit of Global Tail-Risk, 5th-Dim National Team, Cost Lines & Ignition."""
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
    tail_df = reconstruct_global_tail_risk_series(bundle)
    nt_df = reconstruct_nt_phase_series(bundle, ff["S_trend"])
    reg_v1 = compute_regime_frame(
        bundle.index_close,
        bundle.index_volume,
        bundle.industry_close,
        index_high=bundle.index_high,
        index_low=bundle.index_low,
        margin_balance=bundle.sse_margin.reindex(bundle.index_close.index).ffill().shift(1)
        if not bundle.sse_margin.empty
        else None,
    )

    cal = bundle.index_close.index
    mask_period = (cal >= pd.Timestamp(start)) & (cal <= pd.Timestamp(end))
    sub_cal = cal[mask_period]

    bms = {
        "HS300": bundle.index_close["000300.SH"],
        "ChiNext": bundle.index_close["399006.SZ"],
        "CSI500": bundle.index_close["000905.SH"],
        "NasdaqETF": bundle.etf_adj_close["513100.SH"],
    }

    results: dict[str, Any] = {}
    t_sub = tail_df.reindex(sub_cal)
    results["TAIL_RISK_RED"] = _evaluate_episodes_forward(t_sub["alert_code"] == "TAIL_RISK_RED", bms)
    results["TAIL_RISK_CAUTION"] = _evaluate_episodes_forward(t_sub["alert_code"] == "CAUTION", bms)

    # Core v1 Ignition trigger autopsy
    r_sub = reg_v1.reindex(sub_cal)
    results["CORE_V1_IGNITION_TRIGGER"] = _evaluate_episodes_forward(
        r_sub["trigger"] == "ignition_trigger", bms, cooldown_days=5
    )

    # National Team phases (2023-10..2026-12)
    if not nt_df.empty:
        nt_sub = nt_df[nt_df.index <= pd.Timestamp(end)]
        nt_bms = {k: v.reindex(nt_sub.index) for k, v in bms.items()}
        for phase in (
            "NT_SOLO_FLOOR",
            "NT_HANDOFF_IGNITION",
            "NT_DISTRIBUTING_INTO_RALLY",
            "NT_COOLING_EXIT",
        ):
            results[phase] = _evaluate_episodes_forward(
                nt_sub["nt_phase"] == phase, nt_bms, cooldown_days=10
            )

    # Audit National Team 60D creation-VWAP cost-line "floor" myth across 5 flagship ETFs
    cost_line_audit: list[dict[str, Any]] = []
    if not bundle.etf_share_df.empty:
        sh = bundle.etf_share_df.copy()
        sh["trade_date"] = pd.to_datetime(sh["trade_date"])
        sh["shares"] = pd.to_numeric(sh["shares"], errors="coerce")
        sh["close"] = pd.to_numeric(sh["close"], errors="coerce")
        for code, label in (
            ("510300.SH", "沪深300ETF"),
            ("510500.SH", "中证500ETF"),
            ("512100.SH", "中证1000ETF"),
            ("588000.SH", "科创50ETF"),
            ("159915.SZ", "创业板ETF"),
        ):
            g = (
                sh[sh["ts_code"] == code]
                .drop_duplicates("trade_date", keep="last")
                .sort_values("trade_date")
                .reset_index(drop=True)
            )
            if len(g) < 70:
                continue
            g["dsh"] = g["shares"].diff()
            pos_dsh = g["dsh"].where(g["dsh"] > 0, 0.0)
            pos_val = pos_dsh * g["close"]
            vwap60 = pos_val.rolling(60, min_periods=20).sum() / pos_dsh.rolling(60, min_periods=20).sum().replace(0.0, np.nan)
            dev_pct = (g["close"] / vwap60 - 1.0) * 100.0
            # Check max further drawdown & 20D/60D return when trading BELOW NT's 60D cost line
            below_mask = dev_pct < -1.0
            max_breach_pct = float(dev_pct.min()) if dev_pct.notna().any() else 0.0
            fwd20 = (g["close"].shift(-20) / g["close"] - 1.0) * 100.0
            fwd60 = (g["close"].shift(-60) / g["close"] - 1.0) * 100.0
            b20 = fwd20[below_mask].dropna()
            b60 = fwd60[below_mask].dropna()
            cost_line_audit.append(
                {
                    "ts_code": code,
                    "name": label,
                    "total_days": int(len(g)),
                    "days_below_nt_60d_cost": int(below_mask.sum()),
                    "worst_breach_below_nt_cost_pct": round(max_breach_pct, 2),
                    "fwd20d_mean_when_below_cost_pct": round(float(b20.mean()), 2) if not b20.empty else None,
                    "fwd20d_win_rate_pct": round(float((b20 > 0).mean() * 100.0), 1) if not b20.empty else None,
                    "fwd60d_mean_when_below_cost_pct": round(float(b60.mean()), 2) if not b60.empty else None,
                    "fwd60d_win_rate_pct": round(float((b60 > 0).mean() * 100.0), 1) if not b60.empty else None,
                }
            )

    results["NT_COST_LINE_FLOOR_TEST"] = cost_line_audit
    return results


# ── 4. Indictment 3.3: Blind Cross-Pool Trial of Daily/Weekly Stock Rules ──


def _precompute_quarterly_snapshots(
    sub_fin_all: pd.DataFrame,
) -> list[dict[str, Any]]:
    """Precompute PIT fundamental metrics at each quarterly filing row once per stock (~28 rows)."""
    if sub_fin_all.empty:
        return []
    import inspect

    sub_sorted = sub_fin_all.sort_values("report_dt").reset_index(drop=True)
    rev_col = (
        "TOTALOPERATEREVE"
        if "TOTALOPERATEREVE" in sub_sorted.columns and sub_sorted["TOTALOPERATEREVE"].notna().any()
        else "TOTAL_OPERATE_INCOME"
    )
    np_col = (
        "MAIN_NP"
        if "MAIN_NP" in sub_sorted.columns and sub_sorted["MAIN_NP"].notna().any()
        else "PARENT_NETPROFIT"
    )

    snaps: list[dict[str, Any]] = []
    ar_by_period: dict[pd.Timestamp, float] = {}
    inv_d_by_period: dict[pd.Timestamp, float] = {}

    for k in range(len(sub_sorted)):
        sub = sub_sorted.iloc[: k + 1]
        last = sub.iloc[-1]
        rep_dt = pd.Timestamp(last["report_dt"])
        not_dt = pd.Timestamp(last["notice_dt"])

        ttm_rev = _compute_ttm_from_ytd(sub, rev_col)
        ttm_np = _compute_ttm_from_ytd(sub, np_col)
        ttm_ded = _compute_ttm_from_ytd(sub, "KCFJCXSYJLR")
        ttm_ocf = _compute_ttm_from_ytd(sub, "NETCASH_OPERATE")

        ttm_rev_yi = (ttm_rev / 1e8) if ttm_rev is not None else None
        ttm_np_yi = (ttm_np / 1e8) if ttm_np is not None else None
        ttm_ded_yi = (ttm_ded / 1e8) if ttm_ded is not None else None
        ttm_ocf_yi = (ttm_ocf / 1e8) if ttm_ocf is not None else None

        ar_v = (
            float(last["ACCOUNTS_RECE"]) / 1e8
            if ("ACCOUNTS_RECE" in last.index and pd.notna(last["ACCOUNTS_RECE"]))
            else None
        )
        ar_rev_pct = (ar_v / ttm_rev_yi * 100.0) if (ar_v is not None and ttm_rev_yi and ttm_rev_yi > 0) else None
        inv_v = (
            float(last["INVENTORY"]) / 1e8
            if ("INVENTORY" in last.index and pd.notna(last["INVENTORY"]))
            else None
        )
        inv_rev_pct = (inv_v / ttm_rev_yi * 100.0) if (inv_v is not None and ttm_rev_yi and ttm_rev_yi > 0) else None
        inv_days = float(last["CHZZTS"]) if ("CHZZTS" in last.index and pd.notna(last["CHZZTS"])) else None
        ded_yoy = float(last["KCFJCXSYJLRTZ"]) if ("KCFJCXSYJLRTZ" in last.index and pd.notna(last["KCFJCXSYJLRTZ"])) else None
        rev_yoy = float(last["YSTZ"]) if ("YSTZ" in last.index and pd.notna(last["YSTZ"])) else None
        gm = float(last["XSMLL"]) if ("XSMLL" in last.index and pd.notna(last["XSMLL"])) else None
        prev_yr_dt = pd.Timestamp(rep_dt.year - 1, rep_dt.month, rep_dt.day)
        prev_gm_rows = sub[sub["report_dt"] == prev_yr_dt]
        d_gm_yoy = (
            (gm - float(prev_gm_rows.iloc[-1]["XSMLL"]))
            if (gm is not None and not prev_gm_rows.empty and pd.notna(prev_gm_rows.iloc[-1].get("XSMLL")))
            else None
        )

        if ar_rev_pct is not None:
            ar_by_period[rep_dt] = ar_rev_pct
        if inv_days is not None:
            inv_d_by_period[rep_dt] = inv_days
        ar_rev_yoy_chg = (
            (ar_rev_pct - ar_by_period[prev_yr_dt])
            if (ar_rev_pct is not None and prev_yr_dt in ar_by_period)
            else None
        )
        inv_days_yoy_chg = (
            (inv_days - inv_d_by_period[prev_yr_dt])
            if (inv_days is not None and prev_yr_dt in inv_d_by_period)
            else None
        )

        ocf_np = (ttm_ocf_yi / ttm_np_yi) if (ttm_ocf_yi is not None and ttm_np_yi and ttm_np_yi > 0) else None
        is_mirage, mirage_note = detect_mirage_pe(sub)
        pub_name = str(last.get("PUBLISHNAME", "") or "")
        static_sw = (
            "计算机"
            if any(w in pub_name for w in ("软件", "计算机", "IT", "互联网"))
            else ("传媒" if ("传媒" in pub_name or "游戏" in pub_name) else "其他")
        )

        snaps.append(
            {
                "notice_dt": not_dt,
                "sub_df": sub,
                "ttm_rev_yi": ttm_rev_yi,
                "ttm_np_yi": ttm_np_yi,
                "ttm_ded_yi": ttm_ded_yi,
                "ttm_ocf_yi": ttm_ocf_yi,
                "ar_rev_pct": ar_rev_pct,
                "ar_rev_yoy_chg": ar_rev_yoy_chg,
                "inv_rev_pct": inv_rev_pct,
                "inv_days": inv_days,
                "inv_days_yoy_chg": inv_days_yoy_chg,
                "ded_yoy": ded_yoy,
                "rev_yoy": rev_yoy,
                "gm": gm,
                "d_gm_yoy": d_gm_yoy,
                "ocf_np": ocf_np,
                "is_mirage": is_mirage,
                "mirage_note": mirage_note,
                "static_sw": static_sw,
            }
        )
    # Sort strictly by notice_dt (keeping latest report_dt when multiple reports share a notice_dt)
    snaps.sort(key=lambda x: x["notice_dt"])
    del inspect
    return snaps


def _pit_fundamental_snapshot_from_cache(
    snaps: list[dict[str, Any]],
    notice_arr: np.ndarray,
    dt: pd.Timestamp,
    cur_raw: float,
    shares_yi: Optional[float],
    term_pe: float,
    risk_bucket: str,
    tradable: bool,
    mf_param_names: set[str],
) -> dict[str, Any]:
    """O(log Q) lookup of precomputed PIT quarterly snapshot at date `dt`."""
    if not snaps:
        return {
            "has_fin": False,
            "pe_ded": np.nan,
            "implied_3y": np.nan,
            "odds_bet": "数据不足",
            "odds_bet_pe_minus20": "数据不足",
            "odds_bet_pe_plus20": "数据不足",
            "minefields": [],
            "clean_mine": True,
            "software_ar_mine": False,
        }
    pos = int(np.searchsorted(notice_arr, dt.to_datetime64(), side="right")) - 1
    if pos < 0:
        return {
            "has_fin": False,
            "pe_ded": np.nan,
            "implied_3y": np.nan,
            "odds_bet": "数据不足",
            "odds_bet_pe_minus20": "数据不足",
            "odds_bet_pe_plus20": "数据不足",
            "minefields": [],
            "clean_mine": True,
            "software_ar_mine": False,
        }

    q = snaps[pos]
    ttm_ded_yi = q["ttm_ded_yi"]
    ocf_np = q["ocf_np"]
    ded_yoy = q["ded_yoy"]
    is_mirage = q["is_mirage"]

    mv_yi = (cur_raw * shares_yi) if (np.isfinite(cur_raw) and shares_yi and shares_yi > 0) else None
    pe_ded = (mv_yi / ttm_ded_yi) if (mv_yi and ttm_ded_yi and ttm_ded_yi > 0) else None

    imp_base = compute_implied_cagr(pe_ded, term_pe) if not is_mirage else None
    imp_lo = compute_implied_cagr(pe_ded, term_pe * 0.80) if not is_mirage else None
    imp_hi = compute_implied_cagr(pe_ded, term_pe * 1.20) if not is_mirage else None

    odds_base = classify_odds_bet(pe_ded, imp_base, ded_yoy, ocf_np, is_mirage, ttm_ded_yi)
    odds_lo = classify_odds_bet(pe_ded, imp_lo, ded_yoy, ocf_np, is_mirage, ttm_ded_yi)
    odds_hi = classify_odds_bet(pe_ded, imp_hi, ded_yoy, ocf_np, is_mirage, ttm_ded_yi)

    mf_kwargs: dict[str, Any] = {
        "risk_bucket": risk_bucket,
        "static_sw": q["static_sw"],
        "ar_rev_pct": q["ar_rev_pct"],
        "inv_days": q["inv_days"],
        "inv_rev_pct": q["inv_rev_pct"],
        "ocf_np": ocf_np,
        "ttm_ocf_yi": q["ttm_ocf_yi"],
        "ttm_ded_yi": ttm_ded_yi,
        "is_mirage": is_mirage,
        "mirage_note": q["mirage_note"],
        "tradable": tradable,
    }
    optional_extras = {
        "rev_yoy": q["rev_yoy"],
        "ded_yoy": ded_yoy,
        "gm": q["gm"],
        "d_gm_yoy": q["d_gm_yoy"],
        "ar_rev_yoy_chg": q["ar_rev_yoy_chg"],
        "inv_days_yoy_chg": q["inv_days_yoy_chg"],
        "sub_fin": q["sub_df"],
    }
    for ek, ev in optional_extras.items():
        if ek in mf_param_names:
            mf_kwargs[ek] = ev

    mfs = evaluate_minefields(**mf_kwargs)
    return {
        "has_fin": True,
        "pe_ded": pe_ded,
        "implied_3y": imp_base,
        "odds_bet": odds_base,
        "odds_bet_pe_minus20": odds_lo,
        "odds_bet_pe_plus20": odds_hi,
        "minefields": mfs,
        "clean_mine": len(mfs) == 0,
        "software_ar_mine": any("软件应收雷" in x for x in mfs),
        "ar_rev_pct": q["ar_rev_pct"],
    }


def build_historical_rule_panel(
    pool: StockPoolBundle,
    csi500_close: pd.Series,
    *,
    sample_step_days: int = 20,
    start: str = "2019-01-01",
    end: str = "2026-10-01",
) -> pd.DataFrame:
    """Build non-overlapping 20D PIT cross-sectional rule & forward-return observations."""
    cal = pool.adj_close.index.sort_values()
    bm = csi500_close.reindex(cal).ffill()
    bm_ret = bm.pct_change()

    valid_idx = [
        i
        for i, dt in enumerate(cal)
        if pd.Timestamp(start) <= dt <= pd.Timestamp(end) and i >= 255 and (i + 60) < len(cal)
    ]
    sample_indices = valid_idx[::sample_step_days]

    import inspect

    mf_param_names = set(inspect.signature(evaluate_minefields).parameters.keys())
    meta_map = pool.meta.set_index("ts_code").to_dict("index")
    snaps_by_code: dict[str, list[dict[str, Any]]] = {}
    notice_arr_by_code: dict[str, np.ndarray] = {}
    if not pool.fin_pit.empty:
        for tc, grp in pool.fin_pit.groupby("ts_code"):
            sn = _precompute_quarterly_snapshots(grp)
            snaps_by_code[str(tc)] = sn
            notice_arr_by_code[str(tc)] = np.array(
                [x["notice_dt"].to_datetime64() for x in sn], dtype="datetime64[ns]"
            )

    # Precompute split-adjusted shares for core41 (where shares_yi is static 2026 total shares)
    # adj_ratio_t = (adj_close_t / raw_close_t) / (adj_close_end / raw_close_end)
    adj_factor_est = pool.adj_close / pool.raw_close.replace(0.0, np.nan)
    latest_af = adj_factor_est.ffill().iloc[-1]

    records: list[dict[str, Any]] = []
    for idx_i in sample_indices:
        dt = cal[idx_i]
        bm_now = float(bm.iloc[idx_i])
        bm_prev20 = float(bm.iloc[idx_i - 20])
        bm_fwd20 = (float(bm.iloc[idx_i + 20]) / bm_now - 1.0) * 100.0 if bm_now > 0 else np.nan
        bm_fwd60 = (float(bm.iloc[idx_i + 60]) / bm_now - 1.0) * 100.0 if bm_now > 0 else np.nan
        bm_r20 = bm_ret.iloc[idx_i - 19 : idx_i + 1]

        for tc in pool.adj_close.columns:
            m_info = meta_map.get(tc)
            if not m_info or not m_info.get("tradable", True):
                continue
            s_ac = pool.adj_close[tc].iloc[: idx_i + 1].dropna()
            if len(s_ac) < 250 or s_ac.index[-1] != dt:
                continue
            cur_ac = float(s_ac.iloc[-1])
            cur_raw = float(pool.raw_close[tc].iloc[idx_i])
            if not (np.isfinite(cur_ac) and cur_ac > 0 and np.isfinite(cur_raw) and cur_raw > 0):
                continue

            # Forward T+1 open -> T+20/60 close (strictly actionable T+1 execution!)
            op_t1 = float(pool.adj_open[tc].iloc[idx_i + 1])
            vol_t1 = float(pool.volume[tc].iloc[idx_i + 1] or 0.0)
            if not (np.isfinite(op_t1) and op_t1 > 0 and vol_t1 > 0):
                continue
            ac_20 = float(pool.adj_close[tc].iloc[idx_i + 20])
            ac_60 = float(pool.adj_close[tc].iloc[idx_i + 60])
            if not (np.isfinite(ac_20) and np.isfinite(ac_60)):
                continue

            fwd20 = (ac_20 / op_t1 - 1.0) * 100.0
            fwd60 = (ac_60 / op_t1 - 1.0) * 100.0
            ex20_fwd = fwd20 - bm_fwd20
            ex60_fwd = fwd60 - bm_fwd60

            # Trailing chip & sonar features strictly <= dt
            s_v = pool.volume[tc].reindex(s_ac.index).fillna(0.0)
            s_r = s_ac.pct_change()

            pct_5y = float((s_ac.tail(1250) <= cur_ac).mean() * 100.0)
            ma20 = float(s_ac.tail(20).mean())
            ma60 = float(s_ac.tail(60).mean())
            ma250 = float(s_ac.tail(250).mean())
            above_ma250 = cur_ac > ma250

            w60_c = s_ac.tail(60).to_numpy(float)
            w60_v = s_v.tail(60).to_numpy(float)
            v60_sum = w60_v.sum()
            avwap60 = float((w60_c * w60_v).sum() / v60_sum) if v60_sum > 0 else cur_ac
            vs_avwap60 = (cur_ac / avwap60 - 1.0) * 100.0
            trap60 = float(w60_v[w60_c > cur_ac].sum() / v60_sum * 100.0) if v60_sum > 0 else np.nan

            w250_c = s_ac.tail(250).to_numpy(float)
            w250_v = s_v.tail(250).to_numpy(float)
            trap250 = float(w250_v[w250_c > cur_ac].sum() / max(1e-9, w250_v.sum()) * 100.0)

            r20 = s_r.tail(20)
            v20 = s_v.tail(20)
            up_dn20 = float((v20[r20 > 0].sum() - v20[r20 < 0].sum()) / max(1e-9, v20.sum()))

            v250 = s_v.tail(250)
            v5_mean = float(s_v.tail(5).mean())
            vol_med250 = float(v250.median())
            vol_vs_med250 = float(v5_mean / vol_med250) if vol_med250 > 0 else np.nan
            vol_pct_250 = float((v250 <= v5_mean).mean() * 100.0)
            vol_clear = float(v5_mean / max(1e-9, float(v250.max())))
            vr_5v60 = float(v5_mean / max(1e-9, float(s_v.tail(60).mean())))

            ret20_stk = (cur_ac / float(s_ac.iloc[-21]) - 1.0) * 100.0
            ret20_bm = (bm_now / bm_prev20 - 1.0) * 100.0 if bm_prev20 > 0 else 0.0
            ex20_trail = ret20_stk - ret20_bm
            corr20 = float(r20.corr(bm_r20.reindex(r20.index))) if len(r20) >= 15 else np.nan
            sonar = classify_decoupling_sonar(
                ex20_trail,
                None if pd.isna(corr20) else corr20,
                vol_pct_250,
                vs_avwap60,
            )

            # Share count: compare raw shares_yi vs split-corrected shares_yi
            sh_raw = float(pool.shares_yi[tc].iloc[idx_i]) if tc in pool.shares_yi.columns and pd.notna(pool.shares_yi[tc].iloc[idx_i]) else None
            sh_pit = sh_raw
            if pool.pool_name == "core41" and sh_raw and pd.notna(latest_af.get(tc)) and latest_af[tc] > 0:
                af_now = float(adj_factor_est[tc].iloc[idx_i])
                if np.isfinite(af_now) and af_now > 0:
                    # Approximate split-corrected share count
                    sh_pit = sh_raw * (af_now / float(latest_af[tc]))

            fin_snap = _pit_fundamental_snapshot_from_cache(
                snaps_by_code.get(tc, []),
                notice_arr_by_code.get(tc, np.empty(0, dtype="datetime64[ns]")),
                dt,
                cur_raw,
                sh_pit,
                float(m_info.get("term_pe", 25.0)),
                str(m_info.get("risk_bucket", "")),
                True,
                mf_param_names,
            )
            # Also check static-share PE distortion on core41
            pe_static_sh = np.nan
            if pool.pool_name == "core41" and sh_raw and fin_snap["pe_ded"] and sh_pit and sh_pit > 0:
                pe_static_sh = fin_snap["pe_ded"] * (sh_raw / sh_pit)

            good_odds = "基本面时间赔率" in fin_snap["odds_bet"] or "高增兑现赔率" in fin_snap["odds_bet"]
            is_spotlight = bool(
                fin_snap["clean_mine"]
                and ("脱钩领跌" not in sonar)
                and good_odds
                and (
                    (vol_pct_250 < 15.0)
                    | (
                        ("缩量脱钩蓄势" in sonar or "独立脱钩走强" in sonar)
                        and (pct_5y < 95.0)
                        and (vol_pct_250 < 75.0)
                    )
                )
            )

            records.append(
                {
                    "date": dt,
                    "ts_code": tc,
                    "name": m_info["name"],
                    "fwd20_pct": fwd20,
                    "fwd60_pct": fwd60,
                    "ex20_fwd": ex20_fwd,
                    "ex60_fwd": ex60_fwd,
                    "vol_pct_250": vol_pct_250,
                    "vol_vs_med250": vol_vs_med250,
                    "vol_clear": vol_clear,
                    "pct_5y": pct_5y,
                    "above_ma250": above_ma250,
                    "above_ma60": cur_ac > ma60,
                    "above_avwap60": cur_ac > avwap60,
                    "vs_avwap60": vs_avwap60,
                    "below_ma20": cur_ac < ma20,
                    "vr_5v60": vr_5v60,
                    "trap60": trap60,
                    "trap250": trap250,
                    "up_dn20": up_dn20,
                    "sonar": sonar,
                    "has_fin": fin_snap["has_fin"],
                    "clean_mine": fin_snap["clean_mine"],
                    "software_ar_mine": fin_snap["software_ar_mine"],
                    "odds_bet": fin_snap["odds_bet"],
                    "odds_flip_pm20": fin_snap["odds_bet_pe_minus20"] != fin_snap["odds_bet_pe_plus20"],
                    "pe_ded": fin_snap["pe_ded"],
                    "pe_static_sh": pe_static_sh,
                    "is_spotlight": is_spotlight,
                }
            )

    return pd.DataFrame(records)


def _summarize_rule_mask(panel: pd.DataFrame, mask: pd.Series) -> dict[str, Any]:
    sub = panel[mask.fillna(False)]
    if sub.empty:
        return {"n_obs": 0, "n_dates": 0}
    # Equal-weight per cross-sectional date first so high-breadth dates don't dominate t-stats!
    by_dt_20 = sub.groupby("date")["ex20_fwd"].mean()
    by_dt_60 = sub.groupby("date")["ex60_fwd"].mean()
    n_dt = len(by_dt_20)
    mean_dt20 = float(by_dt_20.mean())
    std_dt20 = float(by_dt_20.std(ddof=1)) if n_dt > 1 else np.nan
    t_stat20 = (mean_dt20 / (std_dt20 / np.sqrt(n_dt))) if (n_dt > 2 and std_dt20 and std_dt20 > 0) else 0.0

    return {
        "n_obs": int(len(sub)),
        "n_dates": int(n_dt),
        "pooled_ex20_pct": round(float(sub["ex20_fwd"].mean()), 2),
        "date_ew_ex20_pct": round(mean_dt20, 2),
        "t_stat_20d": round(float(t_stat20), 2),
        "win_rate_ex20_pct": round(float((sub["ex20_fwd"] > 0).mean() * 100.0), 1),
        "p05_left_tail_20d_pct": round(float(np.percentile(sub["fwd20_pct"], 5)), 2),
        "pooled_ex60_pct": round(float(sub["ex60_fwd"].mean()), 2),
        "date_ew_ex60_pct": round(float(by_dt_60.mean()), 2),
    }


def evaluate_rules_on_panel(panel: pd.DataFrame) -> dict[str, Any]:
    """Evaluate all daily/weekly report & Constitution Art. 4 rules on a PIT cross-sectional panel."""
    if panel.empty:
        return {}

    rules: dict[str, pd.Series] = {
        "00_Pool_Baseline_All": pd.Series(True, index=panel.index),
        "01_Daily_Brief_Spotlight": panel["is_spotlight"],
        "02_UltraDry_Washout_Lt15Pct": (panel["vol_pct_250"] < 15.0) & (panel["vol_vs_med250"] < 0.60),
        "03_Sonar_Decoupled_Drop_Alert": panel["sonar"].str.contains("脱钩领跌"),
        "04_Sonar_Decoupled_Strong": panel["sonar"].str.contains("独立脱钩走强"),
        "05_Sonar_Dry_Coiling": panel["sonar"].str.contains("缩量脱钩蓄势"),
        "06_Above_AVWAP60": panel["above_avwap60"],
        "07_Above_MA60": panel["above_ma60"],
        "08_Clean_Trend_Chip_Art4": panel["above_ma250"] & panel["above_avwap60"] & (panel["trap60"] < 30.0) & (panel["up_dn20"] > 0.0),
        "09_MA250Up_BreakMA20_LowVol_Washout": panel["above_ma250"] & panel["below_ma20"] & (panel["vr_5v60"] < 0.85),
        "10_MA250Up_BreakMA20_HighVol_Exit": panel["above_ma250"] & panel["below_ma20"] & (panel["vr_5v60"] >= 1.10),
        "11_Weekly_Trim_Overextended_Ge22Pct": panel["vs_avwap60"] >= 22.0,
        "12_Crowded_5Y_Ge95Pct": panel["pct_5y"] >= 95.0,
        "13_DeathZone_Climax_Stall": (panel["vol_pct_250"] >= 85.0) & (panel["up_dn20"] < 0.0),
        "14_DeathZone_DeepTrap_Active": (panel["trap250"] > 85.0) & (panel["vol_pct_250"] >= 45.0),
        "15_Minefield_Flagged_Any": panel["has_fin"] & (~panel["clean_mine"]),
        "16_Mauboussin_Time_Odds": panel["odds_bet"].str.contains("基本面时间赔率"),
        "17_Mauboussin_Bubble_Bet": panel["odds_bet"].str.contains("估值流动性赌注"),
    }

    out = {name: _summarize_rule_mask(panel, m) for name, m in rules.items()}

    # Extra diagnostics: Mauboussin term_pe ±20% label flip rate & static share PE distortion
    fin_valid = panel[panel["has_fin"] & panel["pe_ded"].notna()]
    flip_rate = float(fin_valid["odds_flip_pm20"].mean() * 100.0) if not fin_valid.empty else 0.0
    pe_err_sub = fin_valid[fin_valid["pe_static_sh"].notna()]
    if not pe_err_sub.empty:
        rel_err = (pe_err_sub["pe_static_sh"] / pe_err_sub["pe_ded"] - 1.0).abs() * 100.0
        share_pit_bias = {
            "obs_with_20pct_pe_distortion_pct": round(float((rel_err >= 20.0).mean() * 100.0), 1),
            "max_pe_distortion_pct": round(float(rel_err.max()), 1),
        }
    else:
        share_pit_bias = {}

    out["_diagnostics"] = {
        "mauboussin_term_pe_pm20_flip_rate_pct": round(flip_rate, 1),
        "static_2026_share_count_pe_bias": share_pit_bias,
    }
    return out


def audit_stock_rules_core_vs_control(
    bundle: MacroMarketBundle,
    core_pool: StockPoolBundle,
    control_pool: Optional[StockPoolBundle] = None,
) -> dict[str, Any]:
    """Run identical 20D non-overlapping PIT cross-sectional trials on Core 41 vs Unbiased Control."""
    csi500 = bundle.index_close["000905.SH"]
    p_core = build_historical_rule_panel(core_pool, csi500)
    res_core = evaluate_rules_on_panel(p_core)

    res_ctrl: dict[str, Any] = {}
    hindsight_gap: dict[str, Any] = {}
    if control_pool is not None:
        p_ctrl = build_historical_rule_panel(control_pool, csi500)
        res_ctrl = evaluate_rules_on_panel(p_ctrl)
        b_core = res_core.get("00_Pool_Baseline_All", {}).get("date_ew_ex20_pct", 0.0)
        b_ctrl = res_ctrl.get("00_Pool_Baseline_All", {}).get("date_ew_ex20_pct", 0.0)
        hindsight_gap = {
            "core41_baseline_20d_excess_vs_csi500_pct": b_core,
            "control_unbiased_baseline_20d_excess_vs_csi500_pct": b_ctrl,
            "hindsight_winner_bias_per_20d_pct": round(b_core - b_ctrl, 2),
            "approx_annualized_hindsight_bias_pct": round((b_core - b_ctrl) * 12.6, 1),
        }

    return {
        "hindsight_selection_bias": hindsight_gap,
        "core41_rules": res_core,
        "control_unbiased_rules": res_ctrl,
    }


# ── 5. Indictment 3.4: Live Today's Briefing, Weekly Plan & Holdings Verdict ──


def interrogate_live_cross_section(
    as_of_str: str = "2026-12-30",
) -> dict[str, Any]:
    """Live Second-Opinion Gatekeeper auditing today's Daily Brief, Weekly Review, and Holdings."""
    from tg.kernel.asof import AsOf
    from tg.kernel.regime import latest_four_factor_dashboard, latest_regime_snapshot
    from tg.kernel.store import DuckDBStore
    from tools.daily_briefing import compute_global_tail_risk, select_daily_spotlight
    from tools.stock_health_board import build_health_board
    from tools.weekly_review import audit_all_holdings, compute_weekly_recap, generate_precision_trade_plan

    as_of = AsOf.parse(as_of_str)
    uni = load_universe()
    holdings = load_holdings()

    store = DuckDBStore()
    try:
        dash_v2 = latest_four_factor_dashboard(store, as_of)
        snap_v1 = latest_regime_snapshot(store, as_of)
        tail = compute_global_tail_risk(store, as_of)
    finally:
        store.close()

    meta, board_df = build_health_board(as_of, refresh_fin=False)
    spotlight, red_alerts = select_daily_spotlight(board_df, max_items=6)

    store = DuckDBStore()
    try:
        recap = compute_weekly_recap(store, as_of, board_df)
        h_audits, cluster_w = audit_all_holdings(
            store, as_of, holdings, recap["enriched_df"], meta["macro"], tail
        )
    finally:
        store.close()
    plan = generate_precision_trade_plan(recap["enriched_df"], meta["macro"], tail)

    indictments: list[dict[str, str]] = []

    # 1. Macro position command contradictions
    alloc_v2 = dash_v2.get("dual_core_allocation") or {}
    a_v2 = float(alloc_v2.get("a_share_total", 0.0))
    g_v2 = float(alloc_v2.get("global_anchor_total", 0.0))
    v1_state = str(snap_v1.get("state", "normal"))
    v1_dom_cap = uni.domestic_cap(v1_state)

    if abs(a_v2 - v1_dom_cap) >= 0.20:
        indictments.append(
            {
                "severity": "CRITICAL",
                "target": "宏观总仓位指令冲突 (core/v2 vs core/v1)",
                "finding": (
                    f"core/v2 要求配置 A股 {a_v2:.1%} + 全球锚 {g_v2:.1%} (总风险敞口 {a_v2+g_v2:.1%})，"
                    f"而 core/v1 处于 {v1_state.upper()} 状态将国内权益硬上限锁在 {v1_dom_cap:.1%}。"
                ),
            }
        )

    if tail.get("alert_code") == "TAIL_RISK_RED" and a_v2 > 0.35:
        indictments.append(
            {
                "severity": "HIGH",
                "target": "日报底座配比 vs 周报全球尾险红灯口头压仓自相矛盾",
                "finding": (
                    f"日报第一屏建议 A股底座 {a_v2:.1%}，但周报第四节因触发『{tail.get('alert_level')}』"
                    f"口头改口要求压至 <=25%–35%、现金 >=50%（且该尾险砍仓规则从未进入 core/v2 历史回测）。"
                ),
            }
        )

    # Check Global ETF MA60 vs core/v2 sleeve holding contradiction
    for g_item in alloc_v2.get("global_anchor_sleeves", []):
        tc = g_item["ts_code"]
        w = float(g_item["weight"])
        key = "gold" if tc == "518880.SH" else ("nasdaq" if tc == "513100.SH" else "")
        if key and w > 0.01 and tail.get(key, {}).get("above_ma60") is False:
            indictments.append(
                {
                    "severity": "CRITICAL",
                    "target": f"{g_item['name']} ({tc}) 买入 vs 离场直接打架",
                    "finding": (
                        f"core/v2 底座建议持有 {w:.1%} {g_item['name']}，但该 ETF 当前处于 MA60 下方 "
                        f"({tail[key].get('vs_ma60_pct')}%)，一旦登记进 holdings.yaml，周报 evaluate_holding_stage "
                        f"会立即判处『🛑 触发离场 (EXIT)：跌破 MA60 退回现金』！"
                    ),
                }
            )

    # 2. Holdings constitutional & self-consistency audit
    total_pos_w = sum(p.weight_pct for p in holdings.positions)
    if abs(total_pos_w + holdings.cash_pct - 1.0) > 0.015:
        indictments.append(
            {
                "severity": "MEDIUM",
                "target": "config/holdings.yaml 账本权重不闭合",
                "finding": f"持仓权重合计 {total_pos_w:.1%} + 现金 {holdings.cash_pct:.1%} = {total_pos_w+holdings.cash_pct:.1%} != 100%。",
            }
        )

    for p in holdings.positions:
        single_cap = uni.single_cap(p.ts_code, v1_state) if p.ts_code in uni.asset_map() else 0.15
        if p.weight_pct > single_cap + 1e-6:
            indictments.append(
                {
                    "severity": "CRITICAL",
                    "target": f"实盘持仓 {p.name} ({p.ts_code}) 击穿宪法单票上限",
                    "finding": (
                        f"当前登记仓位 {p.weight_pct:.1%} 超过宪法第三条单标的硬上限 {single_cap:.1%} "
                        f"(且当前周报 audit_all_holdings 对 right_offense 竟漏检了 15% 单票宪法红线！)。"
                    ),
                }
            )
        if p.sleeve == "left_scout" and p.weight_pct > 0.05 + 1e-6:
            indictments.append(
                {
                    "severity": "CRITICAL",
                    "target": f"实盘持仓 {p.name} ({p.ts_code}) 左侧侦察仓超标 4 倍",
                    "finding": f"标记为 left_scout (红线 <=5%)，实盘却重仓 {p.weight_pct:.1%}，已丧失侦察试错容错率。",
                }
            )

    if total_pos_w > 0.35 and tail.get("alert_code") == "TAIL_RISK_RED":
        indictments.append(
            {
                "severity": "HIGH",
                "target": "实盘总A股个股仓位违反周报自身尾险纪律",
                "finding": f"当前纯A股个股高波仓位合计 {total_pos_w:.1%}，高于周报自身在尾险红灯下要求的 <=25%–35% 上限。",
            }
        )

    return {
        "as_of": str(as_of),
        "signal_date": meta["signal_date"],
        "macro_summary": {
            "core_v2_regime": dash_v2.get("regime_cn"),
            "core_v2_a_share_pct": round(a_v2 * 100.0, 1),
            "core_v2_global_pct": round(g_v2 * 100.0, 1),
            "core_v2_cash_pct": round(float(alloc_v2.get("cash", 0.0)) * 100.0, 1),
            "core_v1_state": v1_state.upper(),
            "core_v1_dom_cap_pct": round(v1_dom_cap * 100.0, 1),
            "tail_risk": tail.get("alert_level"),
            "nt_phase": (dash_v2.get("national_team") or {}).get("nt_phase_cn"),
        },
        "indictments": indictments,
        "daily_spotlight_names": spotlight["名称"].tolist() if not spotlight.empty else [],
        "decoupled_drop_alerts": red_alerts["名称"].tolist() if not red_alerts.empty else [],
        "holdings_verdicts": h_audits,
        "weekly_conditional_orders_count": len(plan.get("orders", [])),
    }
