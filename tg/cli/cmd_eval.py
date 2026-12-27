"""`tg eval` commands."""

from __future__ import annotations

import argparse
import json
from datetime import date

from tg.evolution import ledger
from tg.kernel.asof import AsOf
from tg.kernel.config import load_settings
from tg.kernel.evaluation import evaluate_trend
from tg.kernel.store import DuckDBStore


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("eval", help="evaluation commands")
    commands = parser.add_subparsers(dest="eval_command", required=True)

    run_parser = commands.add_parser("run", help="run a walk-forward evaluation")
    run_parser.add_argument("--desk", default="trend", choices=["trend", "growth"])
    run_parser.add_argument("--artifact", default="v0")
    run_parser.add_argument("--start", default=None)
    run_parser.add_argument("--end", default=None)
    run_parser.add_argument("--oos-start", default=None)
    run_parser.add_argument("--as-of", dest="eval_as_of", default=None)
    run_parser.add_argument("--no-save", action="store_true")
    run_parser.set_defaults(func=run_eval)


def _print_metrics(result) -> None:
    metrics = result.metrics
    for bucket in ("full", "is", "oos"):
        values = metrics.get(bucket, {})
        print(
            f"  {bucket:>4}: Sharpe={values.get('sharpe', 0):+.2f} "
            f"AnnRet={values.get('annualized_return', 0):+.1%} "
            f"MaxDD={values.get('max_drawdown', 0):.1%} "
            f"Turnover={values.get('annualized_turnover', 0):.1f}x "
            f"Excess={values.get('annualized_excess', 0):+.1%}"
        )
    print("  regimes:")
    for name, values in metrics.get("regimes", {}).items():
        print(
            f"    {name:<10} weeks={values.get('weeks', 0):>3} "
            f"Sharpe={values.get('sharpe', 0):+.2f}"
        )


def run_eval(args, store: DuckDBStore) -> int:
    if args.desk != "trend":
        print("growth desk evaluation is not implemented yet")
        return 1

    settings = load_settings().get("evaluation", {})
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
            f"artifact={result.artifact_id} hash={result.artifact_hash} "
            f"dataset_version={result.dataset_version}"
        )
        _print_metrics(result)

    if not args.no_save:
        experiment_id = ledger.save_experiment(store, result)
        print(f"experiment={experiment_id}")
    return 0
