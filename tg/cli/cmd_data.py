"""`tg data` commands."""

from __future__ import annotations

import argparse
import json

from tg.kernel.audit import audit_all, audit_dataset, format_audit
from tg.kernel.catalog import init_kernel, refresh_catalog, register_dataset
from tg.kernel.contracts import DATASETS
from tg.kernel.store import DuckDBStore


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("data", help="data kernel commands")
    commands = parser.add_subparsers(dest="data_command", required=True)

    init_parser = commands.add_parser("init", help="create canonical tables")
    init_parser.set_defaults(func=run_init)

    audit_parser = commands.add_parser("audit", help="audit dataset freshness and quality")
    audit_parser.add_argument("--dataset", default=None)
    audit_parser.set_defaults(func=run_audit)

    migrate_parser = commands.add_parser("migrate", help="migrate legacy DuckDB tables")
    migrate_parser.add_argument("--source-table", default=None)
    migrate_parser.add_argument("--target", default=None)
    migrate_parser.add_argument("--all", action="store_true")
    migrate_parser.add_argument("--dry-run", action="store_true")
    migrate_parser.set_defaults(func=run_migrate)

    ingest_parser = commands.add_parser("ingest", help="fetch live data from Tushare/AKShare")
    ingest_parser.add_argument("--source", default=None, choices=["tushare", "akshare"])
    ingest_parser.add_argument("--dataset", default=None)
    ingest_parser.add_argument("--start", default="2015-01-01")
    ingest_parser.add_argument("--end", default=None)
    ingest_parser.add_argument("--universe", default="core", choices=["core", "ai", "all"])
    ingest_parser.add_argument("--codes", default=None, help="comma-separated ts_codes")
    ingest_parser.add_argument("--limit", type=int, default=None)
    ingest_parser.add_argument("--dry-run", action="store_true")
    ingest_parser.add_argument("--all", action="store_true")
    ingest_parser.set_defaults(func=run_ingest)

    reports_parser = commands.add_parser(
        "reports", help="fetch latest broker research reports for an A-share stock"
    )
    reports_parser.add_argument("code", help="stock code, e.g. 601899 or 601899.SH")
    reports_parser.add_argument("--keyword", default=None, help="optional keyword filter")
    reports_parser.add_argument("--latest", type=int, default=10, help="number of reports to show")
    reports_parser.set_defaults(func=run_reports)


def run_init(args, store: DuckDBStore) -> int:
    init_kernel(store)
    refresh_catalog(store)
    print(f"initialized {len(DATASETS)} canonical datasets")
    return 0


def run_audit(args, store: DuckDBStore) -> int:
    if args.dataset:
        if args.dataset not in DATASETS:
            print(f"unknown canonical dataset: {args.dataset}")
            return 1
        rows = [audit_dataset(store, args.dataset)]
    else:
        rows = audit_all(store)

    if getattr(args, "json", False):
        print(json.dumps(rows, ensure_ascii=False, default=str, indent=2))
    else:
        print(format_audit(rows))
    return 0


def run_migrate(args, store: DuckDBStore) -> int:
    from tg.ingest.migrate_legacy import (
        SOURCE_TO_TARGET,
        TARGET_TO_MIGRATION,
        migrate_all,
        migrate_source,
        migrate_target,
    )

    if args.all:
        results = migrate_all(store, dry_run=args.dry_run)
        if not args.dry_run:
            for target in TARGET_TO_MIGRATION:
                register_dataset(store, target)
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0

    if not args.source_table and not args.target:
        print("pass --source-table, --target, or --all")
        return 1

    target = args.target
    if args.source_table:
        target = target or SOURCE_TO_TARGET.get(args.source_table)
        if not target:
            print(f"unknown source table: {args.source_table}")
            return 1
        frame = migrate_source(
            store, args.source_table, target=target, dry_run=args.dry_run
        )
    else:
        frame = migrate_target(store, target, dry_run=args.dry_run)

    if not args.dry_run:
        register_dataset(store, target)
    print(
        json.dumps(
            {
                "target": target,
                "rows": len(frame),
                "dry_run": args.dry_run,
            },
            ensure_ascii=False,
        )
    )
    return 0


def run_ingest(args, store: DuckDBStore) -> int:
    from tg.ingest.live import ingest_all, ingest_dataset

    if args.all:
        results = ingest_all(
            store,
            start=args.start,
            end=args.end,
            universe=args.universe,
            limit=args.limit,
            dry_run=args.dry_run,
        )
    else:
        if not args.dataset:
            print("pass --dataset or --all")
            return 1
        results = {
            args.dataset: ingest_dataset(
                store,
                args.dataset,
                source=args.source,
                start=args.start,
                end=args.end,
                universe=args.universe,
                limit=args.limit,
                codes=args.codes,
                dry_run=args.dry_run,
            )
        }
    print(json.dumps(results, ensure_ascii=False, indent=2, default=str))
    return 0


def run_reports(args, store: DuckDBStore) -> int:
    from tg.ingest.reports import fetch_stock_reports, format_report_summary

    summary = fetch_stock_reports(
        args.code, keyword=args.keyword, limit=args.latest
    )
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "symbol": summary.symbol,
                    "total": summary.total,
                    "top_institutions": summary.top_institutions,
                    "rating_counts": summary.rating_counts,
                    "reports": summary.reports.to_dict("records"),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(format_report_summary(summary))
    return 0
