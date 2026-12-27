"""`tg schedule` commands."""

from __future__ import annotations

import argparse
from datetime import date

from tg.kernel.store import DuckDBStore
from tg.scheduler.jobs import due_jobs, run_due


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("schedule", help="fixed-cadence jobs")
    commands = parser.add_subparsers(dest="schedule_command", required=True)

    due_parser = commands.add_parser("due", help="list or run jobs due on a date")
    due_parser.add_argument("--date", default=date.today().isoformat())
    due_parser.add_argument("--run", action="store_true")
    due_parser.set_defaults(func=run_due_cmd)

    history_parser = commands.add_parser("history", help="show job run history")
    history_parser.set_defaults(func=run_history)


def run_due_cmd(args, store: DuckDBStore) -> int:
    day = date.fromisoformat(args.date)
    if args.run:
        results = run_due(store, day=day, dry_run=False)
    else:
        results = [
            {
                "job": job["name"],
                "status": "due",
                "freq": job.get("freq"),
                "time": job.get("time"),
            }
            for job in due_jobs(day)
        ]
    import json

    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


def run_history(args, store: DuckDBStore) -> int:
    if not store.table_exists("job_run"):
        print("no job history")
        return 0
    df = store.query(
        "SELECT job_name, run_date, status, finished_at, detail "
        "FROM job_run ORDER BY run_date DESC, job_name LIMIT 30"
    )
    print(df.to_string(index=False))
    return 0
