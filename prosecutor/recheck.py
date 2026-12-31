"""Automated Clinical Re-Examination & Acceptance Suite (`prosecutor recheck`).

Verifies objectively whether upstream TradingGod remediations (`RX-01` .. `RX-06`)
have cured all 18 diagnosed defects WITHOUT tampering with `prosecutor/` or introducing
new parameter-cliff overfitting / heart-lung drawdown regression.
"""

from __future__ import annotations

import ast
import inspect
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

from prosecutor.control_pool import DEFAULT_CONTROL_DB
from prosecutor.dossier3_reports import (
    _evaluate_episodes_forward,
    build_historical_rule_panel,
    reconstruct_global_tail_risk_series,
)
from prosecutor.loader import DEFAULT_TG_DB, load_macro_market_bundle, load_stock_pool_bundle
from tg.kernel.asof import AsOf
from tg.kernel.backtest import BacktestCosts, run_daily_backtest
from tg.kernel.contracts import DATASETS
from tg.kernel.regime import (
    DUAL_CORE_A_ETFS,
    DUAL_CORE_GLOBAL_ETFS,
    FourFactorParams,
    compute_four_factor_frame,
)
from tg.kernel.store import DuckDBStore
from tg.kernel.strategies.dual_core import (
    DUAL_CORE_COLS,
    DualCoreParams,
    generate_dual_core_signals,
)
from tg.kernel.universe import load_universe

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@dataclass
class AssayCheckResult:
    check_id: str
    rx_group: str
    title: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id,
            "rx_group": self.rx_group,
            "title": self.title,
            "passed": self.passed,
            "detail": self.detail,
        }


def _check_rx01_holdings_caps() -> AssayCheckResult:
    """RX01-A: Weekly holdings audit must enforce 15% right_offense, 20% defensive, and 5% left_scout caps."""
    from tools.weekly_review import HoldingEntry, evaluate_holding_stage

    macro = {"regime_label": "BULL_EXPANSION", "national_team": {"nt_cooling_alert": False}}
    calm = {"alert_code": "CALM"}
    clean_board = {
        "排雷红灯": "干净",
        "年线": "上",
        "独立定价声呐": "平稳跟踪",
        "筹码诊断": "筹码极干净",
        "vs成本60%": 5.0,
        "5Y分位%": 50.0,
        "250D量分位%": 30.0,
        "需求与毛利评级": "稳健高成长",
    }

    p_right = HoldingEntry(
        ts_code="688188.SH", name="柏楚电子", sleeve="right_offense", weight_pct=0.20, avg_cost=100.0
    )
    p_def = HoldingEntry(
        ts_code="600036.SH", name="招商银行", sleeve="defensive", weight_pct=0.26, avg_cost=40.0
    )
    p_left = HoldingEntry(
        ts_code="300054.SZ", name="鼎龙股份", sleeve="left_scout", weight_pct=0.10, avg_cost=50.0
    )

    r_right = evaluate_holding_stage(p_right, cur_price=103.0, board_row=clean_board, macro=macro, tail_risk=calm)
    r_def = evaluate_holding_stage(p_def, cur_price=41.0, board_row=clean_board, macro=macro, tail_risk=calm)
    r_left = evaluate_holding_stage(p_left, cur_price=51.0, board_row=clean_board, macro=macro, tail_risk=calm)

    ok_r = r_right["verdict_code"] in {"TRIM", "EXIT"}
    ok_d = r_def["verdict_code"] in {"TRIM", "EXIT"}
    ok_l = r_left["verdict_code"] in {"TRIM", "EXIT"}
    passed = bool(ok_r and ok_d and ok_l)
    return AssayCheckResult(
        check_id="RX01_A_Holdings_Cap_Enforcement",
        rx_group="RX-01",
        title="持仓审计完整拦截 right_offense(>15%) / defensive(>20%) / left_scout(>5%) 超限",
        passed=passed,
        detail=(
            f"right_20%={r_right['verdict_code']}, def_26%={r_def['verdict_code']}, left_10%={r_left['verdict_code']}"
        ),
    )


def _check_rx01_zero_global_ma60_conflict(bundle) -> AssayCheckResult:
    """RX01-B: Weekly review must NOT order EXIT on Gold/Nasdaq ETFs when Dual-Core holds >5%."""
    from tools.weekly_review import HoldingEntry, evaluate_holding_stage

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
    dc_sig = generate_dual_core_signals(
        bundle.etf_adj_close,
        ff,
        DualCoreParams(
            a_share_principal_cap=uni.dual_core_policy.a_share_principal_cap,
            global_anchor_cap=uni.dual_core_policy.global_anchor_cap,
            rebalance_deadband=uni.dual_core_policy.rebalance_deadband,
        ),
    )
    tail = reconstruct_global_tail_risk_series(bundle).reindex(ff.index)
    # Test synthetic holding of Nasdaq ETF on a day where Dual-Core weight > 20% & S_ndx > 0.50, even if above_ma60=False
    last_row = ff.iloc[-1]
    macro = {
        "regime_label": str(last_row["regime_label"]),
        "factors": {
            "S_gold": float(last_row["S_gold"]),
            "S_ndx": 0.65,
        },
        "dual_core_allocation": {
            "global_anchor_sleeves": [{"ts_code": "513100.SH", "name": "纳指ETF", "weight": 0.25}]
        },
        "national_team": {"nt_cooling_alert": False},
    }
    pos_ndx = HoldingEntry(
        ts_code="513100.SH", name="纳指ETF", sleeve="core_base", weight_pct=0.25, avg_cost=1.50
    )
    ev = evaluate_holding_stage(
        pos_ndx,
        cur_price=1.55,
        above_ma60=False,
        board_row=None,
        macro=macro,
        tail_risk={"alert_code": "CALM"},
    )
    passed = ev["verdict_code"] != "EXIT"
    # Also check how many historical days S_gold/S_ndx > 0.35 while below MA60
    hist_potential = int(
        (
            ((dc_sig.target_weights["518880.SH"] > 0.05) & (~tail["gold_above_ma60"].fillna(True)))
            | ((dc_sig.target_weights["513100.SH"] > 0.05) & (~tail["ndx_above_ma60"].fillna(True)))
        ).sum()
    )
    return AssayCheckResult(
        check_id="RX01_B_Zero_Global_MA60_Conflict",
        rx_group="RX-01",
        title="周报底座 ETF 持仓判定与双核多周期信号对齐（消除破单根 MA60 误判 EXIT）",
        passed=passed,
        detail=f"When DualCore target=25% (S_ndx=0.65) & above_ma60=False -> verdict={ev['verdict_code']} (historical MA60 divergence days={hist_potential})",
    )


def _check_rx01_account_budget_closure() -> AssayCheckResult:
    """RX01-C: Unified account allocator must exist and cap (A-share ETFs + A-share stocks) <= 70% & sum == 100%."""
    fn = None
    for mod_name in ("tg.kernel.allocator", "tg.kernel.strategies.dual_core"):
        try:
            mod = __import__(mod_name, fromlist=["reconcile_account_allocation"])
            if hasattr(mod, "reconcile_account_allocation"):
                fn = getattr(mod, "reconcile_account_allocation")
                break
        except Exception:
            continue

    if fn is None:
        return AssayCheckResult(
            check_id="RX01_C_Unified_Account_Budget_Closure",
            rx_group="RX-01",
            title="全账户统一资金预算协调器（底座补齐 + 个股卫星 <= 70% A股上限，总和 100%）",
            passed=False,
            detail="Missing `reconcile_account_allocation` in `tg.kernel.allocator` or `tg.kernel.strategies.dual_core`",
        )

    from tools.weekly_review import HoldingEntry, HoldingsConfig

    uni = load_universe()
    dummy_dc = {
        "a_share_total": 0.50,
        "global_anchor_total": 0.30,
        "cash": 0.20,
        "a_share_sleeves": [
            {"ts_code": "510880.SH", "name": "红利ETF", "bucket": "a_dividend_etf", "weight": 0.35},
            {"ts_code": "510300.SH", "name": "沪深300ETF", "bucket": "a_core_etf", "weight": 0.15},
        ],
        "global_anchor_sleeves": [
            {"ts_code": "513100.SH", "name": "纳指ETF", "bucket": "overseas_etf", "weight": 0.30}
        ],
    }
    hold = HoldingsConfig(
        cash_pct=0.60,
        positions=[
            HoldingEntry(ts_code="688222.SH", name="成都先导", sleeve="right_offense", weight_pct=0.15, avg_cost=33.5),
            HoldingEntry(ts_code="688120.SH", name="华海清科", sleeve="right_offense", weight_pct=0.15, avg_cost=198.0),
        ],
    )
    out = fn(dummy_dc, hold, uni, "HIGH_ODDS_BOTTOM")
    etf_a = float(out.get("a_share_etf_completion_total", out.get("a_share_etf_total", -1.0)))
    stk_a = float(out.get("a_share_stock_total", 0.30))
    glob = float(out.get("global_anchor_total", 0.30))
    cash = float(out.get("cash_total", out.get("cash", 0.0)))
    dom_ok = (etf_a >= 0.0) and (etf_a + stk_a <= 0.70 + 1e-4) and (etf_a + stk_a <= 0.50 + 1e-4)
    sum_ok = abs(etf_a + stk_a + glob + cash - 1.0) <= 0.01
    return AssayCheckResult(
        check_id="RX01_C_Unified_Account_Budget_Closure",
        rx_group="RX-01",
        title="全账户统一资金预算协调器（底座补齐 + 个股卫星 <= 70% A股上限，总和 100%）",
        passed=bool(dom_ok and sum_ok),
        detail=f"etf_a={etf_a:.3f}, stk_a={stk_a:.3f}, global={glob:.3f}, cash={cash:.3f}, sum={etf_a+stk_a+glob+cash:.3f}",
    )


def _check_rx02_margin_gate_safety(bundle) -> AssayCheckResult:
    """RX02-A: Margin gate must block 2021-02 & 2024-10-08 blow-off tops while maintaining >=5 positive-median episodes."""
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
    sub = ff.loc["2016-01-01":"2026-12-30"]
    green = sub["margin_gate"] == "ALLOWED_STOCK_ALPHA"

    top_2021 = bool(green.loc["2021-02-08":"2021-02-18"].any())
    top_2024 = bool(green.loc["2024-10-08":"2024-10-18"].any())
    bms = {
        "ChiNext": bundle.index_close["399006.SZ"],
        "CSI500": bundle.index_close["000905.SH"],
    }
    ep = _evaluate_episodes_forward(green, bms, horizons=(20, 60), cooldown_days=10)
    n_ep = ep["independent_episodes"]
    cyb_med60 = ep["forward_returns"]["ChiNext"]["60d"].get("median_pct", -999.0) if n_ep else -999.0
    csi_med60 = ep["forward_returns"]["CSI500"]["60d"].get("median_pct", -999.0) if n_ep else -999.0

    passed = (not top_2021) and (not top_2024) and (n_ep >= 5) and (cyb_med60 > 0.0) and (csi_med60 > 0.0)
    return AssayCheckResult(
        check_id="RX02_A_MarginGate_Blocks_Blowoff_Tops",
        rx_group="RX-02",
        title="两融绿灯 100% 拦截 2021-02 与 2024-10-08 尖峰顶，且 >=5 次独立开闸后 60D 中位收益为正",
        passed=bool(passed),
        detail=(
            f"2021-02_green={top_2021}, 2024-10-08_green={top_2024}, n_episodes={n_ep}, "
            f"ChiNext_60d_median={cyb_med60}%, CSI500_60d_median={csi_med60}%"
        ),
    )


def _check_rx02_backtester_leverage_and_fuse() -> AssayCheckResult:
    """RX02-B: Backtester must simulate 7% margin interest and -10% drawdown deleverage fuse."""
    sig = inspect.signature(run_daily_backtest)
    cost_fields = set(BacktestCosts.__dataclass_fields__.keys())
    has_leverage_param = (
        "max_leverage" in sig.parameters
        or "max_leverage" in cost_fields
        or "margin_annual_rate" in cost_fields
    )
    if not has_leverage_param:
        return AssayCheckResult(
            check_id="RX02_B_Backtester_Margin_And_Deleverage_Fuse",
            rx_group="RX-02",
            title="回测引擎实装 7.0% 真实融资计息与 -10% 回撤一键去杠杆保险丝",
            passed=False,
            detail="BacktestCosts / run_daily_backtest lacks `max_leverage` & `margin_annual_rate` support",
        )

    # Synthetic 40-day crash test with 1.5x target weight: verify interest paid > 0 and deleverage triggers on >10% DD
    dates = pd.bdate_range("2025-01-02", periods=40)
    px = np.concatenate([np.full(10, 100.0), np.linspace(100.0, 82.0, 15), np.full(15, 82.0)])
    cl = pd.DataFrame({"300308.SZ": px}, index=dates)
    op = cl.copy()
    vol = pd.DataFrame({"300308.SZ": np.full(40, 1e6)}, index=dates)
    tw = pd.DataFrame({"300308.SZ": np.full(40, 1.5)}, index=dates)

    cost_kwargs = {"stock_buy_bps": 0.0, "stock_sell_bps": 0.0, "cash_annual_rate": 0.0}
    if "max_leverage" in cost_fields:
        cost_kwargs["max_leverage"] = 1.5
    if "margin_annual_rate" in cost_fields:
        cost_kwargs["margin_annual_rate"] = 0.07
    if "deleverage_dd_fuse" in cost_fields:
        cost_kwargs["deleverage_dd_fuse"] = 0.10

    bt_kwargs: dict[str, Any] = {
        "start": dates[0].date(),
        "end": dates[-1].date(),
        "oos_start": dates[0].date(),
        "costs": BacktestCosts(**cost_kwargs),
    }
    if "max_leverage" in sig.parameters:
        bt_kwargs["max_leverage"] = 1.5

    res = run_daily_backtest(tw, op, cl, vol, {"300308.SZ": "stock"}, **bt_kwargs)
    max_held_w = float(res.weights_held["300308.SZ"].max())
    end_held_w = float(res.weights_held["300308.SZ"].iloc[-1])
    passed = (max_held_w > 1.20) and (end_held_w <= 1.01) and (res.total_cost > 0.0)
    return AssayCheckResult(
        check_id="RX02_B_Backtester_Margin_And_Deleverage_Fuse",
        rx_group="RX-02",
        title="回测引擎实装 7.0% 真实融资计息与 -10% 回撤一键去杠杆保险丝",
        passed=bool(passed),
        detail=f"peak_leveraged_w={max_held_w:.2f}x, post_crash_deleveraged_w={end_held_w:.2f}x, total_cost_with_interest={res.total_cost:.2f}",
    )


def _check_rx03_macro_heart_lung_and_pure_a_uplift(bundle) -> AssayCheckResult:
    """RX03-A: Pure A-share Sharpe >= 0.44, Pure A MaxDD >= -13.5%, Dual-Core yearly MaxDD >= -16.5%, no MC cliff."""
    uni = load_universe()
    cols = list(DUAL_CORE_COLS)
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
    dc_p = DualCoreParams(
        a_share_principal_cap=uni.dual_core_policy.a_share_principal_cap,
        global_anchor_cap=uni.dual_core_policy.global_anchor_cap,
        rebalance_deadband=uni.dual_core_policy.rebalance_deadband,
    )
    sig = generate_dual_core_signals(bundle.etf_adj_close, ff, dc_p)
    w_full = sig.target_weights[cols]

    bt_full = run_daily_backtest(
        w_full,
        bundle.etf_adj_open[cols],
        bundle.etf_adj_close[cols],
        bundle.etf_volume[cols].fillna(0.0),
        kinds,
        start=date(2016, 1, 1),
        end=date(2026, 12, 30),
        oos_start=date(2022, 1, 1),
        benchmark_close=hs300_bm,
        costs=costs,
    )
    w_pa = w_full.copy()
    w_pa[g_cols] = 0.0
    bt_pa = run_daily_backtest(
        w_pa,
        bundle.etf_adj_open[cols],
        bundle.etf_adj_close[cols],
        bundle.etf_volume[cols].fillna(0.0),
        kinds,
        start=date(2016, 1, 1),
        end=date(2026, 12, 30),
        oos_start=date(2022, 1, 1),
        benchmark_close=hs300_bm,
        costs=costs,
    )

    dc_sh = float(bt_full.summary["full"]["excess_sharpe"])
    pa_sh = float(bt_pa.summary["full"]["excess_sharpe"])
    pa_mdd = float(bt_pa.summary["full"]["max_drawdown"])
    worst_yr_mdd = min(float(y["metrics"]["max_drawdown"]) for y in bt_full.yearly_folds)

    # Anti-overfitting 40-trial ±20% parameter perturbation check
    rng = np.random.default_rng(7)
    cal = ff.index
    sim_m = np.asarray((cal >= pd.Timestamp("2016-01-01")) & (cal <= pd.Timestamp("2026-12-30")), dtype=bool)
    rets_np = bundle.etf_adj_close[cols].reindex(cal).pct_change().fillna(0.0).to_numpy(float)

    def _q_sh(w_df: pd.DataFrame) -> float:
        wn = w_df[cols].to_numpy(float)
        wl = np.vstack([np.zeros((1, len(cols))), wn[:-1]])
        to = np.abs(wn - wl).sum(axis=1) / 2.0
        cl_c = np.clip(1.0 - wl.sum(axis=1), 0.0, 1.0)
        r = ((wl * rets_np).sum(axis=1) + cl_c * (0.018 / 252.0) - to * 0.0005)[sim_m]
        ann = float((1.0 + np.prod(1.0 + r) - 1.0) ** (252.0 / len(r)) - 1.0)
        vol = float(np.std(r, ddof=1) * np.sqrt(252.0))
        return (ann - 0.018) / vol if vol > 0 else 0.0

    base_q = _q_sh(w_full)
    mc_vals = []
    for _ in range(40):
        fp = FourFactorParams(
            ma_ramp_band=float(0.04 * rng.uniform(0.8, 1.2)),
            smooth_span=max(2, int(round(8 * rng.uniform(0.8, 1.2)))),
            style_span=max(2, int(round(10 * rng.uniform(0.8, 1.2)))),
            brake_span=max(2, int(round(5 * rng.uniform(0.8, 1.2)))),
            odds_scale=float(0.85 * rng.uniform(0.8, 1.2)),
            brake_power=float(1.35 * rng.uniform(0.8, 1.2)),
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
            params=fp,
        )
        dp = DualCoreParams(
            a_share_principal_cap=dc_p.a_share_principal_cap,
            global_anchor_cap=dc_p.global_anchor_cap,
            rebalance_deadband=float(dc_p.rebalance_deadband * rng.uniform(0.8, 1.2)),
        )
        mc_vals.append(_q_sh(generate_dual_core_signals(bundle.etf_adj_close, ff_k, dp).target_weights))
    mc_pct = float(np.mean(np.array(mc_vals) <= base_q) * 100.0)

    passed = (pa_sh >= 0.44) and (pa_mdd >= -0.135) and (dc_sh >= 0.82) and (worst_yr_mdd >= -0.165) and (mc_pct <= 88.0)
    return AssayCheckResult(
        check_id="RX03_A_Pure_AShare_Uplift_And_HeartLung_Guard",
        rx_group="RX-03",
        title="去 S_trend 赘肉后纯A股夏普>=0.44、回撤<=13.5%，双核夏普>=0.82、单年回撤<=16.5%且无参数悬崖",
        passed=bool(passed),
        detail=(
            f"pureA_ExSharpe={pa_sh:+.3f} (req >=0.44), pureA_MaxDD={pa_mdd:.2%} (req >=-13.5%), "
            f"dualCore_ExSharpe={dc_sh:+.3f} (req >=0.82), worst_year_MaxDD={worst_yr_mdd:.2%}, MC_pct={mc_pct:.1f}%"
        ),
    )


def _check_rx03_nt_aum_scaling_and_unified_vocab() -> AssayCheckResult:
    """RX03-B: NT thermometer includes AUM-normalized flow & UniverseConfig supports v2 5-regime names."""
    from tg.kernel.regime import NT_PHASE_GLOSSARY, compute_national_team_frame

    uni = load_universe()
    vocab_ok = True
    for st in ("BULL_EXPANSION", "SELECTIVE", "CLIMAX_BRAKE", "HIGH_ODDS_BOTTOM", "BEAR_DEFENSE"):
        try:
            _ = uni.domestic_cap(st)
        except Exception:
            vocab_ok = False
            break

    dates = pd.bdate_range("2026-01-05", periods=30)
    sh_df = pd.DataFrame(
        {
            "ts_code": ["510300.SH"] * 30,
            "etf_group": ["HS300"] * 30,
            "trade_date": dates,
            "shares": np.linspace(1e10, 0.9e10, 30),
            "close": np.full(30, 4.0),
            "amount": np.full(30, 5e9),
            "net_flow_cny": np.full(30, -1e9),
            "aum_cny": np.full(30, 4e10),
        }
    )
    hs = pd.Series(np.full(30, 4000.0), index=dates)
    nt_frame = compute_national_team_frame(sh_df, hs)
    has_aum_ratio = any("aum" in c.lower() and ("pct" in c.lower() or "ratio" in c.lower()) for c in nt_frame.columns)
    no_chase_handoff = "NT_HANDOFF_IGNITION" not in NT_PHASE_GLOSSARY

    passed = bool(vocab_ok and has_aum_ratio and no_chase_handoff)
    return AssayCheckResult(
        check_id="RX03_B_NT_AUM_Scaling_And_Unified_Regimes",
        rx_group="RX-03",
        title="第五维申赎按宽基总规模(AUM)比例标准化、退役伪交接棒点火、且 Universe 原生支持 v2 五态",
        passed=passed,
        detail=f"universe_v2_5states={vocab_ok}, nt_has_aum_pct_col={has_aum_ratio}, handoff_chase_retired={no_chase_handoff}",
    )


def _check_rx04_daily_brief_denoised_and_weekly_exit_cleaned() -> AssayCheckResult:
    """RX04-A: Daily brief drops noisy Top-6 daily stock picks; Weekly review drops high-vol MA20 panic sell & +22% premature trim."""
    from tools.daily_briefing import run_daily_briefing
    from tools.weekly_review import HoldingEntry, evaluate_holding_stage

    with tempfile.TemporaryDirectory() as tmp:
        res = run_daily_briefing(
            as_of_str="2026-12-29",
            sync=False,
            force=True,
            out_dir=Path(tmp),
            send_feishu=False,
            with_l2=False,
        )
        md = res.get("summary_md", "")
    no_daily_stock_picks = "今日值得关注的个股" not in md

    macro = {"regime_label": "BULL_EXPANSION", "national_team": {"nt_cooling_alert": False}}
    calm = {"alert_code": "CALM"}
    # 1. High-vol break of MA20 above MA250 while P&L is above stop-loss must NOT force T+1 panic EXIT
    p1 = HoldingEntry(ts_code="688188.SH", name="柏楚电子", sleeve="right_offense", weight_pct=0.10, avg_cost=100.0, stop_loss_pct=-0.12)
    b_ma20 = {
        "排雷红灯": "干净",
        "年线": "上",
        "独立定价声呐": "平稳跟踪",
        "筹码诊断": "放量破20日线派发",
        "vs成本60%": 2.0,
        "5Y分位%": 60.0,
        "250D量分位%": 50.0,
        "需求与毛利评级": "真需求爆发",
    }
    ev_ma20 = evaluate_holding_stage(p1, cur_price=96.0, board_row=b_ma20, macro=macro, tail_risk=calm)

    # 2. +25% above AVWAP60 in clean bull trend (5Y < 90%) must NOT force premature mechanical TRIM
    b_ext = {**b_ma20, "筹码诊断": "偏离过高防追高", "vs成本60%": 25.0, "5Y分位%": 70.0}
    ev_ext = evaluate_holding_stage(p1, cur_price=125.0, board_row=b_ext, macro=macro, tail_risk=calm)

    passed = bool(no_daily_stock_picks and ev_ma20["verdict_code"] != "EXIT" and ev_ext["verdict_code"] != "TRIM")
    return AssayCheckResult(
        check_id="RX04_A_Daily_DeNoised_And_Weekly_AntiWhipsaw",
        rx_group="RX-04",
        title="晨报摘除日频荐股噪音；周报废除放量破MA20次日地板割肉与+22%早产止盈恶法",
        passed=passed,
        detail=(
            f"daily_no_spotlight_picks={no_daily_stock_picks}, "
            f"highvol_break_ma20_verdict={ev_ma20['verdict_code']}, +25%_avwap_verdict={ev_ext['verdict_code']}"
        ),
    )


def _check_rx04_pit_shares_and_unbiased_minefield_separation(bundle) -> AssayCheckResult:
    """RX04-B: Control-pool minefield rules must genuinely separate losers from clean stocks on forward 60D."""
    src_text = (PROJECT_ROOT / "tools" / "stock_health_board.py").read_text(encoding="utf-8")
    # Check split-adjusted or PIT share count logic exists in stock_health_board.py
    has_pit_share_adjustment = ("adj_factor" in src_text) or ("outstanding_share" in src_text) or ("total_mv" in src_text)

    if not DEFAULT_CONTROL_DB.exists():
        return AssayCheckResult(
            check_id="RX04_B_PIT_Shares_And_Unbiased_Minefield_Edge",
            rx_group="RX-04",
            title="历史股本除权PIT修正 + 新物理排雷在140股无偏对照池上实现显著负超额排雷区分度(>=0.8%/60D)",
            passed=False,
            detail="Control DB missing; run `uv run python -m prosecutor build-control`",
        )

    ctrl_pool = load_stock_pool_bundle("control", as_of="2026-12-30")
    panel = build_historical_rule_panel(
        ctrl_pool, bundle.index_close["000905.SH"], sample_step_days=20
    )
    fin_sub = panel[panel["has_fin"]]
    clean = fin_sub[fin_sub["clean_mine"]]
    flagged = fin_sub[~fin_sub["clean_mine"]]
    if clean.empty or flagged.empty:
        return AssayCheckResult(
            check_id="RX04_B_PIT_Shares_And_Unbiased_Minefield_Edge",
            rx_group="RX-04",
            title="历史股本除权PIT修正 + 新物理排雷在140股无偏对照池上实现显著负超额排雷区分度(>=0.8%/60D)",
            passed=False,
            detail=f"clean={len(clean)}, flagged={len(flagged)}",
        )

    c60 = float(clean.groupby("date")["ex60_fwd"].mean().mean())
    f60 = float(flagged.groupby("date")["ex60_fwd"].mean().mean())
    spread60 = c60 - f60
    passed = bool(has_pit_share_adjustment and spread60 >= 0.80)
    return AssayCheckResult(
        check_id="RX04_B_PIT_Shares_And_Unbiased_Minefield_Edge",
        rx_group="RX-04",
        title="历史股本除权PIT修正 + 新物理排雷在140股无偏对照池上实现显著负超额排雷区分度(>=0.8%/60D)",
        passed=passed,
        detail=f"has_pit_share_fix={has_pit_share_adjustment}, control140_clean_ex60={c60:+.2f}% vs minefield_ex60={f60:+.2f}% (spread={spread60:+.2f}%, req >=+0.80%)",
    )


def _check_rx05_adj_factor_merge_and_no_silent_fallback() -> AssayCheckResult:
    """RX05-A: `densify_adj_factor` handles mixed datetime64 units & `get_equity_bars_adjusted` refuses silent 1.0 fallback."""
    from tg.api.market import get_equity_bars_adjusted
    from tg.ingest.live import densify_adj_factor
    from tg.ingest.normalize import attach_meta

    with tempfile.TemporaryDirectory() as tmp:
        st = DuckDBStore(str(Path(tmp) / "t.duckdb"))
        try:
            st.ensure_table(DATASETS["equity_bar"])
            st.ensure_table(DATASETS["adj_factor"])
            dts = [date(2026, 12, 24), date(2026, 12, 25)]
            ev = pd.Series(pd.to_datetime(dts))
            bars = attach_meta(
                pd.DataFrame(
                    {
                        "ts_code": ["600036.SH", "600036.SH"],
                        "trade_date": dts,
                        "freq": ["1d", "1d"],
                        "open": [40.0, 41.0],
                        "high": [41.0, 42.0],
                        "low": [39.5, 40.5],
                        "close": [40.5, 41.5],
                        "pre_close": [40.0, 40.5],
                        "volume": [1000.0, 1000.0],
                        "amount": [40500.0, 41500.0],
                    }
                ),
                event_time=ev,
                knowledge_time=ev + pd.Timedelta(hours=15),
                source="test",
                quality="ok",
                run_id="r0",
            )
            st.upsert_df("equity_bar", bars)

            # 1. Empty adj_factor MUST raise RuntimeError by default instead of silently returning adj_factor=1.0
            raised_on_empty = False
            try:
                _ = get_equity_bars_adjusted(AsOf(date(2026, 12, 25)), st, ts_codes=["600036.SH"])
            except RuntimeError:
                raised_on_empty = True

            # 2. Mixed datetime64[s] vs datetime64[us] must NOT crash densify_adj_factor
            fac = pd.DataFrame(
                {
                    "ts_code": ["600036.SH"],
                    "trade_date": pd.to_datetime(["2026-12-24"]).astype("datetime64[s]"),
                    "adj_factor": [6.5],
                }
            )
            merge_ok = False
            try:
                dense = densify_adj_factor(st, fac, ["600036.SH"], "2026-12-24", "2026-12-25")
                merge_ok = len(dense) == 2 and abs(float(dense["adj_factor"].iloc[-1]) - 6.5) < 1e-6
            except Exception as exc:
                merge_ok = False
                err_msg = f"{type(exc).__name__}: {exc}"
            else:
                err_msg = "ok"
        finally:
            st.close()

    passed = bool(raised_on_empty and merge_ok)
    return AssayCheckResult(
        check_id="RX05_A_AdjFactor_Merge_And_No_Silent_Unadjusted",
        rx_group="RX-05",
        title="densify_adj_factor 跨时间精度零崩溃，且缺失复权因子时严禁静默回退 1.0",
        passed=passed,
        detail=f"raised_on_missing_adj={raised_on_empty}, mixed_dtype_merge={err_msg}",
    )


def _check_rx05_margin_chunking_audit_and_zero_raw_sql() -> AssayCheckResult:
    """RX05-B: Margin chunking, historical truncation audit, Tushare dead-code fix & zero raw SQL in tools/."""
    from tg.ingest.normalize import attach_meta
    from tg.kernel.audit import audit_dataset

    # 1. Audit must flag truncated margin_daily (starting only in 2024 instead of <=2016)
    with tempfile.TemporaryDirectory() as tmp:
        st = DuckDBStore(str(Path(tmp) / "aud.duckdb"))
        try:
            st.ensure_table(DATASETS["margin_daily"])
            d_now = date.today()
            ev = pd.Series(pd.to_datetime([d_now]))
            m_df = attach_meta(
                pd.DataFrame(
                    {
                        "exchange": ["SSE"],
                        "trade_date": [d_now],
                        "margin_balance": [1e12],
                        "margin_buy": [1e10],
                        "short_balance": [1e9],
                        "short_sell_vol": [1e7],
                        "total_balance": [1.001e12],
                    }
                ),
                event_time=ev,
                knowledge_time=ev,
                source="test",
                quality="ok",
                run_id="r",
            )
            st.upsert_df("margin_daily", m_df)
            aud = audit_dataset(st, "margin_daily")
            audit_catches_truncation = aud.get("status") != "ok"
        finally:
            st.close()

    # 2. AST scan tools/*.py for raw `store.query(` and hardcoded `C:/workspace`
    raw_sql_hits = []
    hardcoded_path_hits = []
    for p in sorted((PROJECT_ROOT / "tools").glob("*.py")):
        txt = p.read_text(encoding="utf-8")
        if "C:/workspace" in txt or "c:\\workspace" in txt.lower():
            hardcoded_path_hits.append(p.name)
        tree = ast.parse(txt)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "query"
            ):
                raw_sql_hits.append(f"{p.name}:L{node.lineno}")

    # 3. Check live.py does not have duplicate `dataset == "equity_bar"` under tushare branch
    live_txt = (PROJECT_ROOT / "tg" / "ingest" / "live.py").read_text(encoding="utf-8")
    eq_branch_count = live_txt.count('if dataset == "equity_bar":')
    ak_txt = (PROJECT_ROOT / "tg" / "ingest" / "sources" / "akshare_source.py").read_text(encoding="utf-8")
    margin_chunked = ("while " in ak_txt or "for " in ak_txt) and "stock_margin_sse" in ak_txt and (
        ak_txt.split("def fetch_margin_daily", 1)[-1].split("def ", 1)[0].count("while")
        + ak_txt.split("def fetch_margin_daily", 1)[-1].split("def ", 1)[0].count("for")
        >= 1
    )

    passed = bool(
        audit_catches_truncation
        and not raw_sql_hits
        and not hardcoded_path_hits
        and eq_branch_count <= 2
        and margin_chunked
    )
    return AssayCheckResult(
        check_id="RX05_B_MarginChunk_AuditTruncation_ZeroRawSQL",
        rx_group="RX-05",
        title="两融分段拉取防2000行截断、audit识别历史残缺、清理live死代码且 tools/ 零裸 SQL",
        passed=passed,
        detail=(
            f"margin_chunked={margin_chunked}, audit_catches_truncation={audit_catches_truncation}, "
            f"live_equity_bar_branches={eq_branch_count} (req <=2), raw_sql={raw_sql_hits}, hardcoded_paths={hardcoded_path_hits}"
        ),
    )


def _check_rx06_l2_pagination_redline_and_evolution_gates() -> AssayCheckResult:
    """RX06: L2 notice pagination & PIT cutoff, L2 redline -> holdings escalation, and daily core evolution gates."""
    from tg.evolution.gates import evaluate_gates

    em_txt = (PROJECT_ROOT / "tools" / "event_monitor.py").read_text(encoding="utf-8")
    fn_body = em_txt.split("def fetch_universe_notices", 1)[-1].split("\ndef ", 1)[0]
    has_pagination = ("page_index" in fn_body) and (
        "while " in fn_body or "range(1," in fn_body or "for page" in fn_body
    )
    no_future_day_leak = "as_of_date + timedelta(days=1)" not in fn_body

    wr_txt = (PROJECT_ROOT / "tools" / "weekly_review.py").read_text(encoding="utf-8")
    audit_section = wr_txt.split("def render_weekly_report", 1)[0]
    links_l2_redline = "触发红线" in audit_section and ("HOLD_TIGHT_STOP" in audit_section or "EXIT" in audit_section)

    # Check gates.py / loop.py handles daily `days` when `weeks` is absent (core desk!)
    daily_cand = {
        "oos": {
            "sharpe": 1.35,
            "max_drawdown": -0.14,
            "annualized_turnover": 3.0,
            "days": 1000,
        }
    }
    loop_txt = (PROJECT_ROOT / "tg" / "evolution" / "loop.py").read_text(encoding="utf-8")
    supports_days = ("days" in loop_txt) or evaluate_gates(
        daily_cand, None, batch_sharpes=[1.35, 1.30, 1.28], n_trials=3, weeks=0
    ).checks["multiple_testing"].passed

    risk_txt = (PROJECT_ROOT / "tg" / "kernel" / "risk.py").read_text(encoding="utf-8")
    supports_core_desk = '"core"' in risk_txt or "'core'" in risk_txt

    passed = bool(
        has_pagination and no_future_day_leak and links_l2_redline and supports_days and supports_core_desk
    )
    return AssayCheckResult(
        check_id="RX06_A_L2Pagination_RedlineLink_And_CoreGates",
        rx_group="RX-06",
        title="L2公告翻页防挤出与零T+1回放前视、L2红线联动持仓降级、且风控/进化闸门原生支持日频 core 台",
        passed=passed,
        detail=(
            f"l2_paginated={has_pagination}, l2_no_t1_leak={no_future_day_leak}, "
            f"weekly_links_l2_redline={links_l2_redline}, evo_supports_daily_core={supports_days}, risk_has_core={supports_core_desk}"
        ),
    )


def run_all_rechecks(as_of_str: str = "2026-12-30") -> dict[str, Any]:
    bundle = load_macro_market_bundle(as_of=as_of_str)
    checks = [
        _check_rx01_holdings_caps(),
        _check_rx01_zero_global_ma60_conflict(bundle),
        _check_rx01_account_budget_closure(),
        _check_rx02_margin_gate_safety(bundle),
        _check_rx02_backtester_leverage_and_fuse(),
        _check_rx03_macro_heart_lung_and_pure_a_uplift(bundle),
        _check_rx03_nt_aum_scaling_and_unified_vocab(),
        _check_rx04_daily_brief_denoised_and_weekly_exit_cleaned(),
        _check_rx04_pit_shares_and_unbiased_minefield_separation(bundle),
        _check_rx05_adj_factor_merge_and_no_silent_fallback(),
        _check_rx05_margin_chunking_audit_and_zero_raw_sql(),
        _check_rx06_l2_pagination_redline_and_evolution_gates(),
    ]
    n_pass = sum(1 for c in checks if c.passed)
    return {
        "as_of": as_of_str,
        "total_checks": len(checks),
        "passed_checks": n_pass,
        "failed_checks": len(checks) - n_pass,
        "all_passed": n_pass == len(checks),
        "checks": [c.to_dict() for c in checks],
    }


def render_recheck_markdown(report: dict[str, Any]) -> str:
    status_str = "✅ 全部达标结案 (ALL CURED)" if report["all_passed"] else (
        f"🚨 待整改 / 未达标 ({report['passed_checks']}/{report['total_checks']} 通过)"
    )
    lines = [
        f"# 🧪 TradingGod 整改处方自动复查化验单（截至 {report['as_of']}）",
        "",
        f"- **总体验血结论**：**{status_str}**",
        "- **处方规范全文**：`prosecutor/REMEDIATION_SPEC.md`",
        "",
        "| 处方组 | 化验项 ID | 验收标准摘要 | 状态 | 实测指标与诊断明细 |",
        "| :---: | :--- | :--- | :---: | :--- |",
    ]
    for c in report["checks"]:
        badge = "✅ PASS" if c["passed"] else "❌ FAIL"
        lines.append(
            f"| **{c['rx_group']}** | `{c['check_id']}` | {c['title']} | **{badge}** | `{c['detail']}` |"
        )
    lines.append("")
    return "\n".join(lines)
