"""Unified `tg` CLI."""

from __future__ import annotations

import argparse
import sys

from tg.cli import cmd_agent, cmd_data, cmd_eval, cmd_evolve, cmd_schedule
from tg.kernel.config import db_path
from tg.kernel.store import DuckDBStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tg", description="TradingGod kernel CLI")
    parser.add_argument("--db", default=None, help="DuckDB path override")
    parser.add_argument("--as-of", default=None, help="point-in-time date (YYYY-MM-DD)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")

    subparsers = parser.add_subparsers(dest="command", required=True)
    cmd_data.register(subparsers)
    cmd_eval.register(subparsers)
    cmd_evolve.register(subparsers)
    cmd_agent.register(subparsers)
    cmd_schedule.register(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    store = DuckDBStore(db_path(args.db))
    try:
        return int(args.func(args, store) or 0)
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
