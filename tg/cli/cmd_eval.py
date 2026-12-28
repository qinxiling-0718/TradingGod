"""`tg eval` commands."""

from __future__ import annotations

import argparse
import json
from datetime import date

from tg.evolution import ledger
from tg.kernel.asof import AsOf
from tg.kernel.config import load_settings
from tg.kernel.evaluation import evaluate_core, evaluate_trend
from tg.kernel.regime import latest_four_factor_dashboard, latest_regime_snapshot
from tg.kernel.store import DuckDBStore


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("eval", help="evaluation and regime diagnostic commands")
    commands = parser.add_subparsers(dest="eval_command", required=True)

    run_parser = commands.add_parser("run", help="run a walk-forward evaluation")
    run_parser.add_argument("--desk", default="core", choices=["core", "trend", "growth"])
    run_parser.add_argument("--artifact", default="v2")
    run_parser.add_argument("--start", default=None)
    run_parser.add_argument("--end", default=None)
    run_parser.add_argument("--oos-start", default=None)
    run_parser.add_argument("--as-of", dest="eval_as_of", default=None)
    run_parser.add_argument("--etf-only", action="store_true", help="evaluate ETF-only core without stocks")
    run_parser.add_argument("--no-save", action="store_true")
    run_parser.set_defaults(func=run_eval)

    dash_parser = commands.add_parser(
        "dashboard",
        help="show daily #1 4-Factor Big-Cycle Dashboard + Dual-Core Base weights",
    )
    dash_parser.add_argument("--as-of", dest="dash_as_of", default=None)
    dash_parser.set_defaults(func=run_dashboard)

    regime_parser = commands.add_parser(
        "regime", help="show legacy 4-pillar institutional liquidity and market state"
    )
    regime_parser.add_argument("--as-of", dest="regime_as_of", default=None)
    regime_parser.set_defaults(func=run_regime)


def _print_metrics(result) -> None:
    metrics = result.metrics
    for bucket in ("full", "is", "oos"):
        values = metrics.get(bucket, {})
        ex_sh = values.get("excess_sharpe", values.get("sharpe", 0))
        extra = ""
        if "avg_exposure" in values:
            extra = f" Exp={values.get('avg_exposure', 0):.0%}"
        print(
            f"  {bucket:>4}: AnnRet={values.get('annualized_return', 0):+.1%} "
            f"ExSharpe={ex_sh:+.2f} "
            f"MaxDD={values.get('max_drawdown', 0):.1%} "
            f"Turnover={values.get('annualized_turnover', 0):.1f}x "
            f"Excess={values.get('annualized_excess', 0):+.1%}{extra}"
        )
    print("  regimes:")
    for name, values in metrics.get("regimes", {}).items():
        count_key = "days" if "days" in values else "weeks"
        sh_key = "excess_sharpe" if "excess_sharpe" in values else "sharpe"
        print(
            f"    {name:<10} {count_key}={values.get(count_key, 0):>4} "
            f"AnnRet={values.get('annualized_return', 0):+.1%} "
            f"Sharpe={values.get(sh_key, 0):+.2f}"
        )
    if "latest_allocation" in metrics:
        print(
            f"  latest ({metrics.get('data_end')}, state={str(metrics.get('latest_state')).upper()}, "
            f"cash={metrics.get('latest_cash', 0):.1%}):"
        )
        for item in metrics["latest_allocation"]:
            print(
                f"    {item['ts_code']} {item['name']:<10s} [{item['bucket']:<18s}] "
                f"{item['weight']:5.1%} ({item['reason']})"
            )


def run_eval(args, store: DuckDBStore) -> int:
    if args.desk == "growth":
        print("growth desk evaluation is not implemented yet")
        return 1

    settings = load_settings().get("evaluation", {})
    if args.desk == "core":
        start = date.fromisoformat(args.start or "2016-01-01")
        end = date.fromisoformat(args.end or date.today().isoformat())
        oos_start = date.fromisoformat(args.oos_start or "2022-01-01")
        as_of = AsOf.parse(args.eval_as_of or args.as_of or end)
        result = evaluate_core(
            store,
            as_of=as_of,
            artifact=args.artifact,
            start=start,
            end=end,
            oos_start=oos_start,
            etf_only=args.etf_only,
        )
    else:
        start = date.fromisoformat(args.start or settings.get("start", "2015-01-01"))
        end = date.fromisoformat(args.end or settings.get("end", "2026-05-29"))
        oos_start = date.fromisoformat(
            args.oos_start or settings.get("oos_start", "2023-01-01")
        )
        as_of = AsOf.parse(args.eval_as_of or args.as_of or end)
        result = evaluate_trend(
            store,
            as_of=as_of,
            artifact=args.artifact,
            start=start,
            end=end,
            oos_start=oos_start,
        )

    if getattr(args, "json", False):
        print(json.dumps(result.metrics, ensure_ascii=False, indent=2, default=str))
    else:
        print(
            f"desk={result.desk} artifact={result.artifact_id} "
            f"hash={result.artifact_hash} dataset_version={result.dataset_version}"
        )
        _print_metrics(result)

    if not args.no_save:
        experiment_id = ledger.save_experiment(store, result)
        print(f"experiment={experiment_id}")
    return 0


def run_regime(args, store: DuckDBStore) -> int:
    as_of = AsOf.parse(args.regime_as_of or args.as_of or date.today())
    snap = latest_regime_snapshot(store, as_of)
    if getattr(args, "json", False):
        print(json.dumps(snap, ensure_ascii=False, indent=2))
        return 0
    if snap.get("status") != "ok":
        print(f"regime status={snap.get('status')} as_of={snap.get('as_of')}")
        return 1
    p = snap["pillars"]
    print(
        f"Regime as_of={snap['as_of']} (signal_date={snap['signal_date']}): "
        f"STATE={snap['state'].upper()} trigger={snap['trigger']} "
        f"crowded_warning={snap['crowded_warning']} ign_days_left={snap['ignition_days_left']}"
    )
    print(
        f"  Trend      : >20d={p['trend']['above20']} >60d={p['trend']['above60']} "
        f">120d={p['trend']['above120']} >200d={p['trend']['above200']} "
        f"style(CYB/Div)={p['trend']['style_cyb_vs_div_ema']} rsrs={p['trend']['rsrs']}"
    )
    print(
        f"  Breadth 31 : >20d={p['breadth_31sw']['breadth20']} >50d={p['breadth_31sw']['breadth50']} "
        f"EMA10={p['breadth_31sw']['breadth50_ema10']} >200d={p['breadth_31sw']['breadth200']} "
        f"drop20={p['breadth_31sw']['breadth50_drop20']}"
    )
    print(
        f"  Liquidity  : vol_5v60={p['liquidity']['liq_fast_5v60']} "
        f"vol_20v120={p['liquidity']['liq_med_20v120']} "
        f"margin_20d={p['liquidity']['margin_imp20']} margin_60d={p['liquidity']['margin_imp60']}"
    )
    print(f"  Volatility : vol_pct_252d={p['volatility']['vol_pct_252d']}")
    return 0


def run_dashboard(args, store: DuckDBStore) -> int:
    as_of = AsOf.parse(args.dash_as_of or args.as_of or date.today())
    dash = latest_four_factor_dashboard(store, as_of)
    if getattr(args, "json", False):
        print(json.dumps(dash, ensure_ascii=False, indent=2))
        return 0
    if dash.get("status") != "ok":
        print(f"dashboard status={dash.get('status')} as_of={dash.get('as_of')}")
        return 1

    f = dash["factors"]
    d = dash["diagnostics"]
    p = dash["policy"]
    alloc = dash["dual_core_allocation"]

    print(
        f"=== TradingGod 每日第1块看板：五维大周期温度计 (as_of={dash['as_of']}, 信号日={dash['signal_date']}) ==="
    )
    print(
        f"  大周期状态 : {dash.get('regime_cn', dash['regime_label'])} ({dash['regime_label']}) — {dash.get('regime_desc', '')}"
    )
    print(
        f"  两融门禁   : {dash.get('margin_gate_cn', dash['margin_gate'])} ({dash['margin_gate']}) — {dash.get('margin_gate_desc', '')}"
    )
    print(
        f"  账户红线   : 宽基ETF严格1.0x禁融 | A股本金上限 {p['a_share_principal_cap']:.0%}"
    )
    print("  [前四维连续大周期评分 (0.00 -> 1.00)]")
    print(
        f"    1. 右侧慢趋势 S_trend = {f['S_trend']:.2f} "
        f"(沪深300={f['s_hs_trend']:.2f}, 创业板={f['s_cyb_trend']:.2f}, 31行业宽度={f['s_breadth']:.2f})"
    )
    print(
        f"    2. 左侧赔率分 S_odds  = {f['S_odds']:.2f} "
        f"(估值便宜={f['val_cheap']:.2f}, 缩量出清={f['vol_cleared']:.2f}, 深跌回撤={f['deep_dd']:.2f})"
    )
    print(
        f"    3. 顶部刹车分 S_brake = {f['S_brake']:.2f} "
        f"(成交/年峰={d['amt_vs_peak']}, TMT/年峰={d['tmt_vs_peak']}, TMT相对拥挤={d['tmt_rel_crowding']}x)"
    )
    print(
        f"    4. 风格温度计 S_style = {f['S_style']:.2f} (0.00=红利防守, 1.00=成长进攻)"
    )
    print(
        f"    * 全球稳定锚  S_gold  = {f['S_gold']:.2f} (黄金) | S_ndx = {f['S_ndx']:.2f} (纳指)"
    )
    nt = dash.get("national_team") or {}
    if nt.get("status") == "ok":
        fl = nt["flows_yi"]
        vp = nt["volume_proxy"]
        mb = nt["second_baton_margin_yi"]
        src_cn = "官方交易所份额" if nt["share_source"] == "official_exchange_shares" else "成交量备用通道(份额缺失)"
        print(
            f"  [第五维：平准基金/国家队节奏] {nt.get('nt_phase_cn', nt['nt_phase'])} ({nt['nt_phase']}) "
            f"| 降温红灯={'是' if nt['nt_cooling_alert'] else '否'} | 数据源={src_cn}"
        )
        print(
            f"    宽基净申赎(亿)   : 5日={fl['broad_5d']} | 20日={fl['broad_20d']} | 60日={fl['broad_60d']} "
            f"(沪深300={fl['hs300_20d']}, 科创={fl['star_20d']}, 创业板={fl['chinext_20d']}) "
            f"| 旗舰库容水位={nt['flagship_watermark_pct']}%"
        )
        print(
            f"    成交指纹(防隐藏) : 5日量脉冲={vp['vol_pulse_5d']}x | 下跌日20日脉冲={vp['down_day_vol_pulse_20d']}x "
            f"| ETF占全市场={vp['etf_mkt_share_pct']}% | 第二棒上交所两融(5D/20D)={mb['sse_margin_5d']}/{mb['sse_margin_20d']}亿"
        )
        print(f"    状态解读         : {nt['note']}")
    print(
        f"  [估值与结构诊断] 全A_PE分位={d['alla_pe_pct']} 创业板_PE分位={d['cyb_pe_pct']} "
        f"沪深300_ERP={d['hs300_erp_pct']}% 50日宽度EMA={d['b50_ema']} 创业板1年回撤={d['cyb_dd252']}"
    )
    print(
        f"  [双核底座目标仓位] A股={alloc['a_share_total']:.1%} "
        f"(引擎原始={alloc['a_share_engine_exposure']:.1%} x 上限{p['a_share_principal_cap']:.0%}) | "
        f"全球锚={alloc['global_anchor_total']:.1%} | 现金={alloc['cash']:.1%}"
    )
    for item in alloc["a_share_sleeves"]:
        print(f"    [A股仓位] {item['ts_code']} {item['name']:<10s} : {item['weight']:5.1%}")
    for item in alloc["global_anchor_sleeves"]:
        print(f"    [全球锚 ] {item['ts_code']} {item['name']:<10s} : {item['weight']:5.1%}")
    print(f"    [现金   ] {'CASH':<20s} : {alloc['cash']:5.1%}")
    return 0
