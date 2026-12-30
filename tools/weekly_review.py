"""TradingGod 周度深度复盘与下周精准交易计划引擎（纯数据规则驱动，零主观拍脑袋）：
  ① 本周复盘：宽基/跨市场、平准基金/两融资金、31申万行业、B1–B7与41股周表现
  ② 大节点多维度定位 & 下周“若…则…”硬触发情景矩阵
  ③ 当前持仓逐笔阶段体检（读取 config/holdings.yaml → HOLD / HOLD_TIGHT_STOP / TRIM / EXIT，含PCA集群集中度核算）
  ④ 下周精确买卖条件单清单（精确参考价位 MA20 / AVWAP60 / 量分位 / 扣非PE门槛 / 仓位上限 / 止损红线）
  ⑤ 完整 41 股周度全维体检附表

用法：
    uv run python tools/weekly_review.py --as-of 2026-12-29
    uv run python tools/weekly_review.py --sync --send-feishu
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
import yaml
from pydantic import BaseModel, Field

from tg.api.industry import get_industry_prices
from tg.api.market import get_equity_bars_adjusted, get_index_bars
from tg.ingest.sources.akshare_source import SW_L1_SECTOR_CODES
from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore
from tg.kernel.universe import load_universe
from tools.daily_briefing import (
    DEFAULT_OUT_DIR as DEFAULT_DAILY_OUT_DIR,
    _format_nt_cost_lines,
    compute_global_tail_risk,
    load_cn_trade_dates,
    resolve_briefing_as_of,
    send_feishu_webhook,
    sync_latest_market_data,
)
from tools.event_monitor import load_weekly_l2_logs, render_weekly_l2_markdown
from tools.stock_health_board import build_health_board, render_markdown_report

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HOLDINGS_PATH = PROJECT_ROOT / "config" / "holdings.yaml"
DEFAULT_WEEKLY_OUT_DIR = PROJECT_ROOT / "reports" / "weekly"


# ── 1. Declarative Holdings Schema ─────────────────────────────────────────

class HoldingEntry(BaseModel):
    ts_code: str
    name: str
    sleeve: str = "left_scout"  # core_base | left_scout | right_offense | defensive
    weight_pct: float = Field(ge=0.0, le=1.0)
    avg_cost: float = Field(gt=0.0)
    entry_date: str = ""
    stop_loss_pct: float = Field(default=-0.10, lt=0.0, ge=-0.50)
    note: str = ""


class HoldingsConfig(BaseModel):
    updated_at: str = ""
    cash_pct: float = Field(default=1.0, ge=0.0, le=1.0)
    positions: list[HoldingEntry] = Field(default_factory=list)


def load_holdings(path: Path = DEFAULT_HOLDINGS_PATH) -> HoldingsConfig:
    if not path.exists():
        return HoldingsConfig()
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if raw.get("positions") is None:
        raw["positions"] = []
    return HoldingsConfig.model_validate(raw)


# ── 2. Weekly Market & Sector Recap (Strictly PIT) ─────────────────────────

def compute_weekly_recap(store: DuckDBStore, as_of: AsOf, board_df: pd.DataFrame) -> dict[str, Any]:
    """Compute exact 5-trading-day (1-week) & 20-trading-day performance across benchmarks, SW31, and B1-B7."""
    end_d = as_of.value
    start_d = end_d - timedelta(days=60)

    # 1. Benchmarks (ETFs from etf_bar)
    etf_list = [
        ("510300.SH", "沪深300ETF"),
        ("159915.SZ", "创业板ETF"),
        ("588000.SH", "科创50ETF"),
        ("510880.SH", "红利ETF"),
        ("518880.SH", "黄金ETF"),
        ("513100.SH", "纳指ETF"),
    ]
    bench_rows = []
    if store.table_exists("etf_bar"):
        for code, name in etf_list:
            edf = store.query(
                "SELECT trade_date, close, adj_close FROM etf_bar "
                f"WHERE ts_code = '{code}' AND trade_date BETWEEN DATE '{start_d}' AND DATE '{end_d}' "
                "ORDER BY trade_date"
            )
            if len(edf) >= 6:
                s = pd.to_numeric(edf["adj_close"], errors="coerce").dropna()
                raw_c = float(pd.to_numeric(edf["close"], errors="coerce").dropna().iloc[-1])
                r5 = (float(s.iloc[-1]) / float(s.iloc[-6]) - 1.0) * 100.0
                r20 = (float(s.iloc[-1]) / float(s.iloc[-21]) - 1.0) * 100.0 if len(s) >= 21 else np.nan
                bench_rows.append({
                    "代码": code, "名称": name, "现价": round(raw_c, 3),
                    "本周5D%": round(r5, 1), "近20D%": round(r20, 1) if pd.notna(r20) else None,
                })

    # 2. 31 SW L1 sectors weekly Top 5 & Bottom 5
    sw_top5, sw_bot5 = [], []
    if store.table_exists("industry_price_daily"):
        ind = get_industry_prices(
            as_of, store, sectors=list(SW_L1_SECTOR_CODES), start=str(start_d), end=str(end_d)
        )
        if not ind.empty:
            ind["trade_date"] = pd.to_datetime(ind["trade_date"])
            piv = ind.pivot_table(index="trade_date", columns="sector_name", values="close", aggfunc="last").sort_index()
            if len(piv) >= 6:
                w5 = ((piv.iloc[-1] / piv.iloc[-6] - 1.0) * 100.0).dropna().sort_values(ascending=False)
                sw_top5 = [(k, round(float(v), 1)) for k, v in w5.head(5).items()]
                sw_bot5 = [(k, round(float(v), 1)) for k, v in w5.tail(5).iloc[::-1].items()]

    # 3. Core 41 stocks 5D returns & exact MA20 / AVWAP60 price levels
    codes = board_df["代码"].tolist()
    bars = get_equity_bars_adjusted(as_of, store, ts_codes=codes, start=str(end_d - timedelta(days=120)), end=str(end_d))
    bars["trade_date"] = pd.to_datetime(bars["trade_date"])
    ret5_map: dict[str, float] = {}
    ma20_raw_map: dict[str, float] = {}
    avwap60_raw_map: dict[str, float] = {}
    for tc, grp in bars.groupby("ts_code"):
        g = grp.sort_values("trade_date")
        ac = pd.to_numeric(g["adj_close"], errors="coerce").dropna()
        rc = pd.to_numeric(g["close"], errors="coerce").dropna()
        vol = pd.to_numeric(g["volume"], errors="coerce").fillna(0.0)
        if len(ac) >= 6:
            ret5_map[tc] = round(float((ac.iloc[-1] / ac.iloc[-6] - 1.0) * 100.0), 1)
        if len(rc) >= 20 and len(ac) >= 20:
            # Convert adjusted MA20/AVWAP60 cleanly into current raw price scale!
            scale = float(rc.iloc[-1]) / float(ac.iloc[-1]) if float(ac.iloc[-1]) > 0 else 1.0
            ma20_raw_map[tc] = round(float(ac.tail(20).mean()) * scale, 2)
            w60_ac = ac.tail(60).to_numpy(float)
            w60_v = vol.reindex(ac.tail(60).index).to_numpy(float)
            if w60_v.sum() > 0:
                avwap60_raw_map[tc] = round(float((w60_ac * w60_v).sum() / w60_v.sum()) * scale, 2)

    enriched = board_df.copy()
    enriched["本周5D%"] = enriched["代码"].map(ret5_map)
    enriched["MA20参考价"] = enriched["代码"].map(ma20_raw_map)
    enriched["AVWAP60参考价"] = enriched["代码"].map(avwap60_raw_map)

    # B1-B7 bucket summary
    bucket_stats = (
        enriched[enriched["可交易"]]
        .dropna(subset=["本周5D%"])
        .groupby("风险归因桶")
        .agg(
            股数=("名称", "count"),
            本周均涨跌=("本周5D%", "mean"),
            均250D量分位=("250D量分位%", "mean"),
            真缩干数=("250D量分位%", lambda s: int((s < 15.0).sum())),
        )
        .reset_index()
        .sort_values("本周均涨跌", ascending=False)
    )

    tradable_5d = enriched[enriched["可交易"]].dropna(subset=["本周5D%"]).sort_values("本周5D%", ascending=False)
    top5_stk = tradable_5d.head(5)[["名称", "风险归因桶", "本周5D%", "250D量分位%", "独立定价声呐", "排雷红灯"]].to_dict("records")
    bot5_stk = tradable_5d.tail(5).iloc[::-1][["名称", "风险归因桶", "本周5D%", "250D量分位%", "独立定价声呐", "排雷红灯"]].to_dict("records")

    return {
        "benchmarks": bench_rows,
        "sw_top5": sw_top5,
        "sw_bot5": sw_bot5,
        "bucket_stats": bucket_stats,
        "top5_stk": top5_stk,
        "bot5_stk": bot5_stk,
        "enriched_df": enriched,
    }


# ── 3. Deterministic Holdings Stage Audit (Zero Guessing!) ─────────────────

def evaluate_holding_stage(
    pos: HoldingEntry,
    *,
    cur_price: Optional[float],
    above_ma60: Optional[bool] = None,
    board_row: Optional[dict[str, Any]] = None,
    macro: dict[str, Any],
    tail_risk: dict[str, Any],
    cluster_total_weight: float = 0.0,
) -> dict[str, Any]:
    """Strictly rule-based verdict on whether a current holding is still in valid HOLD stage."""
    pnl_pct = ((cur_price / pos.avg_cost) - 1.0) * 100.0 if (cur_price and pos.avg_cost > 0) else None
    stop_pct = pos.stop_loss_pct * 100.0
    nt = macro.get("national_team") or {}
    nt_cooling = bool(nt.get("nt_cooling_alert"))
    tail_red = tail_risk.get("alert_code") == "TAIL_RISK_RED"
    regime = str(macro.get("regime_label", ""))

    reasons: list[str] = []
    verdict = "✅ 继续持有 (HOLD)"
    verdict_code = "HOLD"

    # Hard Stop-Loss check (applies to every position!)
    if pnl_pct is not None and pnl_pct <= stop_pct:
        return {
            "verdict": "🛑 触发离场 (EXIT)",
            "verdict_code": "EXIT",
            "pnl_pct": round(pnl_pct, 1),
            "reasons": [f"浮亏 {pnl_pct:+.1f}% 已击穿硬止损线 {stop_pct:.1f}%"],
        }

    # Case A: Core Base ETF
    if pos.sleeve == "core_base":
        if nt_cooling and pos.ts_code in {"588000.SH", "159915.SZ", "510300.SH"}:
            verdict, verdict_code = "🛑 触发离场 (EXIT)", "EXIT"
            reasons.append("第五维平准基金触发降温红灯(20D净赎回<=-800亿)，进攻宽基严格减离")
        elif pos.ts_code in {"518880.SH", "513100.SH"} and above_ma60 is False:
            verdict, verdict_code = "🛑 触发离场 (EXIT)", "EXIT"
            reasons.append("跨市场稳定锚跌破 MA60 趋势线，按宪法纪律退回现金")
        elif tail_red and pos.ts_code in {"588000.SH", "159915.SZ"}:
            verdict, verdict_code = "✂️ 建议减仓 (TRIM)", "TRIM"
            reasons.append("全球流动性尾险红灯，高波动进攻宽基应压缩敞口保现金")
        else:
            reasons.append(f"底座ETF处于合规持有阶段(浮盈亏 {pnl_pct:+.1f}%)" if pnl_pct is not None else "底座ETF合规持有")
        return {
            "verdict": verdict,
            "verdict_code": verdict_code,
            "pnl_pct": round(pnl_pct, 1) if pnl_pct is not None else None,
            "reasons": reasons,
        }

    # Case B: Individual Stock (using board_row physical indicators)
    if board_row is None:
        return {
            "verdict": "⚠️ 池外持仓需手动核验",
            "verdict_code": "HOLD_TIGHT_STOP",
            "pnl_pct": round(pnl_pct, 1) if pnl_pct is not None else None,
            "reasons": ["未在核心41股池内，请确认最新毛利率/现金流与均线位置"],
        }

    sonar = str(board_row.get("独立定价声呐", ""))
    chip = str(board_row.get("筹码诊断", ""))
    mine = str(board_row.get("排雷红灯", "干净"))
    fund = str(board_row.get("需求与毛利评级", ""))
    pct_5y = float(board_row.get("5Y分位%", 0.0) or 0.0)
    vol_pct = float(board_row.get("250D量分位%", 50.0) or 50.0)
    vs_avwap = float(board_row.get("vs成本60%", 0.0) or 0.0)
    above_ma250 = board_row.get("年线") == "上"

    # 1. Hard EXIT triggers
    exit_reasons = []
    if nt_cooling and pos.sleeve in {"right_offense", "left_scout"}:
        exit_reasons.append("平准基金触发降温红灯，禁止持有进攻个股")
    if "软件应收雷" in mine:
        exit_reasons.append(f"触发物理排雷红灯({mine})")
    if fund in {"毛利压缩警戒", "基本面承压"} and not above_ma250:
        exit_reasons.append(f"基本面({fund})与年线趋势双破")
    if "放量破20日线派发" in chip and pos.sleeve == "right_offense":
        exit_reasons.append("右侧仓位触发放量破20日线派发信号")
    if "脱钩领跌" in sonar and pos.sleeve == "right_offense":
        ex500 = board_row.get("20D超额500%")
        ex_txt = f"{ex500:+.1f}%" if ex500 is not None and pd.notna(ex500) else "NA"
        exit_reasons.append(f"触发20D相对中证500独立脱钩领跌({ex_txt})")
    if exit_reasons:
        return {
            "verdict": "🛑 触发离场 (EXIT)",
            "verdict_code": "EXIT",
            "pnl_pct": round(pnl_pct, 1) if pnl_pct is not None else None,
            "reasons": exit_reasons,
        }

    # 2. Hard TRIM triggers
    trim_reasons = []
    if vs_avwap >= 22.0:
        trim_reasons.append(f"偏离60日成本线过大(+{vs_avwap:.1f}% >= +22%)，兑现部分利润")
    if pct_5y >= 95.0 and vol_pct >= 75.0:
        trim_reasons.append(f"5Y极限高位({pct_5y:.0f}%)叠加高量拥挤({vol_pct:.0f}%分位)")
    if pos.sleeve == "left_scout" and pos.weight_pct > 0.05:
        trim_reasons.append(f"左侧侦察单票仓位 {pos.weight_pct:.1%} 超过 5% 红线")
    if cluster_total_weight > 0.25:
        trim_reasons.append(f"所属PCA同源集群合并仓位达 {cluster_total_weight:.1%} (>25%集中度上限)")
    if trim_reasons:
        return {
            "verdict": "✂️ 建议部分减仓 (TRIM)",
            "verdict_code": "TRIM",
            "pnl_pct": round(pnl_pct, 1) if pnl_pct is not None else None,
            "reasons": trim_reasons,
        }

    # 3. HOLD_TIGHT_STOP triggers
    tight_reasons = []
    if "脱钩领跌" in sonar:
        ex500 = board_row.get("20D超额500%")
        ex_txt = f"{ex500:+.1f}%" if ex500 is not None and pd.notna(ex500) else "NA"
        tight_reasons.append(f"左侧侦察标触发20D相对中证500独立脱钩领跌({ex_txt})，严禁补仓并紧盯止损")
    if "缩量破20日线洗盘" in chip:
        tight_reasons.append("缩量破20日线洗盘中，盯紧3日内能否收回")
    if pct_5y >= 95.0 and pos.sleeve == "defensive":
        tight_reasons.append(f"防守股处5Y极限高位({pct_5y:.0f}%)，提防市场风格切换反杀")
    if pos.sleeve == "left_scout" and not above_ma250:
        tight_reasons.append(f"左侧侦察仓位在年线下磨底(量分位 {vol_pct:.1f}%)，严守硬止损 {stop_pct:.0f}% 不加码")
    if tail_red and pos.sleeve != "defensive":
        tight_reasons.append("叠加全球流动性尾险红灯，严禁借反弹加仓")
    if tight_reasons:
        return {
            "verdict": "⚠️ 观察持有/收紧止损 (HOLD_TIGHT_STOP)",
            "verdict_code": "HOLD_TIGHT_STOP",
            "pnl_pct": round(pnl_pct, 1) if pnl_pct is not None else None,
            "reasons": tight_reasons,
        }

    # 4. Clean HOLD
    reasons.append(
        f"年线={board_row.get('年线')} / vs成本60={vs_avwap:+.1f}% / 排雷={mine} / 声呐={sonar}，趋势与基本面均在合规持有期"
    )
    return {
        "verdict": verdict,
        "verdict_code": verdict_code,
        "pnl_pct": round(pnl_pct, 1) if pnl_pct is not None else None,
        "reasons": reasons,
    }


def audit_all_holdings(
    store: DuckDBStore,
    as_of: AsOf,
    holdings: HoldingsConfig,
    enriched_df: pd.DataFrame,
    macro: dict[str, Any],
    tail_risk: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, float]]:
    """Audit every registered position and compute PCA cluster combined weights."""
    board_map = {str(r["代码"]): r.to_dict() for _, r in enriched_df.iterrows()}
    cluster_weights: dict[str, float] = {}
    for p in holdings.positions:
        row = board_map.get(p.ts_code)
        if row and row.get("集群ID") and row["集群ID"] != "独立":
            cid = str(row["集群ID"])
            cluster_weights[cid] = cluster_weights.get(cid, 0.0) + p.weight_pct

    results: list[dict[str, Any]] = []
    for p in holdings.positions:
        row = board_map.get(p.ts_code)
        cur_price: Optional[float] = None
        above_ma60: Optional[bool] = None
        cid = "独立"
        if row is not None:
            cur_price = float(row["原价"]) if pd.notna(row["原价"]) else None
            cid = str(row.get("集群ID", "独立"))
        elif store.table_exists("etf_bar"):
            edf = store.query(
                "SELECT close, adj_close FROM etf_bar "
                f"WHERE ts_code = '{p.ts_code}' AND trade_date <= DATE '{as_of}' ORDER BY trade_date"
            )
            if not edf.empty:
                cur_price = float(pd.to_numeric(edf["close"], errors="coerce").dropna().iloc[-1])
                ac = pd.to_numeric(edf["adj_close"], errors="coerce").dropna()
                if len(ac) >= 60:
                    above_ma60 = bool(float(ac.iloc[-1]) > float(ac.tail(60).mean()))

        cw = cluster_weights.get(cid, p.weight_pct) if cid != "独立" else p.weight_pct
        ev = evaluate_holding_stage(
            p,
            cur_price=cur_price,
            above_ma60=above_ma60,
            board_row=row,
            macro=macro,
            tail_risk=tail_risk,
            cluster_total_weight=cw,
        )
        results.append({
            "代码": p.ts_code,
            "名称": p.name,
            "舱位": p.sleeve,
            "权重%": round(p.weight_pct * 100.0, 1),
            "成本价": p.avg_cost,
            "现价": cur_price,
            "浮盈亏%": ev["pnl_pct"],
            "硬止损%": round(p.stop_loss_pct * 100.0, 1),
            "集群": cid,
            "阶段判定": ev["verdict"],
            "verdict_code": ev["verdict_code"],
            "数据依据": "；".join(ev["reasons"]),
        })
    return results, cluster_weights


# ── 4. Data-Backed Precision Buy/Sell Conditional Order Plan ───────────────

def generate_precision_trade_plan(
    enriched_df: pd.DataFrame,
    macro: dict[str, Any],
    tail_risk: dict[str, Any],
) -> dict[str, Any]:
    """Generate strictly deterministic, number-backed conditional orders for next week."""
    nt = macro.get("national_team") or {}
    nt_cooling = bool(nt.get("nt_cooling_alert"))
    tail_red = tail_risk.get("alert_code") == "TAIL_RISK_RED"
    regime = str(macro.get("regime_label", ""))
    alloc = macro.get("dual_core_allocation") or {}

    # 1. Macro position discipline (override engine weights cleanly if global tail risk or NT cooling is red!)
    if nt_cooling:
        max_a_cap = "0%–10%（平准基金降温红灯，严禁新开进攻仓）"
        single_left_cap = "0%（暂停左侧试探）"
        single_right_cap = "0%（暂停右侧追击）"
    elif tail_red:
        max_a_cap = f"引擎参考 {alloc.get('a_share_total', 0):.0%}，但叠加🚨全球尾险红灯建议压至 ≤ 25%–35%，现金 ≥ 50%"
        single_left_cap = "≤ 3%–5%（仅极轻侦察，硬止损 -10%~-12%，严禁融资）"
        single_right_cap = "≤ 5%–8%（须放量突破 AVWAP60 且满足独立走强条件）"
    elif regime == "BULL_EXPANSION":
        max_a_cap = f"A股本金上限 70%（当前引擎 {alloc.get('a_share_total', 0):.0%}）"
        single_left_cap = "无需左侧，优先右侧"
        single_right_cap = "≤ 12%–15%（按宪法单股上限，放量破20日线止损）"
    else:
        max_a_cap = f"参考引擎 A股 {alloc.get('a_share_total', 0):.0%} / 全球锚 {alloc.get('global_anchor_total', 0):.0%} / 现金 {alloc.get('cash', 0):.0%}"
        single_left_cap = "≤ 5%（缩量真地量侦察）"
        single_right_cap = "≤ 10%（须站稳 AVWAP60 且大周期翻多）"

    # 2. Candidate conditional orders (strictly filtered by clean minefields + rational odds!)
    tradable = enriched_df[enriched_df["可交易"]].copy()
    clean_good = tradable[
        (tradable["排雷红灯"] == "干净")
        & (tradable["赔率赌注"].str.contains("基本面时间赔率|高增兑现赔率"))
        & (~tradable["独立定价声呐"].str.contains("脱钩领跌"))
    ].copy()

    orders: list[dict[str, Any]] = []
    if not nt_cooling:
        # Left-side ultra-dry scout candidates (<15% 250D vol, not 5Y>=95% crowded!)
        left_cands = clean_good[
            (clean_good["250D量分位%"] < 15.0) & (clean_good["5Y分位%"] < 95.0)
        ].sort_values(["250D量分位%", "隐含3Y增速%"]).head(4)

        for _, r in left_cands.iterrows():
            px = float(r["原价"])
            av60 = r.get("AVWAP60参考价")
            stop_px = round(px * 0.88, 2)
            orders.append({
                "动作类型": "左侧极轻侦察 / 右侧突破加仓",
                "名称": r["名称"],
                "桶/集群": f"{r['风险归因桶'][:2]} / {r['集群ID']}",
                "现价": px,
                "估值门槛": f"扣非PE {r['扣非PE']:.1f}x → 隐含3Y {r['隐含3Y增速%']:+.1f}% (实绩扣非 {r['扣非YoY%']:+.0f}%)" if pd.notna(r["扣非YoY%"]) else f"扣非PE {r['扣非PE']:.1f}x → 隐含3Y {r['隐含3Y增速%']:+.1f}%",
                "精确触发条件": (
                    f"① 左侧试探：缩量维持250D分位<15%(现{r['250D量分位%']:.1f}%)且大盘不破位；"
                    f"② 右侧确认：放量站稳 AVWAP60({av60}元) 且5日量升至25–50%分位"
                ),
                "仓位上限": single_left_cap,
                "硬止损/证伪": f"跌破 {stop_px}元(-12%) 或 20D独立脱钩领跌(超额<=-8%) 无条件离场",
            })

        # Right-side independent trend pullback candidates (above MA250, decoupled strong, NO distribution breakdown!)
        right_cands = clean_good[
            (clean_good["年线"] == "上")
            & (clean_good["独立定价声呐"].str.contains("独立脱钩走强"))
            & (~clean_good["筹码诊断"].str.contains("放量破20日线派发|天量滞涨禁区|偏离过高防追高"))
            & ((clean_good["5Y分位%"] < 95.0) | (clean_good["250D量分位%"] < 5.0))
        ].sort_values(["250D量分位%", "隐含3Y增速%"]).head(3)

        seen_names = {o["名称"] for o in orders}
        for _, r in right_cands.iterrows():
            if r["名称"] in seen_names:
                continue
            px = float(r["原价"])
            ma20 = r.get("MA20参考价")
            av60 = r.get("AVWAP60参考价")
            stop_px = round(min(ma20 or px * 0.92, av60 or px * 0.92) * 0.97, 2)
            orders.append({
                "动作类型": "独立趋势缩量回踩承接（忌追高）",
                "名称": r["名称"],
                "桶/集群": f"{r['风险归因桶'][:2]} / {r['集群ID']}",
                "现价": px,
                "估值门槛": f"扣非PE {r['扣非PE']:.1f}x → 隐含3Y {r['隐含3Y增速%']:+.1f}% (实绩扣非 {r['扣非YoY%']:+.0f}%)" if pd.notna(r["扣非YoY%"]) else f"扣非PE {r['扣非PE']:.1f}x → 隐含3Y {r['隐含3Y增速%']:+.1f}%",
                "精确触发条件": (
                    f"不追现价！等缩量回踩 MA20({ma20}元) ~ AVWAP60({av60}元) 区间企稳再介入"
                    if r["250D量分位%"] >= 15.0
                    else f"量分位仅{r['250D量分位%']:.1f}%极度缩干，放量突破近20日箱体上沿确认右侧"
                ),
                "仓位上限": single_right_cap,
                "硬止损/证伪": f"放量跌破 MA20({ma20}元) 或 触及 {stop_px}元 立即止损",
            })

    return {
        "max_a_cap": max_a_cap,
        "single_left_cap": single_left_cap,
        "single_right_cap": single_right_cap,
        "orders": orders,
    }


# ── 5. Weekly Review Markdown & Feishu Card ────────────────────────────────

def render_weekly_report(
    meta: dict[str, Any],
    recap: dict[str, Any],
    tail_risk: dict[str, Any],
    holdings: HoldingsConfig,
    holding_audits: list[dict[str, Any]],
    cluster_weights: dict[str, float],
    plan: dict[str, Any],
    sync_report: Optional[dict[str, str]] = None,
    l2_logs: Optional[list[dict[str, Any]]] = None,
) -> str:
    m = meta.get("macro") or {}
    f = m.get("factors") or {}
    d = m.get("diagnostics") or {}
    nt = m.get("national_team") or {}
    fl = nt.get("flows_yi") or {}
    mb = nt.get("second_baton_margin_yi") or {}
    pca = meta.get("pca") or {}
    df = recap["enriched_df"]

    lines: list[str] = []
    lines.append(f"# 📊 TradingGod 周度深度复盘与下周精准计划（截至 {meta['signal_date']}）")
    lines.append("")
    lines.append(
        "> **声明**：本报告全部复盘数据、持仓阶段判定与下周买卖条件单均由严格 PIT 规则引擎基于客观行情与财报物理量生成，**零主观猜测、零模型自由发挥**。"
    )
    if sync_report:
        warns = [k for k, v in sync_report.items() if not v.startswith("ok")]
        if warns:
            lines.append(f"> ⚠️ 部分数据源暂未刷新（沿用库内最新）：`{', '.join(warns)}`")
    lines.append("")

    # ── Section 1: This Week's Data Recap ──
    lines.append("## 一、本周复盘（宽基 / 资金 / 行业 / B1–B7 风险桶）")
    lines.append("")
    lines.append("### 1. 宽基与跨市场周表现")
    lines.append("")
    lines.append("| 标的 | 最新价 | 本周 5D% | 近 20D% |")
    lines.append("| :--- | :---: | :---: | :---: |")
    for b in recap["benchmarks"]:
        r20 = f"{b['近20D%']:+.1f}%" if b["近20D%"] is not None else "NA"
        lines.append(f"| **{b['名称']}** `{b['代码'][:6]}` | {b['现价']} | `{b['本周5D%']:+.1f}%` | `{r20}` |")
    lines.append("")
    lines.append(
        f"- **本周平准基金与两融账本**：宽基 ETF 本周 5D 净申赎 **`{fl.get('broad_5d')}` 亿**（20D `{fl.get('broad_20d')}` 亿 / 60D `{fl.get('broad_60d')}` 亿；其中 20D 沪深300 `{fl.get('hs300_20d')}` 亿、科创 `{fl.get('star_20d')}` 亿、创业板 `{fl.get('chinext_20d')}` 亿）；第二棒上交所两融 5D **`{mb.get('sse_margin_5d')}` 亿**（20D `{mb.get('sse_margin_20d')}` 亿）。"
    )
    cost_lines = nt.get("cost_lines") or []
    if cost_lines:
        lines.append("")
        lines.append("### 平准基金五大宽基实时申购成本线（现价 vs 60D/120D 申购 VWAP）")
        lines.append("")
        lines.append("| 旗舰宽基 ETF | 现价 | 60D 申购成本 | 现价 vs 60D | 120D 申购成本 | 现价 vs 120D | 120D 累计净申赎 |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
        for cl in cost_lines:
            v60 = f"{cl['vwap_60d']:.3f}" if cl.get("vwap_60d") is not None else "NA"
            d60 = f"`{cl['vs_60d_pct']:+.1f}%`" if cl.get("vs_60d_pct") is not None else "NA"
            v120 = f"{cl['vwap_120d']:.3f}" if cl.get("vwap_120d") is not None else "NA"
            d120 = f"`{cl['vs_120d_pct']:+.1f}%`" if cl.get("vs_120d_pct") is not None else "NA"
            n120 = f"`{cl['net_120d_yi']:+.1f}亿`" if cl.get("net_120d_yi") is not None else "NA"
            lines.append(
                f"| **{cl['name']}** `{cl['ts_code'][:6]}` | {cl['close']:.3f} | {v60} | {d60} | {v120} | {d120} | {n120} |"
            )
        lines.append("")
    top_sw_s = "、".join(f"{k}(`{v:+.1f}%`)" for k, v in recap["sw_top5"])
    bot_sw_s = "、".join(f"{k}(`{v:+.1f}%`)" for k, v in recap["sw_bot5"])
    lines.append(f"- **31 申万行业周分化**：领涨 Top5：{top_sw_s} ｜ 领跌 Bottom5：{bot_sw_s}")
    lines.append("")

    lines.append("### 2. 核心 41 股按 B1–B7 风险归因桶周度复盘")
    lines.append("")
    lines.append("| 风险归因桶 | 可交易股数 | 本周平均涨跌% | 平均 250D 量分位% | 真缩干(<15%)股数 |")
    lines.append("| :--- | :---: | :---: | :---: | :---: |")
    for _, r in recap["bucket_stats"].iterrows():
        lines.append(
            f"| **{r['风险归因桶']}** | {int(r['股数'])} | `{r['本周均涨跌']:+.1f}%` | `{r['均250D量分位']:.1f}%` | {int(r['真缩干数'])} |"
        )
    lines.append("")
    t5 = "、".join(f"**{x['名称']}**(`{x['本周5D%']:+.1f}%`,量`{x['250D量分位%']:.0f}%`)" for x in recap["top5_stk"])
    b5 = "、".join(f"**{x['名称']}**(`{x['本周5D%']:+.1f}%`,量`{x['250D量分位%']:.0f}%`)" for x in recap["bot5_stk"])
    lines.append(f"- **核心池本周领涨 Top5**：{t5}")
    lines.append(f"- **核心池本周领跌 Bottom5**：{b5}")
    lines.append("")

    # ── Section 2: Multi-Dimensional Node Positioning & Conditional Outlook ──
    lines.append("## 二、更大节点定位：我们此刻站在什么维度上？")
    lines.append("")
    pc1 = pca.get("pc1_pct")
    pc1_diag = "大盘总流动性 β 压倒个股（单因子解释近半方差）" if (pc1 and pc1 >= 45.0) else "个股与细分赛道分化定价权上升"
    n_crowd = int((df["可交易"] & (df["5Y分位%"] >= 95.0)).sum())
    n_dry = int((df["可交易"] & (df["250D量分位%"] < 15.0)).sum())
    g = tail_risk.get("gold") or {}
    n = tail_risk.get("nasdaq") or {}

    lines.append("| 核心定价维度 | 当前实测硬数据 | 本周维度诊断 |")
    lines.append("| :--- | :--- | :--- |")
    lines.append(
        f"| **1. 流动与平准基金维度** | `S_trend={f.get('S_trend', 0):.2f}` / 平准60D `{fl.get('broad_60d')}`亿 / 上交所两融5D `{mb.get('sse_margin_5d')}`亿 | **{nt.get('nt_phase_cn', '无')}**（平准孤军托底，增量社会资金尚未接棒） |"
    )
    lines.append(
        f"| **2. 估值与赔率维度** | `S_odds={f.get('S_odds', 0):.2f}` / 全A PE分位 `{d.get('alla_pe_pct')}` / 300 ERP `{d.get('hs300_erp_pct')}%` / 50日宽度 `{d.get('b50_ema')}` | **{m.get('regime_cn')}**（赔率区间深厚，但右侧趋势仍未建立） |"
    )
    lines.append(
        f"| **3. 市场分化与拥挤维度** | `PCA PC1={pc1}%` / 5Y极限高位股 `{n_crowd}` 只 / 真缩干(`<15%`量)股 `{n_dry}` 只 | {pc1_diag}；避险高位极度拥挤，中盘成长逐步进入地量 |"
    )
    lines.append(
        f"| **4. 全球尾部危机维度** | `US10Y={tail_risk['us_10y']}%` / `CN10Y={tail_risk['cn_10y']}%` / 黄金1Y `{g.get('dd_1y_pct')}%` / 纳指1Y `{n.get('dd_1y_pct')}%` | **{tail_risk['alert_level']}**（{tail_risk['alert_note']}） |"
    )
    lines.append("")

    lines.append("### 下周“若…则…”客观情景触发矩阵（绝不预测，只按数据响应）")
    lines.append("")
    lines.append("| 情景分支 | 下周必须出现的客观数据触发条件 | 对应操作与仓位纪律 |")
    lines.append("| :--- | :--- | :--- |")
    lines.append(
        "| **情景 A：右侧交接棒启动** | 上交所两融 5D 转正（`> 0`）**且** `S_trend` 抬升突破 `0.35` **且** 标杆个股放量站稳 `AVWAP60` | 将左侧极轻侦察升级为右侧进攻仓（单票放开至 `≤ 10%`），仍禁融资直至两融门禁转绿 |"
    )
    lines.append(
        "| **情景 B：继续左侧缩量磨底** | 平准基金继续净申购、上交所两融继续流出、`S_trend < 0.25`、且全球尾险未进一步恶化 | 维持高现金防御，仅对真缩干（`<15%`）+ 零排雷 + 合理赔率标的做 `≤ 3%–5%` 极轻侦察或继续空仓等待 |"
    )
    lines.append(
        "| **情景 C：尾险失控 / 降温砸盘** | 平准基金 20D 转负破 `-800亿` **或** 纳指ETF跌破 `MA60` 且 1Y回撤扩大至 `<-10%` **或** 持仓击穿硬止损 | 进攻仓位无条件清零，全部退守现金 + 极低波防守，保命第一 |"
    )
    lines.append("")

    # ── Section 3: Current Holdings Stage Audit ──
    lines.append("## 三、当前持仓逐笔体检：是否在持有阶段？")
    lines.append("")
    if not holding_audits:
        lines.append(
            f"- **当前登记持仓**：空仓（`config/holdings.yaml` 登记现金 `{holdings.cash_pct:.0%}`，0 只持仓）。"
        )
        lines.append(
            f"- **与风控底线对照**：当前处于 **{m.get('regime_cn')} + {tail_risk['alert_level']}**，高现金观望完全符合生存红线；后续一旦你手动建仓，只需填入 [holdings.yaml](file:///C:/workspace/TradingGod/config/holdings.yaml)，每周将自动逐笔输出 `HOLD / TRIM / EXIT` 精确判定。"
        )
    else:
        total_w = sum(x["权重%"] for x in holding_audits)
        lines.append(f"- 登记持仓合计 **`{total_w:.1f}%`** ｜ 登记现金 **`{holdings.cash_pct*100:.1f}%`**")
        if cluster_weights:
            cw_str = "、".join(f"`{k}` 合并 `{v:.1%}`" for k, v in sorted(cluster_weights.items(), key=lambda x: -x[1]))
            lines.append(f"- **PCA 同源集群合并敞口核验**：{cw_str}（单集群合并红线 `<= 25%`）")
        lines.append("")
        lines.append("| 标的 (舱位) | 权重% | 成本 → 现价 | 浮盈亏% | 硬止损 | 集群 | **阶段判定** | 客观数据依据 |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :--- | :--- |")
        for h in holding_audits:
            px_s = f"{h['现价']:.2f}" if h["现价"] is not None else "NA"
            pnl_s = f"{h['浮盈亏%']:+.1f}%" if h["浮盈亏%"] is not None else "NA"
            lines.append(
                f"| **{h['名称']}** `{h['舱位']}` | `{h['权重%']:.1f}%` | {h['成本价']} → {px_s} | `{pnl_s}` | `{h['硬止损%']:.0f}%` | `{h['集群']}` | **{h['阶段判定']}** | {h['数据依据']} |"
            )
    lines.append("")

    # ── Section 4: Precision Conditional Buy/Sell Plan for Next Week ──
    lines.append("## 四、下周精确买卖建议（纯数据条件单，拒绝拍脑袋）")
    lines.append("")
    lines.append(f"- **总仓位硬纪律**：{plan['max_a_cap']}")
    lines.append(f"- **两融铁律**：{m.get('margin_gate_cn')}（宽基永久 1.0x，个股当前严禁融资）")
    lines.append(f"- **单票上限**：左侧侦察 `{plan['single_left_cap']}` ｜ 右侧确认 `{plan['single_right_cap']}`")
    lines.append("")

    # Exit/Trim summary from holdings first
    actionable_holds = [h for h in holding_audits if h["verdict_code"] in {"EXIT", "TRIM"}]
    if actionable_holds:
        lines.append("### 1. 现有持仓调仓指令（最高优先级）")
        lines.append("")
        for h in actionable_holds:
            lines.append(f"- **{h['阶段判定']} — {h['名称']} (`{h['代码']}`)**: {h['数据依据']}")
        lines.append("")

    lines.append("### 2. 下周新开仓精确条件单（仅收录零排雷 × 合理赔率 × 未脱钩领跌标的）")
    lines.append("")
    if not plan["orders"]:
        lines.append("- **本周触发风控红灯，无建议新开进攻条件单，严格持现金等待。**")
    else:
        lines.append("| 动作类型 | 标的 (桶/集群) | 现价 | 估值与实绩数据依据 | 精确买入触发条件（价格/量能） | 单票仓位上限 | 硬止损 / 证伪离场位 |")
        lines.append("| :--- | :--- | :---: | :--- | :--- | :--- | :--- |")
        for o in plan["orders"]:
            lines.append(
                f"| **{o['动作类型']}** | **{o['名称']}** `{o['桶/集群']}` | `{o['现价']}` | {o['估值门槛']} | {o['精确触发条件']} | {o['仓位上限']} | {o['硬止损/证伪']} |"
            )
    lines.append("")

    # ── Section 5: Weekly L2 Event Roll-Up for L3 Review ──
    lines.append(render_weekly_l2_markdown(l2_logs or []))
    return "\n".join(lines)


def build_weekly_feishu_card(
    meta: dict[str, Any],
    recap: dict[str, Any],
    tail_risk: dict[str, Any],
    holding_audits: list[dict[str, Any]],
    plan: dict[str, Any],
    report_path: Optional[Path] = None,
    l2_logs: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Build a structured Feishu Interactive Card for the Weekend Strategy Review."""
    m = meta.get("macro") or {}
    nt = m.get("national_team") or {}
    template = "red" if (tail_risk.get("alert_code") == "TAIL_RISK_RED" or nt.get("nt_cooling_alert")) else "blue"

    bench_md = " ｜ ".join(f"{b['名称']} {b['本周5D%']:+.1f}%" for b in recap["benchmarks"][:6])
    nt_cost_card = _format_nt_cost_lines(nt.get("cost_lines") or [], use_backticks=False)
    nt_cost_line = f"**平准成本(60D/120D)**：{nt_cost_card}\n" if nt_cost_card else ""
    node_md = (
        f"**大周期**：{m.get('regime_cn')} ｜ **平准基金**：{nt.get('nt_phase_cn')}\n"
        f"{nt_cost_line}"
        f"**全球尾险**：{tail_risk['alert_level']} (US10Y {tail_risk['us_10y']}% / 黄金1Y {tail_risk.get('gold', {}).get('dd_1y_pct')}%)\n"
        f"**本周宽基**：{bench_md}"
    )

    if not holding_audits:
        hold_md = "当前登记空仓（100% 现金），待填入 config/holdings.yaml 自动逐笔体检。"
    else:
        hold_lines = []
        for h in holding_audits:
            pnl_s = f"{h['浮盈亏%']:+.1f}%" if h["浮盈亏%"] is not None else "NA"
            hold_lines.append(f"• **{h['名称']}**({h['权重%']:.0f}%, 盈亏{pnl_s}) → **{h['阶段判定']}**")
        hold_md = "\n".join(hold_lines)

    ord_lines = [
        f"• **{o['名称']}**({o['现价']}元) [{o['动作类型']}]：{o['精确触发条件']}".replace("`", "")
        for o in plan["orders"][:5]
    ]
    plan_md = f"**仓位纪律**：{plan['max_a_cap']}".replace("`", "") + "\n" + (
        "\n".join(ord_lines) if ord_lines else "本周风控红灯，暂停新开进攻单。"
    )

    elements: list[dict[str, Any]] = [
        {"tag": "markdown", "content": f"**① 本周复盘与大节点维度**\n{node_md}"},
        {"tag": "hr"},
        {"tag": "markdown", "content": f"**② 当前持仓阶段判定**\n{hold_md}"},
        {"tag": "hr"},
        {"tag": "markdown", "content": f"**③ 下周精确数据条件单**\n{plan_md}"},
    ]
    if l2_logs:
        all_items = [it for lg in l2_logs for it in (lg.get("items") or [])]
        if all_items:
            n_red = sum(1 for it in all_items if it.get("redline_status") == "触发红线")
            n_warn = sum(1 for it in all_items if it.get("redline_status") == "警惕")
            elements.append({"tag": "hr"})
            elements.append({
                "tag": "markdown",
                "content": (
                    f"**④ 本周 L2 公告与异动归档（供 L3 复盘）**\n"
                    f"本周累计记录 {len(all_items)} 条事件（🔴触发红线 {n_red} 条 / 🟡警惕 {n_warn} 条），详见完整周报第五节。"
                ),
            })
    if report_path is not None:
        elements.append(
            {"tag": "note", "elements": [{"tag": "plain_text", "content": f"完整周报与41股附表: {report_path}"}]}
        )

    return {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": f"📊 TradingGod 周度复盘与下周计划 ({meta['signal_date']})"},
                "template": template,
            },
            "elements": elements,
        },
    }


# ── 6. End-to-End Weekly Entry Point ───────────────────────────────────────

def run_weekly_review(
    *,
    as_of_str: Optional[str] = None,
    sync: bool = False,
    refresh_fin: bool = False,
    holdings_path: Path = DEFAULT_HOLDINGS_PATH,
    out_dir: Path = DEFAULT_WEEKLY_OUT_DIR,
    daily_dir: Path = DEFAULT_DAILY_OUT_DIR,
    send_feishu: bool = False,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    now_dt = now or datetime.now()
    trade_dates = load_cn_trade_dates()
    target_date = resolve_briefing_as_of(now_dt, trade_dates, explicit_as_of=as_of_str)
    as_of = AsOf.parse(target_date)

    sync_report: Optional[dict[str, str]] = None
    store = DuckDBStore()
    try:
        if sync:
            sync_report = sync_latest_market_data(store, target_date)
        tail_risk = compute_global_tail_risk(store, as_of)
    finally:
        store.close()

    meta, df = build_health_board(as_of, refresh_fin=refresh_fin)

    store = DuckDBStore()
    try:
        recap = compute_weekly_recap(store, as_of, df)
        holdings = load_holdings(holdings_path)
        holding_audits, cluster_weights = audit_all_holdings(
            store, as_of, holdings, recap["enriched_df"], meta["macro"], tail_risk
        )
    finally:
        store.close()

    plan = generate_precision_trade_plan(recap["enriched_df"], meta["macro"], tail_risk)
    l2_logs = load_weekly_l2_logs(daily_dir, as_of.value, lookback_days=7)
    weekly_body = render_weekly_report(
        meta,
        recap,
        tail_risk,
        holdings,
        holding_audits,
        cluster_weights,
        plan,
        sync_report=sync_report,
        l2_logs=l2_logs,
    )
    full_board_md = render_markdown_report(meta, df)
    combined_md = weekly_body + "\n---\n\n# 附录：全池 41 股周度全维体检明细\n\n" + full_board_md

    out_dir.mkdir(parents=True, exist_ok=True)
    tag = str(as_of).replace("-", "")
    report_path = out_dir / f"weekly_{tag}.md"
    latest_path = out_dir / "latest.md"
    report_path.write_text(combined_md, encoding="utf-8")
    latest_path.write_text(combined_md, encoding="utf-8")

    feishu_res = None
    if send_feishu:
        card = build_weekly_feishu_card(
            meta,
            recap,
            tail_risk,
            holding_audits,
            plan,
            report_path=report_path,
            l2_logs=l2_logs,
        )
        feishu_res = send_feishu_webhook(card)

    return {
        "as_of": str(as_of),
        "signal_date": meta["signal_date"],
        "report_path": str(report_path),
        "latest_path": str(latest_path),
        "weekly_body": weekly_body,
        "holding_audits": holding_audits,
        "plan": plan,
        "tail_risk": tail_risk,
        "l2_logs": l2_logs,
        "feishu": feishu_res,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="TradingGod 周度深度复盘与下周精准交易计划（复盘 + 大节点维度 + 持仓体检 + 精确条件单）"
    )
    parser.add_argument("--as-of", default=None, help="显式指定PIT截面日期 YYYY-MM-DD")
    parser.add_argument("--sync", action="store_true", help="运行前增量同步最新行情、份额、两融与利率")
    parser.add_argument("--refresh-fin", action="store_true", help="同步刷新东财最新PIT季报与股本")
    parser.add_argument("--holdings", default=str(DEFAULT_HOLDINGS_PATH), help="持仓YAML路径（默认 config/holdings.yaml）")
    parser.add_argument("--out-dir", default=str(DEFAULT_WEEKLY_OUT_DIR), help="周报归档目录（默认 reports/weekly）")
    parser.add_argument("--send-feishu", action="store_true", help="通过 FEISHU_WEBHOOK_URL 推送飞书周报卡片")
    args = parser.parse_args()

    res = run_weekly_review(
        as_of_str=args.as_of,
        sync=args.sync,
        refresh_fin=args.refresh_fin,
        holdings_path=Path(args.holdings),
        out_dir=Path(args.out_dir),
        send_feishu=args.send_feishu,
    )
    print(res["weekly_body"])
    print(f"[OK] 完整周报已归档: {res['report_path']}")
    if res.get("feishu") is not None:
        print(f"[FEISHU] {res['feishu']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
