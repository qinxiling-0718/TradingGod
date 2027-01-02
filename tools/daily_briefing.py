"""TradingGod 每日 09:00 交易日极简晨报管线（专注 30 秒决策）：
  ① 今日市场状态：五维宏观温度计 + 全球尾部风险防线 + 全市场研究入口
  ② 今日值得关注的精选个股（按 PCA 集群去重，只列最聚焦 Top 6 + 1 行风险红灯）
  ③ 今日新增变化（严格隔夜 Delta，只报昨天没有、今天新触发的变灯/异动）

注：深度一周复盘、大节点维度定位、持仓阶段审计与精确买卖条件单请使用 tools/weekly_review.py。

用法：
    uv run python tools/daily_briefing.py --no-sync --force               # 离线即时演练
    uv run python tools/daily_briefing.py --sync                          # 盘前增量同步 + 生成日报
    uv run python tools/daily_briefing.py --sync --send-feishu            # 同步 + 推送飞书精简日报卡
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
import requests

from tg.ingest.live import ingest_dataset
from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore
from tools.event_monitor import (
    render_l2_feishu_markdown,
    render_l2_markdown,
    run_l2_event_monitor,
)
from tools.stock_health_board import build_health_board
from tools.market_research import briefing_section

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = PROJECT_ROOT / ".env"
TRADE_DATES_CACHE = PROJECT_ROOT / "data" / "cache" / "cn_trade_dates.csv"
DEFAULT_OUT_DIR = PROJECT_ROOT / "reports" / "daily"

FEISHU_ERROR_HINTS: dict[int, str] = {
    19021: "签名校验失败：请核对 .env 中的 FEISHU_WEBHOOK_SECRET 是否与飞书机器人设置完全一致（且本机系统时间准确）",
    19022: "IP 不在白名单：请检查飞书机器人安全设置里的 IP 白名单，或改用“签名校验”模式",
    19024: "关键词不匹配：飞书安全设置开启了自定义关键词，请把关键词设为 'TradingGod' 或改用“签名校验”",
    19001: "Webhook 地址无效或机器人已被移除，请重新复制 Webhook URL",
}


def load_local_dotenv(env_path: Path = ENV_PATH) -> dict[str, str]:
    """Load KEY=VALUE pairs from local .env without overwriting existing OS environment variables."""
    loaded: dict[str, str] = {}
    if not env_path.exists():
        return loaded
    for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val
            loaded[key] = val
    return loaded


# ── 1. Trading Calendar & Smart Pre-Open as_of Resolution ──────────────────

def load_cn_trade_dates(refresh: bool = False) -> list[date]:
    """Load A-share trading dates from local cache or Sina calendar via akshare."""
    if TRADE_DATES_CACHE.exists() and not refresh:
        try:
            df = pd.read_csv(TRADE_DATES_CACHE)
            dts = sorted(pd.to_datetime(df["trade_date"]).dt.date.unique().tolist())
            if dts and dts[-1] >= date.today():
                return dts
        except Exception:
            pass

    try:
        import akshare as ak

        df = ak.tool_trade_date_hist_sina()
        if df is not None and not df.empty:
            col = "trade_date" if "trade_date" in df.columns else df.columns[0]
            dts = sorted(pd.to_datetime(df[col]).dt.date.unique().tolist())
            TRADE_DATES_CACHE.parent.mkdir(parents=True, exist_ok=True)
            pd.DataFrame({"trade_date": [d.isoformat() for d in dts]}).to_csv(
                TRADE_DATES_CACHE, index=False
            )
            return dts
    except Exception:
        pass

    if TRADE_DATES_CACHE.exists():
        try:
            df = pd.read_csv(TRADE_DATES_CACHE)
            return sorted(pd.to_datetime(df["trade_date"]).dt.date.unique().tolist())
        except Exception:
            pass
    return []


def is_cn_trading_day(target: date, trade_dates: Optional[list[date]] = None) -> bool:
    """Return True if target is an A-share trading day (calendar-backed with weekday fallback)."""
    cal = trade_dates if trade_dates is not None else load_cn_trade_dates()
    if cal and cal[0] <= target <= cal[-1]:
        return target in set(cal)
    return target.weekday() < 5


def resolve_briefing_as_of(
    now: datetime,
    trade_dates: list[date],
    explicit_as_of: Optional[str] = None,
) -> date:
    """Determine latest completed A-share trading date strictly available at ``now``."""
    if explicit_as_of:
        return date.fromisoformat(explicit_as_of)

    today = now.date()
    before_close = (now.hour < 15) or (now.hour == 15 and now.minute < 30)
    if trade_dates:
        if before_close:
            prior = [d for d in trade_dates if d < today]
            if prior:
                return prior[-1]
        else:
            upto = [d for d in trade_dates if d <= today]
            if upto:
                return upto[-1]

    d = today - timedelta(days=1) if before_close else today
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


# ── 2. Resilient Incremental Sync ──────────────────────────────────────────

def sync_latest_market_data(store: DuckDBStore, target_date: date) -> dict[str, str]:
    """Incrementally sync the recent ~10-day window for all 9 core tables with isolated error handling."""
    start_str = (target_date - timedelta(days=10)).isoformat()
    end_str = target_date.isoformat()
    jobs = [
        ("index_daily_bar", "akshare", start_str),
        ("etf_bar", "akshare", start_str),
        ("equity_bar", "akshare", start_str),
        ("adj_factor", "akshare", start_str),
        ("industry_price_daily", "akshare", start_str),
        ("margin_daily", "akshare", start_str),
        ("etf_share_daily", "akshare", (target_date - timedelta(days=14)).isoformat()),
        ("macro_rate_daily", "akshare", (target_date - timedelta(days=30)).isoformat()),
        ("market_valuation_daily", "akshare", start_str),
    ]
    report: dict[str, str] = {}
    for dataset, source, ds_start in jobs:
        try:
            res = ingest_dataset(
                store, dataset, source=source, start=ds_start, end=end_str, universe="core"
            )
            n_rows = sum(res.values()) if isinstance(res, dict) else 0
            report[dataset] = f"ok (+{n_rows}行)"
        except Exception as exc:
            report[dataset] = f"warn: {type(exc).__name__}: {str(exc)[:80]}"
    return report


# ── 3. Global Tail-Risk Shield (US10Y / CN10Y / Gold ETF / Nasdaq ETF) ────

def compute_global_tail_risk(store: DuckDBStore, as_of: AsOf) -> dict[str, Any]:
    """Compute strictly PIT global tail-risk shield (bond yields + Gold & Nasdaq trend/drawdown)."""
    as_of_str = str(as_of)
    out: dict[str, Any] = {
        "as_of": as_of_str,
        "rate_date": None,
        "us_rate_date": None,
        "us_10y": None,
        "cn_10y": None,
        "us_cn_spread": None,
        "gold": {},
        "nasdaq": {},
        "alert_level": "🟢 外部宏观平稳",
        "alert_code": "CALM",
        "alert_note": "海外利率与跨市场稳定锚未触发系统性尾部危机红灯",
    }

    if store.table_exists("macro_rate_daily"):
        # Query US10Y and CN10Y independently so US/CN holiday mismatches (e.g. Christmas) never null out US10Y!
        us_df = store.query(
            "SELECT trade_date, us_10y FROM macro_rate_daily "
            f"WHERE trade_date <= DATE '{as_of_str}' AND us_10y IS NOT NULL "
            "ORDER BY trade_date DESC LIMIT 1"
        )
        cn_df = store.query(
            "SELECT trade_date, cn_10y FROM macro_rate_daily "
            f"WHERE trade_date <= DATE '{as_of_str}' AND cn_10y IS NOT NULL "
            "ORDER BY trade_date DESC LIMIT 1"
        )
        if not us_df.empty:
            out["us_10y"] = round(float(us_df.iloc[0]["us_10y"]), 2)
            out["us_rate_date"] = str(us_df.iloc[0]["trade_date"])[:10]
        if not cn_df.empty:
            out["cn_10y"] = round(float(cn_df.iloc[0]["cn_10y"]), 2)
            out["rate_date"] = str(cn_df.iloc[0]["trade_date"])[:10]
        if out["us_10y"] is not None and out["cn_10y"] is not None:
            out["us_cn_spread"] = round(out["us_10y"] - out["cn_10y"], 2)

    if store.table_exists("etf_bar"):
        for key, code, label in (
            ("gold", "518880.SH", "黄金ETF"),
            ("nasdaq", "513100.SH", "纳指ETF"),
        ):
            edf = store.query(
                "SELECT trade_date, close, adj_close FROM etf_bar "
                f"WHERE ts_code = '{code}' AND trade_date <= DATE '{as_of_str}' "
                "ORDER BY trade_date"
            )
            if len(edf) >= 60:
                s = pd.to_numeric(edf["adj_close"], errors="coerce").dropna()
                raw_last = float(pd.to_numeric(edf["close"], errors="coerce").dropna().iloc[-1])
                cur = float(s.iloc[-1])
                hi_1y = float(s.tail(250).max())
                ma60 = float(s.tail(60).mean())
                ret20 = (cur / float(s.iloc[-21]) - 1.0) * 100.0 if len(s) >= 21 else np.nan
                dd_1y = (cur / hi_1y - 1.0) * 100.0 if hi_1y > 0 else np.nan
                vs_ma60 = (cur / ma60 - 1.0) * 100.0 if ma60 > 0 else np.nan
                out[key] = {
                    "ts_code": code,
                    "name": label,
                    "date": str(edf["trade_date"].iloc[-1])[:10],
                    "price": round(raw_last, 3),
                    "dd_1y_pct": round(dd_1y, 1),
                    "vs_ma60_pct": round(vs_ma60, 1),
                    "above_ma60": bool(cur > ma60),
                    "ret20_pct": round(ret20, 1) if pd.notna(ret20) else None,
                }

    us10 = out["us_10y"]
    g_dd = out["gold"].get("dd_1y_pct")
    n_dd = out["nasdaq"].get("dd_1y_pct")
    n_ma = out["nasdaq"].get("vs_ma60_pct")

    high_yield = us10 is not None and us10 >= 4.80
    gold_broken = g_dd is not None and g_dd <= -15.0
    ndx_broken = (n_dd is not None and n_dd <= -10.0) and (n_ma is not None and n_ma < 0)

    if high_yield and (gold_broken or ndx_broken):
        out["alert_level"] = "🚨 全球流动性尾险红灯"
        out["alert_code"] = "TAIL_RISK_RED"
        out["alert_note"] = (
            "10年美债高悬(>=4.8%)叠加避险/海外风险资产重挫，谨防十年级流动性通缩危机，现金为王、严控右侧前加仓！"
        )
    elif (us10 is not None and us10 >= 4.60) or gold_broken or (n_ma is not None and n_ma <= -3.0):
        out["alert_level"] = "🟡 外部宏观波动警戒"
        out["alert_code"] = "CAUTION"
        out["alert_note"] = "外部利率或跨市场稳定锚承压，降低进攻节奏并提高现金储备"

    return out


# ── 4. Overnight Delta Tracker ─────────────────────────────────────────────

def build_state_snapshot(
    meta: dict[str, Any],
    df: pd.DataFrame,
    tail_risk: dict[str, Any],
) -> dict[str, Any]:
    m = meta.get("macro") or {}
    nt = m.get("national_team") or {}
    stocks = {}
    for _, r in df.iterrows():
        stocks[str(r["代码"])] = {
            "name": str(r["名称"]),
            "tier_sort": int(r["tier_sort"]),
            "tier": str(r["梯队"]),
            "sonar": str(r["独立定价声呐"]),
            "washout": str(r["出清进度"]),
            "odds_bet": str(r["赔率赌注"]),
            "minefield": str(r["排雷红灯"]),
            "vol_pct_250": None if pd.isna(r["250D量分位%"]) else float(r["250D量分位%"]),
            "pct_5y": None if pd.isna(r["5Y分位%"]) else float(r["5Y分位%"]),
        }
    return {
        "as_of": meta["as_of"],
        "signal_date": meta["signal_date"],
        "regime_cn": m.get("regime_cn"),
        "margin_gate_cn": m.get("margin_gate_cn"),
        "nt_phase_cn": nt.get("nt_phase_cn"),
        "nt_cooling_alert": bool(nt.get("nt_cooling_alert")),
        "tail_risk_level": tail_risk.get("alert_level"),
        "stocks": stocks,
    }


def load_previous_state(out_dir: Path, current_as_of: str) -> Optional[dict[str, Any]]:
    if not out_dir.exists():
        return None
    cur_tag = current_as_of.replace("-", "")
    candidates = sorted(
        p for p in out_dir.glob("state_*.json") if p.stem.replace("state_", "") < cur_tag
    )
    if not candidates:
        return None
    try:
        return json.loads(candidates[-1].read_text(encoding="utf-8"))
    except Exception:
        return None


def compute_state_delta(
    prev: Optional[dict[str, Any]],
    curr: dict[str, Any],
) -> dict[str, Any]:
    """Compare today's snapshot against the prior trading day's snapshot to surface ONLY overnight changes."""
    if not prev:
        return {"has_prev": False, "prev_date": None, "macro_changes": [], "stock_changes": []}

    macro_changes: list[str] = []
    for key, label in (
        ("regime_cn", "大周期状态"),
        ("margin_gate_cn", "两融门禁"),
        ("nt_phase_cn", "第五维平准基金"),
        ("tail_risk_level", "全球尾险防线"),
    ):
        if prev.get(key) != curr.get(key):
            macro_changes.append(f"**{label}**：`{prev.get(key)}` → **`{curr.get(key)}`**")

    stock_changes: list[str] = []
    p_stks = prev.get("stocks") or {}
    c_stks = curr.get("stocks") or {}
    for code, c in c_stks.items():
        p = p_stks.get(code)
        if not p:
            continue
        name = c["name"]
        notes = []
        if p.get("tier_sort") != c.get("tier_sort"):
            arrow = "⬆️升级" if c["tier_sort"] < p["tier_sort"] else "⬇️降级"
            notes.append(f"梯队{arrow}({p['tier']}→{c['tier']})")
        if p.get("sonar") != c.get("sonar") and c["sonar"] != "平稳跟踪":
            notes.append(f"声呐变盘(`{p['sonar']}`→`{c['sonar']}`)")
        if (not str(p.get("washout", "")).startswith("✅")) and str(c.get("washout", "")).startswith("✅"):
            notes.append(f"首次进入真缩干(`量分位 {c['vol_pct_250']:.1f}%`)")
        if p.get("minefield") != c.get("minefield") and c["minefield"] != "干净":
            notes.append(f"新触发排雷(`{c['minefield']}`)")
        if notes:
            stock_changes.append(f"- **{name}**：" + " ｜ ".join(notes))

    return {
        "has_prev": True,
        "prev_date": prev.get("signal_date") or prev.get("as_of"),
        "macro_changes": macro_changes,
        "stock_changes": stock_changes,
    }


# ── 5. Razor-Sharp Daily Focus Selection (Top 6 Deduped + 1-Line Alerts) ───

def select_daily_spotlight(df: pd.DataFrame, max_items: int = 6) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Select ONLY the sharpest daily spotlight stocks (max 6, deduped by PCA cluster) + decoupled red alerts.

    Strict filter:
      - tradable == True & zero physical minefields ("干净")
      - odds bet in {基本面时间赔率, 高增兑现赔率} (never bubble bets!)
      - EITHER ultra-dry washout (<15% 250D vol) OR decoupled strong (and not 5Y>=95% crowded unless vol<5%)
      - Deduplicate by PCA cluster (max 1 per shared β cluster, except 独立) so daily brief stays crisp!
    """
    tradable = df[df["可交易"]].copy()
    cand = tradable[
        (tradable["排雷红灯"] == "干净")
        & (~tradable["独立定价声呐"].str.contains("脱钩领跌"))
        & (tradable["赔率赌注"].str.contains("基本面时间赔率|高增兑现赔率"))
        & (
            (tradable["250D量分位%"] < 15.0)
            | (
                tradable["独立定价声呐"].str.contains("缩量脱钩蓄势|独立脱钩走强")
                & (tradable["5Y分位%"] < 95.0)
                & (tradable["250D量分位%"] < 75.0)
            )
        )
    ].copy()

    # Prioritize: 1) ultra-dry (<15% vol) + active sonar, 2) lower 250D vol percentile, 3) lower implied CAGR
    cand["_dry_rank"] = np.where(cand["250D量分位%"] < 15.0, 0, 1)
    cand["_sonar_rank"] = np.where(cand["独立定价声呐"].str.contains("蓄势|走强"), 0, 1)
    cand = cand.sort_values(
        ["_dry_rank", "_sonar_rank", "250D量分位%", "隐含3Y增速%"],
        ascending=[True, True, True, True],
    )

    picked_idx = []
    seen_clusters: set[str] = set()
    for idx, r in cand.iterrows():
        cid = str(r["集群ID"])
        if cid != "独立":
            if cid in seen_clusters:
                continue
            seen_clusters.add(cid)
        picked_idx.append(idx)
        if len(picked_idx) >= max_items:
            break

    spotlight = cand.loc[picked_idx].drop(columns=["_dry_rank", "_sonar_rank"]) if picked_idx else cand.head(0)
    red_alerts = df[df["独立定价声呐"].str.contains("脱钩领跌")].copy()
    return spotlight, red_alerts


def _format_nt_cost_lines(cost_lines: list[dict[str, Any]], *, use_backticks: bool = False) -> str:
    """Format 5 flagship broad ETF National Team creation-VWAP deviation (60D/120D) into 1 crisp line."""
    if not cost_lines:
        return ""
    short_label = {"沪深300": "300", "中证500": "500", "中证1000": "1000", "科创50": "科创", "创业板": "创业"}
    parts: list[str] = []
    for cl in cost_lines:
        nm = short_label.get(str(cl.get("name", "")), str(cl.get("name", "")))
        v60 = cl.get("vs_60d_pct")
        v120 = cl.get("vs_120d_pct")
        s60 = f"{v60:+.1f}%" if v60 is not None else "NA"
        s120 = f"{v120:+.1f}%" if v120 is not None else "NA"
        val = f"`{s60}/{s120}`" if use_backticks else f"{s60}/{s120}"
        parts.append(f"{nm} {val}")
    return " ｜ ".join(parts)


def render_daily_brief(
    meta: dict[str, Any],
    df: pd.DataFrame,
    tail_risk: dict[str, Any],
    delta: dict[str, Any],
    sync_report: Optional[dict[str, str]] = None,
    l2_result: Optional[dict[str, Any]] = None,
    market_research: Optional[dict[str, Any]] = None,
) -> str:
    """Render ultra-focused 3-module 09:00 AM daily brief (readable in 30 seconds!)."""
    m = meta.get("macro") or {}
    f = m.get("factors") or {}
    nt = m.get("national_team") or {}
    alloc = m.get("dual_core_allocation") or {}
    spotlight, red_alerts = select_daily_spotlight(df, max_items=6)

    lines: list[str] = []
    lines.append(f"# 🌅 TradingGod 每日晨报（{meta['signal_date']} 收盘截面）")
    lines.append("")

    if sync_report:
        warns = [k for k, v in sync_report.items() if not v.startswith("ok")]
        if warns:
            lines.append(f"> ⚠️ 部分数据源暂未刷新（沿用库内最新）：`{', '.join(warns)}`")

    # ── Module 1: Today's Market State (5-Dim Thermometer + Global Tail-Risk Shield) ──
    lines.append("## 一、今日市场状态（五维温度计 + 全球尾部风险防线）")
    lines.append("")
    if m.get("status") == "ok":
        fl = nt.get("flows_yi") or {}
        mb = nt.get("second_baton_margin_yi") or {}
        lines.append(f"- **大周期状态**：**{m.get('regime_cn')}** ｜ **两融门禁**：**{m.get('margin_gate_cn')}**")
        lines.append(
            f"- **五维读数**：趋势 `S_trend={f.get('S_trend', 0):.2f}` ｜ 赔率 `S_odds={f.get('S_odds', 0):.2f}` "
            f"｜ 刹车 `S_brake={f.get('S_brake', 0):.2f}` ｜ 风格 `S_style={f.get('S_style', 0):.2f}`"
        )
        lines.append(
            f"- **第五维平准基金**：**{nt.get('nt_phase_cn', '无')}**（降温红灯=`{'🚨是' if nt.get('nt_cooling_alert') else '否'}`，"
            f"宽基申赎 5D=`{fl.get('broad_5d')}`亿 / 60D=`{fl.get('broad_60d')}`亿，上交所两融 5D=`{mb.get('sse_margin_5d')}`亿）"
        )
        nt_cost_str = _format_nt_cost_lines(nt.get("cost_lines") or [], use_backticks=True)
        if nt_cost_str:
            lines.append(f"- **平准五大宽基成本偏离（现价 vs 60D/120D申购VWAP）**：{nt_cost_str}")
    g = tail_risk.get("gold") or {}
    n = tail_risk.get("nasdaq") or {}
    lines.append(
        f"- **全球尾部防线**：**{tail_risk['alert_level']}** ｜ "
        f"US10Y=`{tail_risk['us_10y']}%` / CN10Y=`{tail_risk['cn_10y']}%` ｜ "
        f"黄金1Y回撤=`{g.get('dd_1y_pct')}%` (`{'MA60上' if g.get('above_ma60') else 'MA60下'}`) ｜ "
        f"纳指1Y回撤=`{n.get('dd_1y_pct')}%` (`{'MA60上' if n.get('above_ma60') else 'MA60下'}`)"
    )
    if alloc:
        a_str = " / ".join(f"{s['name']} {s['weight']:.0%}" for s in alloc.get("a_share_sleeves", [])) or "空仓"
        g_str = " / ".join(f"{s['name']} {s['weight']:.0%}" for s in alloc.get("global_anchor_sleeves", [])) or "无"
        lines.append(
            f"- **底座参考配比**：A股 `{alloc.get('a_share_total', 0):.0%}` ({a_str}) ｜ "
            f"全球锚 `{alloc.get('global_anchor_total', 0):.0%}` ({g_str}) ｜ 现金 `{alloc.get('cash', 0):.0%}`"
        )
    lines.append("")

    if market_research:
        lines.extend(["### 盘面研究 · 谁还在获得购买力", ""])
        lines.extend(f"- {item}" for item in market_research["overview"])
        if market_research["file"]:
            lines.append(f"- [查看各组、对照与落选记录]({market_research['file']})")
        lines.append("")

    # ── Module 2: Today's Focused Stock Spotlight (Top 6 Deduped + 1-Line Red Alert) ──
    lines.append(f"## 二、今日值得关注的个股（零排雷 × 合理赔率 × 缩量/独立走强，去重 Top {len(spotlight)}）")
    lines.append("")
    if spotlight.empty:
        lines.append("- 今日无同时满足零排雷、赔率合理且未拥挤的标的，安心持现金观望。")
    else:
        lines.append("| 标的 (风险桶) | 250D量分位 | 20D超额500 & 声呐 | 扣非PE → 隐含3Y | 赔率赌注 | 简明关注点 |")
        lines.append("| :--- | :---: | :--- | :---: | :--- | :--- |")
        for _, r in spotlight.iterrows():
            pe_s = f"{r['扣非PE']:.1f}x" if pd.notna(r["扣非PE"]) else "NA"
            imp_s = f"{r['隐含3Y增速%']:+.0f}%" if pd.notna(r["隐含3Y增速%"]) else "—"
            ex_s = f"{r['20D超额500%']:+.1f}%" if pd.notna(r["20D超额500%"]) else "NA"
            lines.append(
                f"| **{r['名称']}** `{r['风险归因桶'][:2]}` | **`{r['250D量分位%']:.1f}%`** | "
                f"`{ex_s}` {r['独立定价声呐']} | {pe_s} → `{imp_s}` | {r['赔率赌注']} | {r['CIO战位']} |"
            )
    lines.append("")
    if not red_alerts.empty:
        bad_str = "、".join(
            f"**{r['名称']}**(近20日相对中证500 `{r['20D超额500%']:+.1f}%`/相关`{r['20D相关500']:.2f}`)"
            for _, r in red_alerts.iterrows()
        )
        lines.append(f"- **🚨 近20日独立脱钩领跌警报（相对中证500，非单日跌幅，严禁盲接飞刀）**：{bad_str}")
        lines.append("")

    # ── Module 3: Today's New Overnight Changes (Strict Delta) ──
    lines.append("## 三、今日新增变化（严格对比上一交易日）")
    lines.append("")
    if not delta.get("has_prev"):
        lines.append("- *首次建立基线，明日 09:00 起自动高亮隔夜新增变灯与个股异动。*")
    else:
        lines.append(f"- 对比日：`{delta['prev_date']}`")
        if delta["macro_changes"]:
            for ch in delta["macro_changes"]:
                lines.append(f"- 🔔 宏观变灯：{ch}")
        else:
            lines.append("- 宏观五维与全球尾险灯均无变化。")
        if delta["stock_changes"]:
            lines.extend(delta["stock_changes"][:8])
        else:
            lines.append("- 41 股梯队、声呐与排雷均无隔夜新增变化。")
    lines.append("")

    l2_md = render_l2_markdown(l2_result)
    if l2_md:
        lines.append(l2_md)
    return "\n".join(lines)


def build_feishu_card(
    meta: dict[str, Any],
    df: pd.DataFrame,
    tail_risk: dict[str, Any],
    delta: dict[str, Any],
    report_path: Optional[Path] = None,
    l2_result: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Build a razor-sharp 3-block Feishu Interactive Card for 09:00 AM mobile reading."""
    m = meta.get("macro") or {}
    f = m.get("factors") or {}
    nt = m.get("national_team") or {}
    alloc = m.get("dual_core_allocation") or {}
    spotlight, red_alerts = select_daily_spotlight(df, max_items=6)

    if tail_risk.get("alert_code") == "TAIL_RISK_RED" or nt.get("nt_cooling_alert"):
        template = "red"
    elif m.get("regime_label") == "BULL_EXPANSION":
        template = "green"
    else:
        template = "orange"

    fl = nt.get("flows_yi") or {}
    mb = nt.get("second_baton_margin_yi") or {}
    g = tail_risk.get("gold") or {}
    n = tail_risk.get("nasdaq") or {}

    nt_cost_card = _format_nt_cost_lines(nt.get("cost_lines") or [], use_backticks=False)
    nt_cost_line = f"**平准成本(60D/120D)**：{nt_cost_card}\n" if nt_cost_card else ""
    macro_md = (
        f"**大周期**：{m.get('regime_cn', '未知')} ｜ **两融**：{m.get('margin_gate_cn', '未知')}\n"
        f"**四维分**：趋势 {f.get('S_trend', 0):.2f} / 赔率 {f.get('S_odds', 0):.2f} / 刹车 {f.get('S_brake', 0):.2f} / 风格 {f.get('S_style', 0):.2f}\n"
        f"**平准基金**：{nt.get('nt_phase_cn', '无')} (5D {fl.get('broad_5d')}亿 / 60D {fl.get('broad_60d')}亿 ｜ 两融5D {mb.get('sse_margin_5d')}亿)\n"
        f"{nt_cost_line}"
        f"**全球尾险**：{tail_risk['alert_level']} (US10Y {tail_risk['us_10y']}% / 黄金1Y {g.get('dd_1y_pct')}% / 纳指1Y {n.get('dd_1y_pct')}%)\n"
        f"**底座参考**：A股 {alloc.get('a_share_total', 0):.0%} ｜ 全球锚 {alloc.get('global_anchor_total', 0):.0%} ｜ 现金 {alloc.get('cash', 0):.0%}"
    )

    spot_lines = []
    for _, r in spotlight.iterrows():
        pe_s = f"{r['扣非PE']:.0f}x" if pd.notna(r["扣非PE"]) else "NA"
        ex_s = f"{r['20D超额500%']:+.1f}%" if pd.notna(r["20D超额500%"]) else "NA"
        spot_lines.append(
            f"• **{r['名称']}**({r['风险归因桶'][:2]}) 量分位 {r['250D量分位%']:.0f}% ｜ "
            f"近20日相对500 {ex_s} ({r['独立定价声呐']}) ｜ PE {pe_s}({r['赔率赌注']})"
        )
    spot_md = "\n".join(spot_lines) if spot_lines else "今日无满足条件的精选标，现金观望。"
    if not red_alerts.empty:
        spot_md += "\n🚨 **近20日脱钩跑输警报（相对中证500，非单日）**：" + "、".join(
            f"{r['名称']}(20D超额{r['20D超额500%']:+.1f}%)" for _, r in red_alerts.iterrows()
        )

    delta_lines = []
    if delta.get("has_prev"):
        delta_lines.extend(x.replace("`", "") for x in (delta.get("macro_changes") or []))
        delta_lines.extend(
            x.lstrip("- ").replace("`", "") for x in (delta.get("stock_changes") or [])[:6]
        )
    delta_md = "\n".join(f"• {x}" for x in delta_lines) if delta_lines else "隔夜宏观灯与核心标的均无新增异动。"

    elements: list[dict[str, Any]] = [
        {"tag": "markdown", "content": f"**① 今日市场状态**\n{macro_md}"},
        {"tag": "hr"},
        {"tag": "markdown", "content": f"**② 今日值得关注（去重 Top {len(spotlight)}）**\n{spot_md}"},
        {"tag": "hr"},
        {"tag": "markdown", "content": f"**③ 今日新增变化（对比 {delta.get('prev_date') or '基线'}）**\n{delta_md}"},
    ]
    l2_feishu_md = render_l2_feishu_markdown(l2_result)
    if l2_feishu_md:
        elements.append({"tag": "hr"})
        elements.append({"tag": "markdown", "content": l2_feishu_md})
    if report_path is not None:
        elements.append(
            {"tag": "note", "elements": [{"tag": "plain_text", "content": f"日报归档: {report_path}"}]}
        )

    return {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": f"🌅 TradingGod 晨报 ({meta['signal_date']})"},
                "template": template,
            },
            "elements": elements,
        },
    }


def send_feishu_webhook(
    payload: dict[str, Any],
    webhook_url: Optional[str] = None,
    secret: Optional[str] = None,
) -> dict[str, Any]:
    """Send interactive card to a Feishu custom bot webhook (auto-loads .env + optional HMAC signing)."""
    load_local_dotenv()
    url = (webhook_url or os.environ.get("FEISHU_WEBHOOK_URL") or "").strip()
    if not url:
        return {"sent": False, "reason": "FEISHU_WEBHOOK_URL 未配置（请在项目根目录 .env 中填入）"}

    body = dict(payload)
    sec = (secret or os.environ.get("FEISHU_WEBHOOK_SECRET") or "").strip()
    if sec:
        ts = str(int(time.time()))
        string_to_sign = f"{ts}\n{sec}".encode("utf-8")
        sign = base64.b64encode(hmac.new(string_to_sign, digestmod=hashlib.sha256).digest()).decode("utf-8")
        body["timestamp"] = ts
        body["sign"] = sign

    resp = requests.post(url, json=body, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    code = int(data.get("code", data.get("StatusCode", 0)) or 0)
    ok = code == 0
    result: dict[str, Any] = {"sent": ok, "code": code, "response": data}
    if not ok and code in FEISHU_ERROR_HINTS:
        result["hint"] = FEISHU_ERROR_HINTS[code]
    return result


def build_feishu_test_card() -> dict[str, Any]:
    """Build a crisp connectivity test card for Feishu bot setup verification."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": "🦅 TradingGod 交易小助手连通测试成功"},
                "template": "green",
            },
            "elements": [
                {
                    "tag": "markdown",
                    "content": (
                        f"**状态**：飞书 Webhook 通道已就绪（{now_str}）\n"
                        "**日报推送**：每个交易日 09:00（五维温度计 + 全球尾险防线 + Top 6 精选 + 今日新增变化）\n"
                        "**周报推送**：每周末（本周复盘 + 大节点维度 + 持仓阶段体检 + 下周精确条件单）"
                    ),
                }
            ],
        },
    }


# ── 6. End-to-End Pipeline Entry Point ─────────────────────────────────────

def _read_holding_codes() -> set[str]:
    """Read current holding ts_codes lightly from config/holdings.yaml without circular imports."""
    hp = PROJECT_ROOT / "config" / "holdings.yaml"
    if not hp.exists():
        return set()
    try:
        import yaml

        raw = yaml.safe_load(hp.read_text(encoding="utf-8")) or {}
        return {
            str(p.get("ts_code", "")).strip().upper()
            for p in (raw.get("positions") or [])
            if isinstance(p, dict) and p.get("ts_code")
        }
    except Exception:
        return set()


def run_daily_briefing(
    *,
    as_of_str: Optional[str] = None,
    sync: bool = False,
    refresh_fin: bool = False,
    force: bool = False,
    out_dir: Path = DEFAULT_OUT_DIR,
    send_feishu: bool = False,
    with_l2: Optional[bool] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    load_local_dotenv()
    now_dt = now or datetime.now()
    trade_dates = load_cn_trade_dates()

    if (not force) and (as_of_str is None) and (not is_cn_trading_day(now_dt.date(), trade_dates)):
        return {
            "skipped": True,
            "reason": f"{now_dt.date().isoformat()} 非A股交易日，跳过晨报生成",
        }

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
    prev_state = load_previous_state(out_dir, str(as_of))
    curr_state = build_state_snapshot(meta, df, tail_risk)
    delta = compute_state_delta(prev_state, curr_state)

    # L2 Event-Driven Sentinel: auto-enabled iff DEEPSEEK_API_KEY is configured (unless explicitly toggled)
    should_run_l2 = (
        bool(os.environ.get("DEEPSEEK_API_KEY", "").strip())
        if with_l2 is None
        else bool(with_l2)
    )
    l2_result: Optional[dict[str, Any]] = None
    if should_run_l2:
        try:
            spotlight, _ = select_daily_spotlight(df, max_items=6)
            m = meta.get("macro") or {}
            nt = m.get("national_team") or {}
            macro_line = (
                f"{m.get('regime_cn', '未知')} | {nt.get('nt_phase_cn', '无')} | "
                f"{tail_risk.get('alert_level', '')}"
            )
            l2_result = run_l2_event_monitor(
                as_of_date=as_of.value,
                macro_summary=macro_line,
                board_df=df,
                holdings_codes=_read_holding_codes(),
                spotlight_codes=set(spotlight["代码"].astype(str).tolist()),
                out_dir=out_dir,
            )
        except Exception as exc:
            # Strict L1/L2 boundary: L2 failure NEVER interrupts L1 morning briefing!
            l2_result = {
                "as_of": str(as_of),
                "status": "fallback_error",
                "items": [],
                "error": f"L2异常已静默跳过({type(exc).__name__})",
            }

    # Independent of the holdings, spotlight and L2 prompt. Local research only.
    market_research = briefing_section(meta["signal_date"], out_dir, sync=sync)
    summary_md = render_daily_brief(
        meta, df, tail_risk, delta, sync_report=sync_report, l2_result=l2_result,
        market_research=market_research,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    tag = str(as_of).replace("-", "")
    report_path = out_dir / f"briefing_{tag}.md"
    state_path = out_dir / f"state_{tag}.json"
    latest_path = out_dir / "latest.md"

    report_path.write_text(summary_md, encoding="utf-8")
    latest_path.write_text(summary_md, encoding="utf-8")
    state_path.write_text(json.dumps(curr_state, ensure_ascii=False, indent=2), encoding="utf-8")

    feishu_res = None
    if send_feishu:
        card = build_feishu_card(
            meta, df, tail_risk, delta, report_path=report_path, l2_result=l2_result
        )
        feishu_res = send_feishu_webhook(card)

    return {
        "skipped": False,
        "as_of": str(as_of),
        "signal_date": meta["signal_date"],
        "report_path": str(report_path),
        "latest_path": str(latest_path),
        "state_path": str(state_path),
        "sync_report": sync_report,
        "tail_risk": tail_risk,
        "delta": delta,
        "l2": l2_result,
        "market_research": market_research,
        "summary_md": summary_md,
        "feishu": feishu_res,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="TradingGod 交易日 09:00 极简晨报（市场状态 + 精选Top6 + 今日新增变化 + 可选L2公告核验）"
    )
    parser.add_argument("--as-of", default=None, help="显式指定PIT截面日期 YYYY-MM-DD")
    parser.add_argument("--sync", action="store_true", help="运行前增量同步近10日全库行情、份额、两融与利率数据")
    parser.add_argument("--no-sync", action="store_true", help="仅使用本地库内最新数据（默认）")
    parser.add_argument("--refresh-fin", action="store_true", help="同步刷新东财最新PIT季报与股本缓存")
    parser.add_argument("--force", action="store_true", help="忽略非交易日门禁，强制生成日报")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="日报归档目录（默认 reports/daily）")
    parser.add_argument("--send-feishu", action="store_true", help="通过 .env/环境变量 FEISHU_WEBHOOK_URL 推送飞书卡片")
    parser.add_argument("--test-feishu", action="store_true", help="仅发送一条飞书小助手连通测试卡片，验证 Webhook 配置")
    parser.add_argument("--with-l2", action="store_true", help="强制开启 L2 隔夜公告与异动核验（默认配置了 DEEPSEEK_API_KEY 自动开启）")
    parser.add_argument("--no-l2", action="store_true", help="强制关闭 L2 模块，仅运行纯 L1 确定性引擎")
    args = parser.parse_args()

    if args.test_feishu:
        res = send_feishu_webhook(build_feishu_test_card())
        print(f"[FEISHU TEST] {res}")
        return 0 if res.get("sent") else 1

    with_l2: Optional[bool] = None
    if args.no_l2:
        with_l2 = False
    elif args.with_l2:
        with_l2 = True

    res = run_daily_briefing(
        as_of_str=args.as_of,
        sync=bool(args.sync and not args.no_sync),
        refresh_fin=args.refresh_fin,
        force=args.force,
        out_dir=Path(args.out_dir),
        send_feishu=args.send_feishu,
        with_l2=with_l2,
    )
    if res.get("skipped"):
        print(f"[SKIP] {res['reason']}")
        return 0

    print(res["summary_md"])
    print(f"[OK] 日报已归档: {res['report_path']}")
    if res.get("feishu") is not None:
        print(f"[FEISHU] {res['feishu']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
