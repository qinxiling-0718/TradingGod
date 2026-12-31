"""Unified CLI & Markdown Verdict Renderer for the TradingGod Independent Prosecutor.

Usage:
    uv run python -m prosecutor build-control
    uv run python -m prosecutor check --as-of 2026-12-30
    uv run python -m prosecutor trial --as-of 2026-12-30
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import date
from pathlib import Path
from typing import Any, Optional

from prosecutor.control_pool import DEFAULT_CONTROL_DB, build_control_pool
from prosecutor.dossier1_attribution import run_attribution_and_lie_detector
from prosecutor.dossier2_overfit import run_ablation_and_overfit_torture
from prosecutor.dossier3_reports import (
    audit_macro_and_nt_episodes,
    audit_schizophrenia_and_report_patches,
    audit_stock_rules_core_vs_control,
    interrogate_live_cross_section,
)
from prosecutor.loader import load_macro_market_bundle, load_stock_pool_bundle
from prosecutor.recheck import render_recheck_markdown, run_all_rechecks

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT_DIR = PROJECT_ROOT / "reports" / "prosecutor"


def render_live_check_markdown(live: dict[str, Any]) -> str:
    m = live["macro_summary"]
    lines: list[str] = []
    lines.append(f"# ⚖️ TradingGod 独立检察官・实时信号与持仓质询单（{live['signal_date']}）")
    lines.append("")
    lines.append(
        f"- **各模块宏观输出同屏对质**：`core/v2` = **{m['core_v2_regime']}** "
        f"(A股 `{m['core_v2_a_share_pct']}%` + 全球锚 `{m['core_v2_global_pct']}%` + 现金 `{m['core_v2_cash_pct']}%`) ｜ "
        f"`core/v1` = **`{m['core_v1_state']}`** (国内上限 `{m['core_v1_dom_cap_pct']}%`) ｜ "
        f"全球尾险 = **{m['tail_risk']}** ｜ 平准基金 = **{m['nt_phase']}**"
    )
    lines.append("")

    inds = live.get("indictments") or []
    lines.append(f"## 一、当场抓获的自相矛盾与越线指控（共 {len(inds)} 项）")
    lines.append("")
    if not inds:
        lines.append("- 今日未检测到跨模块硬冲突或持仓红线违约。")
    else:
        lines.append("| 级别 | 质询靶点 | 检察官独立核查事实 |")
        lines.append("| :---: | :--- | :--- |")
        for it in inds:
            badge = "🔴 CRITICAL" if it["severity"] == "CRITICAL" else ("🟠 HIGH" if it["severity"] == "HIGH" else "🟡 MEDIUM")
            lines.append(f"| **{badge}** | **{it['target']}** | {it['finding']} |")
    lines.append("")

    lines.append("## 二、实盘登记持仓逐笔复核（config/holdings.yaml）")
    lines.append("")
    holds = live.get("holdings_verdicts") or []
    if not holds:
        lines.append("- 当前登记空仓。")
    else:
        lines.append("| 标的 (舱位) | 权重% | 成本 → 现价 | 浮盈亏% | 原系统周报判定 | 原系统数据依据 |")
        lines.append("| :--- | :---: | :---: | :---: | :--- | :--- |")
        for h in holds:
            pnl = f"{h['浮盈亏%']:+.1f}%" if h["浮盈亏%"] is not None else "NA"
            lines.append(
                f"| **{h['名称']}** `{h['舱位']}` | `{h['权重%']}%` | {h['成本价']} → {h['现价']} | `{pnl}` | **{h['阶段判定']}** | {h['数据依据']} |"
            )
    lines.append("")
    lines.append(
        f"- **当日晨报精选 Top {len(live['daily_spotlight_names'])}**：`{'、'.join(live['daily_spotlight_names']) or '无'}`"
    )
    lines.append(
        f"- **当日 20D 脱钩领跌警报**：`{'、'.join(live['decoupled_drop_alerts']) or '无'}` ｜ 周报新开条件单：`{live['weekly_conditional_orders_count']}` 条"
    )
    lines.append("")
    return "\n".join(lines)


def render_full_trial_markdown(payload: dict[str, Any]) -> str:
    d3 = payload["dossier3_reports"]
    d1 = payload["dossier1_attribution"]
    d2 = payload["dossier2_overfit"]

    lines: list[str] = []
    lines.append(f"# ⚖️ TradingGod 方法论有效性与独立性检察官・全量实证总裁决书（截至 {payload['as_of']}）")
    lines.append("")
    lines.append(
        "> **庭审顺序**：严格按使用者风险优先级 **卷宗 3（每日晨报/每周周报与场外补丁庭审）→ 卷宗 1（双核归因剥离与搭便车测谎）→ 卷宗 2（四因子消融与参数过拟合酷刑）** 出具纯客观数据裁决。"
    )
    lines.append("")

    # ── DOSSIER 3 ──
    lines.append("## 第一庭（卷宗 3）：每日晨报、每周周报与场外补丁全面庭审")
    lines.append("")
    cs = d3["schizophrenia"]["conflict_stats"]
    lines.append("### 3.1 模块精神分裂率与“场外补丁”入回测真账本")
    lines.append("")
    lines.append(
        f"- **`core/v2` vs `core/v1` 国内仓位冲突**：11 年日均绝对仓位分歧 **`{cs['v2_vs_v1_mean_abs_dom_diff_pct']}%`**；"
        f"国内仓位分歧 `>=20%` 的严重打架交易日高达 **`{cs['v2_vs_v1_severe_conflict_ge20pct_days']}` 天（占比 `{cs['v2_vs_v1_severe_conflict_rate_pct']}%`）**！"
    )
    lines.append(
        f"- **底座持仓 vs 周报 `MA60` 离场直接互搏**：`core/v2` 要求持有 `>5%` 黄金/纳指 ETF，而同日周报 `evaluate_holding_stage` 却判定『跌破 MA60 立即 EXIT 退回现金』的互搏交易日达 **`{cs['global_etf_hold_vs_weekly_ma60_exit_conflict_days']}` 天（占比 `{cs['global_etf_conflict_rate_pct']}%`；黄金 `{cs['gold_conflict_days']}` 天 / 纳指 `{cs['ndx_conflict_days']}` 天）**。"
    )
    lines.append("")
    lines.append("| 回测版本 (2016–2026 T+1) | 全样本年化 | 全样本超额夏普 | 全样本最大回撤 | 2022–2026 年化 | 2022–2026 超额夏普 | 年换手 |")
    lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
    for vname, vm in d3["schizophrenia"]["backtest_2016_2026"].items():
        f_m, o_m = vm["full"], vm["oos"]
        lines.append(
            f"| `{vname}` | `{f_m['annualized_return']*100:+.2f}%` | `{f_m['excess_sharpe']:+.2f}` | "
            f"`{f_m['max_drawdown']*100:.2f}%` | `{o_m['annualized_return']*100:+.2f}%` | `{o_m['excess_sharpe']:+.2f}` | `{f_m['annualized_turnover']:.2f}x` |"
        )
    lines.append("")

    lines.append("### 3.2 宏观红灯、第五维国家队与 `ignition` 去重叠独立事件（True Small-N）尸检")
    lines.append("")
    lines.append("| 信号名称 | 表面触发天数 | **去重叠真实独立事件数 $N$** | 虚增倍数 | 触发后 20D 沪深300均值(胜率) | 触发后 60D 沪深300均值(胜率) | 触发后 60D 创业板均值 |")
    lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
    ep_map = d3["episodes"]
    for sig_key in (
        "TAIL_RISK_RED",
        "TAIL_RISK_CAUTION",
        "CORE_V1_IGNITION_TRIGGER",
        "NT_SOLO_FLOOR",
        "NT_HANDOFF_IGNITION",
        "NT_DISTRIBUTING_INTO_RALLY",
        "NT_COOLING_EXIT",
    ):
        ep = ep_map.get(sig_key)
        if not ep:
            continue
        hs20 = ep["forward_returns"].get("HS300", {}).get("20d", {})
        hs60 = ep["forward_returns"].get("HS300", {}).get("60d", {})
        cy60 = ep["forward_returns"].get("ChiNext", {}).get("60d", {})
        s20 = f"`{hs20.get('mean_pct', 0):+.2f}%` (`{hs20.get('win_rate_pct', 0):.0f}%`)" if hs20.get("n_episodes") else "NA"
        s60 = f"`{hs60.get('mean_pct', 0):+.2f}%` (`{hs60.get('win_rate_pct', 0):.0f}%`)" if hs60.get("n_episodes") else "NA"
        c60 = f"`{cy60.get('mean_pct', 0):+.2f}%`" if cy60.get("n_episodes") else "NA"
        lines.append(
            f"| `{sig_key}` | {ep['raw_active_days']} 天 | **`{ep['independent_episodes']}` 次** | `{ep['inflation_ratio']}x` | {s20} | {s60} | {c60} |"
        )
    lines.append("")

    cl_list = ep_map.get("NT_COST_LINE_FLOOR_TEST") or []
    if cl_list:
        lines.append("#### 平准基金五大宽基“60D 申购成本线 = 政策铁底？”实测穿仓检验")
        lines.append("")
        lines.append("| 旗舰宽基 ETF | 跌破平准60D成本线天数 | **最大向下击穿深度** | 成本线下买入 20D均值(胜率) | 成本线下买入 60D均值(胜率) |")
        lines.append("| :--- | :---: | :---: | :---: | :---: |")
        for cl in cl_list:
            lines.append(
                f"| **{cl['name']}** `{cl['ts_code']}` | {cl['days_below_nt_60d_cost']} 天 | **`{cl['worst_breach_below_nt_cost_pct']:+.2f}%`** | "
                f"`{cl['fwd20d_mean_when_below_cost_pct']}%` (`{cl['fwd20d_win_rate_pct']}%`) | "
                f"`{cl['fwd60d_mean_when_below_cost_pct']}%` (`{cl['fwd60d_win_rate_pct']}%`) |"
            )
        lines.append("")

    # 3.3 Stock rules Core41 vs Control
    sr = d3["stock_rules"]
    hb = sr.get("hindsight_selection_bias") or {}
    lines.append("### 3.3 晨报/周报/体检板 17 条个股硬规则：【钦定 41 股明星池】vs【无偏 140 股对照池】双盲大考")
    lines.append("")
    if hb:
        lines.append(
            f"- **🚨 马后炮选美幸存者偏差实测**：即使不做任何择时选股，2026 年底钦定的 39 只核心股每 20 交易日平均跑赢中证500 **`{hb['core41_baseline_20d_excess_vs_csi500_pct']:+.2f}%`**，"
            f"而无后见之明的 IPO 等距抽样对照池每 20 交易日相对中证500为 **`{hb['control_unbiased_baseline_20d_excess_vs_csi500_pct']:+.2f}%`** —— "
            f"**光靠“事后挑赢家”就凭空注入了约 `{hb['approx_annualized_hindsight_bias_pct']:+.1f}%/年` 的虚假选股 Alpha！**"
        )
    c_diag = sr["core41_rules"].get("_diagnostics") or {}
    lines.append(
        f"- **Mauboussin `term_pe` 主观脆弱性**：仅将人为设定的 `term_pe` 上下浮动 `±20%`，核心池就有 **`{c_diag.get('mauboussin_term_pe_pm20_flip_rate_pct')}%`** 的历史截面直接发生赔率等级跳变！"
    )
    sh_bias = c_diag.get("static_2026_share_count_pe_bias") or {}
    if sh_bias:
        lines.append(
            f"- **静态股本回溯失真**：`stock_health_board.py` 用 2026 最新总股本乘历史未复权股价，在核心池历史截面上导致 **`{sh_bias.get('obs_with_20pct_pe_distortion_pct')}%`** 的样本 PE 失真超过 `20%`（最大失真 `{sh_bias.get('max_pe_distortion_pct')}%`）。"
        )
    lines.append("")
    lines.append("| 规则编号与名称 | 钦定池样本 $N$ | 钦定池 20D超额($t$值/胜率) | **无偏对照池样本 $N$** | **无偏对照池 20D超额($t$值/胜率)** | **无偏池 60D超额** | **无偏池5%左尾** |")
    lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
    ctrl_rules = sr.get("control_unbiased_rules") or {}
    for rkey, c_val in sr["core41_rules"].items():
        if rkey.startswith("_"):
            continue
        u_val = ctrl_rules.get(rkey, {})
        c_str = (
            f"`{c_val['date_ew_ex20_pct']:+.2f}%` (`t={c_val['t_stat_20d']:+.2f}`, `{c_val['win_rate_ex20_pct']:.0f}%`)"
            if c_val.get("n_obs")
            else "N=0"
        )
        u_str = (
            f"**`{u_val['date_ew_ex20_pct']:+.2f}%`** (`t={u_val['t_stat_20d']:+.2f}`, `{u_val['win_rate_ex20_pct']:.0f}%`)"
            if u_val.get("n_obs")
            else "N=0"
        )
        u60 = f"`{u_val['date_ew_ex60_pct']:+.2f}%`" if u_val.get("n_obs") else "—"
        ul5 = f"`{u_val['p05_left_tail_20d_pct']:+.1f}%`" if u_val.get("n_obs") else "—"
        lines.append(
            f"| `{rkey}` | {c_val.get('n_obs', 0)} | {c_str} | {u_val.get('n_obs', 0)} | {u_str} | {u60} | {ul5} |"
        )
    lines.append("")

    # ── DOSSIER 1 ──
    lines.append("## 第二庭（卷宗 1）：双核底座归因剥离与“搭便车”测谎仪")
    lines.append("")
    sa_f = d1["sleeve_attribution"]["full_2016_2026"]
    sa_o = d1["sleeve_attribution"]["oos_2022_2026"]
    lines.append(
        f"- **2016–2026 收益贡献拆解**：A 股四宽基年均贡献 **`{sa_f['a_share_sleeve_ann_contrib_pct']:+.2f}%`**（占总毛收益 **`{sa_f['a_share_share_of_return_pct']}%`**），"
        f"**海外黄金+纳指贡献 `{sa_f['gold_etf_ann_contrib_pct'] + sa_f['nasdaq_etf_ann_contrib_pct']:+.2f}%/年`（占总毛收益高达 `{sa_f['global_gold_ndx_share_of_return_pct']}%`）**！"
    )
    lines.append(
        f"- **2022–2026 所谓 OOS 高夏普真相**：该 5 年里 A 股舱年均贡献仅 **`{sa_o['a_share_sleeve_ann_contrib_pct']:+.2f}%`**（仅占 **`{sa_o['a_share_share_of_return_pct']}%`**），"
        f"而**黄金+纳指年均贡献 `{sa_o['global_gold_ndx_ann_contrib_pct']:+.2f}%`（占全部毛收益的 `{sa_o['global_gold_ndx_share_of_return_pct']}%`）**！"
    )
    lines.append("")
    lines.append("| 对照组合 / 剥离实验 | 2016–2026 年化 | 全样本超额夏普 | 全样本最大回撤 | 2022–2026 年化 | 2022–2026 超额夏普 | 年换手 |")
    lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
    for bname, bm in d1["benchmarks_comparison"].items():
        f_m, o_m = bm["full"], bm["oos"]
        lines.append(
            f"| `{bname}` | `{f_m['annualized_return']*100:+.2f}%` | `{f_m['excess_sharpe']:+.2f}` | "
            f"`{f_m['max_drawdown']*100:.2f}%` | `{o_m['annualized_return']*100:+.2f}%` | `{o_m['excess_sharpe']:+.2f}` | `{f_m['annualized_turnover']:.2f}x` |"
        )
    st_m = d1["overseas_zero_alpha_stress_test"]
    lines.append(
        f"| `Stress_If_Gold_NDX_Return_1.8Pct_CashRate` | `{st_m['full']['annualized_return']*100:+.2f}%` | `{st_m['full']['excess_sharpe']:+.2f}` | "
        f"`{st_m['full']['max_drawdown']*100:.2f}%` | `{st_m['oos']['annualized_return']*100:+.2f}%` | `{st_m['oos']['excess_sharpe']:+.2f}` | `{st_m['full']['annualized_turnover']:.2f}x` |"
    )
    lines.append("")
    pl = d1["timing_placebo_test"]
    lines.append(
        f"- **1,000 次分块随机相位择时测谎（Block-Bootstrap Placebo）**：保持完全相同的仓位分布与换手结构但随机错位时间轴后，"
        f"双核组合随机中位数超额夏普已有 **`{pl['dual_core_placebo_median_ex_sharpe']:+.3f}`**（中位年化 **`{pl['dual_core_placebo_median_ann_ret_pct']:+.2f}%`**），"
        f"原策略实际夏普 `{pl['dual_core_actual_ex_sharpe']:+.3f}` 的动态择时 $p$-value = **`{pl['dual_core_timing_p_value']}`**；"
        f"剥离海外后的**纯 A 股四因子择时**实际夏普 `{pl['pure_a_actual_ex_sharpe']:+.3f}` vs 随机中位数 `{pl['pure_a_placebo_median_ex_sharpe']:+.3f}`，择时 $p$-value = **`{pl['pure_a_timing_p_value']}`**。"
    )
    lines.append("")

    # ── DOSSIER 2 ──
    lines.append("## 第三庭（卷宗 2）：四因子消融与 16+ 魔法参数过拟合酷刑测试")
    lines.append("")
    lines.append("### 2.1 分因子消融矩阵（同时观察双核总账 vs 纯 A 股真账）")
    lines.append("")
    lines.append("| 消融实验 | 双核全样本年化 | 双核超额夏普 | 双核最大回撤 | **纯A股全样本年化** | **纯A股超额夏普** | **纯A股最大回撤** |")
    lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
    for aname, am in d2["factor_ablations"].items():
        dc_f, pa_f = am["dual_core_full"], am["pure_a_full"]
        lines.append(
            f"| `{aname}` | `{dc_f['annualized_return']*100:+.2f}%` | `{dc_f['excess_sharpe']:+.2f}` | `{dc_f['max_drawdown']*100:.2f}%` | "
            f"**`{pa_f['annualized_return']*100:+.2f}%`** | **`{pa_f['excess_sharpe']:+.2f}`** | **`{pa_f['max_drawdown']*100:.2f}%`** |"
        )
    lines.append("")

    mc = d2["monte_carlo_perturbation"]
    va = d2["valuation_anchor_audit"]
    lines.append("### 2.2 200 次 ±25% 全参数联合抖动酷刑与 2005 泡沫估值锚偏差")
    lines.append("")
    lines.append(
        f"- **蒙特卡洛 ±25% 联合参数扰动（200 组）**：全样本超额夏普 `[P05, P50, P95]` = **`{mc['mc_full_ex_sharpe_p05_p50_p95']}`** "
        f"（原默认参数 `{mc['baseline_full_ex_sharpe']}` 位于扰动分布的 **`{mc['baseline_percentile_in_mc_full']}%` 分位**）；"
        f"纯 A 股超额夏普 `[P05, P50, P95]` = **`{mc['mc_pure_a_ex_sharpe_p05_p50_p95']}`**（默认参数位于 **`{mc['baseline_percentile_in_mc_pure_a']}%` 分位**）；"
        f"2022–2026 OOS 夏普默认参数位于扰动分布的 **`{mc['baseline_percentile_in_mc_oos']}%` 分位**。"
    )
    lines.append(
        f"- **2005 大泡沫估值锚偏差**：因 `ALL_A` 估值从 2005（含 2007 百倍 PE 泡沫）起算而 `ERP` 从 2015 起算，2016–2026 全 A 平均估值分位被压低在 `{va['mean_alla_pe_pct_from_2005']}`；"
        f"若统一对齐为 2014 起算，全 A 平均分位升至 `{va['mean_alla_pe_pct_from_2014']}`，`2026-12-30` 当日 `S_odds` 从 `{va['latest_2026_12_30_S_odds_2005_vs_2014'][0]}` 变为 `{va['latest_2026_12_30_S_odds_2005_vs_2014'][1]}`，"
        f"A 股目标敞口从 `{va['latest_2026_12_30_a_exp_2005_vs_2014'][0]}` 变为 `{va['latest_2026_12_30_a_exp_2005_vs_2014'][1]}`。"
    )
    lines.append("")
    return "\n".join(lines)


def cmd_build_control(args: argparse.Namespace) -> int:
    build_control_pool(
        Path(args.db),
        start=args.start,
        end=args.end,
        with_financials=not args.no_fin,
    )
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    live = interrogate_live_cross_section(as_of_str=args.as_of)
    md = render_live_check_markdown(live)
    print(md)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = live["as_of"].replace("-", "")
    out_md = out_dir / f"check_{tag}.md"
    out_json = out_dir / f"check_{tag}.json"
    out_md.write_text(md, encoding="utf-8")
    out_json.write_text(json.dumps(live, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[PROSECUTOR] Live check saved -> {out_md}")
    return 0


def cmd_trial(args: argparse.Namespace) -> int:
    t0 = time.time()
    print(f"[PROSECUTOR] Loading strictly PIT market & stock bundles (as_of={args.as_of})...", flush=True)
    bundle = load_macro_market_bundle(as_of=args.as_of)
    core_pool = load_stock_pool_bundle("core41", as_of=args.as_of)
    ctrl_pool: Optional[ Any ] = None
    if Path(args.control_db).exists() and not args.skip_control:
        ctrl_pool = load_stock_pool_bundle(
            "control", as_of=args.as_of, control_db_path=Path(args.control_db)
        )
        print(f"[PROSECUTOR] Loaded unbiased control pool ({len(ctrl_pool.meta)} stocks).", flush=True)

    print("[PROSECUTOR] Opening Trial 1/3 -> Dossier 3 (Daily/Weekly Reports, Patches & Blind Rule Trial)...", flush=True)
    schiz = audit_schizophrenia_and_report_patches(bundle, core_pool)
    episodes = audit_macro_and_nt_episodes(bundle)
    stock_rules = audit_stock_rules_core_vs_control(bundle, core_pool, ctrl_pool)
    live_check = interrogate_live_cross_section(as_of_str=args.as_of)

    print("[PROSECUTOR] Opening Trial 2/3 -> Dossier 1 (Dual-Core Attribution & Free-Rider Lie Detector)...", flush=True)
    d1 = run_attribution_and_lie_detector(bundle, n_placebo_trials=args.placebo_trials)

    print("[PROSECUTOR] Opening Trial 3/3 -> Dossier 2 (Factor Ablation & 200x Parameter Overfit Torture)...", flush=True)
    d2 = run_ablation_and_overfit_torture(bundle, n_mc_trials=args.mc_trials)

    payload = {
        "as_of": args.as_of,
        "elapsed_sec": round(time.time() - t0, 1),
        "dossier3_reports": {
            "schizophrenia": schiz,
            "episodes": episodes,
            "stock_rules": stock_rules,
            "live_check": live_check,
        },
        "dossier1_attribution": d1,
        "dossier2_overfit": d2,
    }

    md = render_full_trial_markdown(payload) + "\n---\n\n" + render_live_check_markdown(live_check)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = args.as_of.replace("-", "")
    md_path = out_dir / f"verdict_{tag}.md"
    json_path = out_dir / f"verdict_{tag}.json"
    md_path.write_text(md, encoding="utf-8")
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    print(md)
    print(f"[PROSECUTOR] Full trial completed in {payload['elapsed_sec']}s -> {md_path}")
    return 0


def cmd_recheck(args: argparse.Namespace) -> int:
    rep = run_all_rechecks(as_of_str=args.as_of)
    md = render_recheck_markdown(rep)
    print(md)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = args.as_of.replace("-", "")
    out_md = out_dir / f"recheck_{tag}.md"
    out_json = out_dir / f"recheck_{tag}.json"
    out_md.write_text(md, encoding="utf-8")
    out_json.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[PROSECUTOR] Recheck saved -> {out_md}")
    if args.strict and not rep["all_passed"]:
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="prosecutor",
        description="TradingGod Independent Methodology Validity & Independence Prosecutor",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_ctrl = sub.add_parser("build-control", help="Build unbiased IPO-stratified A-share control pool")
    p_ctrl.add_argument("--db", default=str(DEFAULT_CONTROL_DB))
    p_ctrl.add_argument("--start", default="2016-01-01")
    p_ctrl.add_argument("--end", default="2026-12-31")
    p_ctrl.add_argument("--no-fin", action="store_true")
    p_ctrl.set_defaults(func=cmd_build_control)

    p_chk = sub.add_parser("check", help="Run daily/weekly report & holdings live interrogation")
    p_chk.add_argument("--as-of", default="2026-12-30")
    p_chk.add_argument("--out-dir", default=str(DEFAULT_REPORT_DIR))
    p_chk.set_defaults(func=cmd_check)

    p_tr = sub.add_parser("trial", help="Run full Dossier 3 -> 1 -> 2 empirical prosecution suite")
    p_tr.add_argument("--as-of", default="2026-12-30")
    p_tr.add_argument("--control-db", default=str(DEFAULT_CONTROL_DB))
    p_tr.add_argument("--skip-control", action="store_true")
    p_tr.add_argument("--placebo-trials", type=int, default=1000)
    p_tr.add_argument("--mc-trials", type=int, default=200)
    p_tr.add_argument("--out-dir", default=str(DEFAULT_REPORT_DIR))
    p_tr.set_defaults(func=cmd_trial)

    p_rc = sub.add_parser("recheck", help="Run RX-01..RX-06 automated remediation efficacy verification")
    p_rc.add_argument("--as-of", default="2026-12-30")
    p_rc.add_argument("--strict", action="store_true", help="Exit with code 1 unless all RX checks pass")
    p_rc.add_argument("--out-dir", default=str(DEFAULT_REPORT_DIR))
    p_rc.set_defaults(func=cmd_recheck)
    return p


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)
