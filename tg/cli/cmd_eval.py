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
        f"=== TradingGod Daily #1 Dashboard (as_of={dash['as_of']}, signal_date={dash['signal_date']}) ==="
    )
    print(
        f"  REGIME = {dash['regime_label']} | MARGIN_GATE = {dash['margin_gate']} "
        f"(Broad ETF Margin: OFF | A-Share Cap: {p['a_share_principal_cap']:.0%})"
    )
    print("  [4-Factor Big-Cycle Scores (0.00 -> 1.00)]")
    print(
        f"    1. Slow Trend  S_trend = {f['S_trend']:.2f} "
        f"(HS300={f['s_hs_trend']:.2f}, CYB={f['s_cyb_trend']:.2f}, Breadth={f['s_breadth']:.2f})"
    )
    print(
        f"    2. Left Odds   S_odds  = {f['S_odds']:.2f} "
        f"(ValCheap={f['val_cheap']:.2f}, VolClear={f['vol_cleared']:.2f}, DeepDD={f['deep_dd']:.2f})"
    )
    print(
        f"    3. Top Brake   S_brake = {f['S_brake']:.2f} "
        f"(Amt/Pk={d['amt_vs_peak']}, TMT/Pk={d['tmt_vs_peak']}, TMTRel={d['tmt_rel_crowding']}x)"
    )
    print(
        f"    4. Macro Style S_style = {f['S_style']:.2f} (0.00=Dividend, 1.00=Growth)"
    )
    print(
        f"    5. Global Anch S_gold  = {f['S_gold']:.2f} | S_ndx = {f['S_ndx']:.2f}"
    )
    print(
        f"  [Valuation & Structure] AllA_PE_Pct={d['alla_pe_pct']} CYB_PE_Pct={d['cyb_pe_pct']} "
        f"HS300_ERP={d['hs300_erp_pct']}% B50_EMA={d['b50_ema']} CYB_DD252={d['cyb_dd252']}"
    )
    print(
        f"  [Dual-Core Base Allocation] A-Share={alloc['a_share_total']:.1%} "
        f"(Engine={alloc['a_share_engine_exposure']:.1%} x Cap {p['a_share_principal_cap']:.0%}) | "
        f"Global={alloc['global_anchor_total']:.1%} | CASH={alloc['cash']:.1%}"
    )
    for item in alloc["a_share_sleeves"]:
        print(f"    [A-Share] {item['ts_code']} {item['name']:<10s} : {item['weight']:5.1%}")
    for item in alloc["global_anchor_sleeves"]:
        print(f"    [Global ] {item['ts_code']} {item['name']:<10s} : {item['weight']:5.1%}")
    print(f"    [Cash   ] {'CASH':<20s} : {alloc['cash']:5.1%}")
    return 0
