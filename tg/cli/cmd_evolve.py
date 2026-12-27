"""`tg evolve` commands."""

from __future__ import annotations

import argparse
import json
from datetime import date

from tg.evolution import ledger, propose, promote, run_batch
from tg.kernel.asof import AsOf
from tg.kernel.config import load_settings
from tg.kernel.store import DuckDBStore


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("evolve", help="bounded methodology evolution")
    commands = parser.add_subparsers(dest="evolve_command", required=True)

    propose_parser = commands.add_parser("propose", help="generate a candidate batch")
    propose_parser.add_argument("--desk", default="trend")
    propose_parser.add_argument("--space", default="trend_v0")
    propose_parser.add_argument("--n", type=int, default=8)
    propose_parser.add_argument("--seed", type=int, default=None)
    propose_parser.set_defaults(func=run_propose)

    run_parser = commands.add_parser("run", help="evaluate a candidate batch")
    run_parser.add_argument("--batch", required=True)
    run_parser.add_argument("--start", default=None)
    run_parser.add_argument("--end", default=None)
    run_parser.add_argument("--oos-start", default=None)
    run_parser.add_argument("--as-of", dest="evolve_as_of", default=None)
    run_parser.set_defaults(func=run_batch_cmd)

    promote_parser = commands.add_parser("promote", help="promote an experiment")
    promote_parser.add_argument("--experiment", required=True)
    promote_parser.add_argument("--approve", action="store_true")
    promote_parser.set_defaults(func=run_promote)

    status_parser = commands.add_parser("status", help="show champion and experiments")
    status_parser.set_defaults(func=run_status)


def run_propose(args, store: DuckDBStore) -> int:
    settings = load_settings().get("evolution", {})
    seed = args.seed if args.seed is not None else int(settings.get("seed", 42))
    batch_id, candidates = propose(args.desk, args.space, args.n, seed=seed)
    print(f"batch={batch_id} candidates={len(candidates)}")
    for candidate in candidates:
        print(f"  {candidate.artifact_id}  {candidate.params_path}")
    return 0


def run_batch_cmd(args, store: DuckDBStore) -> int:
    settings = load_settings().get("evaluation", {})
    start = date.fromisoformat(args.start or settings.get("start", "2015-01-01"))
    end = date.fromisoformat(args.end or settings.get("end", "2026-05-29"))
    oos_start = date.fromisoformat(
        args.oos_start or settings.get("oos_start", "2023-01-01")
    )
    as_of = AsOf.parse(args.evolve_as_of or args.as_of or end)
    experiment_ids = run_batch(
        store,
        batch_id=args.batch,
        as_of=as_of,
        start=start,
        end=end,
        oos_start=oos_start,
    )
    print(json.dumps({"batch": args.batch, "experiments": experiment_ids}, indent=2))
    return 0


def run_promote(args, store: DuckDBStore) -> int:
    ok, message, exit_code = promote(
        store, experiment_id=args.experiment, approve=args.approve
    )
    print(("PROMOTED: " if ok else "NOT PROMOTED: ") + message)
    return exit_code


def run_status(args, store: DuckDBStore) -> int:
    champion = ledger.get_champion(store, "trend")
    print("trend champion:", json.dumps(champion, ensure_ascii=False, default=str))
    if store.table_exists("experiment"):
        df = store.query(
            "SELECT experiment_id, batch_id, artifact_id, status, created_at "
            "FROM experiment WHERE desk = 'trend' ORDER BY created_at DESC LIMIT 10"
        )
        print(df.to_string(index=False))
    return 0
