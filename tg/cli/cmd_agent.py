"""`tg agent` commands."""

from __future__ import annotations

import argparse
import json
from datetime import date

from tg.agents import runtime
from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("agent", help="agent role commands")
    commands = parser.add_subparsers(dest="agent_command", required=True)

    list_parser = commands.add_parser("list", help="list registered roles")
    list_parser.set_defaults(func=run_list)

    run_parser = commands.add_parser("run", help="run one role")
    run_parser.add_argument("--role", required=True)
    run_parser.add_argument("--as-of", dest="agent_as_of", default=None)
    run_parser.set_defaults(func=run_role)

    memo_parser = commands.add_parser("memo", help="run a desk PM memo")
    memo_parser.add_argument("--desk", required=True, choices=["trend", "growth"])
    memo_parser.add_argument("--as-of", dest="agent_as_of", default=None)
    memo_parser.set_defaults(func=run_memo)


def _as_of(args) -> AsOf:
    return AsOf.parse(args.agent_as_of or args.as_of or date.today())


def run_list(args, store: DuckDBStore) -> int:
    roles = runtime.list_roles()
    if getattr(args, "json", False):
        print(json.dumps(roles, ensure_ascii=False, indent=2))
    else:
        for role in roles:
            print(
                f"{role['name']:<28} {role.get('desk', ''):<10} "
                f"{str(role.get('skill') or '-'):<30} {role.get('title', '')}"
            )
    return 0


def run_role(args, store: DuckDBStore) -> int:
    memo_id, payload = runtime.run_role(
        store, role=args.role, as_of=_as_of(args)
    )
    if getattr(args, "json", False):
        print(json.dumps({"memo_id": memo_id, "payload": payload}, ensure_ascii=False, indent=2))
    else:
        print(f"memo={memo_id}")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def run_memo(args, store: DuckDBStore) -> int:
    role = "trend_pm" if args.desk == "trend" else "growth_pm"
    return run_role(argparse.Namespace(role=role, agent_as_of=args.agent_as_of, as_of=args.as_of, json=getattr(args, "json", False)), store)
