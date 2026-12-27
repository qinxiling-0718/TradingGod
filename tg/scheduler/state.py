"""Scheduler state: idempotent job runs."""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from tg.kernel.catalog import init_kernel
from tg.kernel.store import DuckDBStore


def already_ran(store: DuckDBStore, job_name: str, run_date: date) -> bool:
    init_kernel(store)
    df = store.query(
        "SELECT status FROM job_run WHERE job_name = ? AND run_date = ?",
        [job_name, run_date],
    )
    return (not df.empty) and str(df.iloc[0]["status"]) == "success"


def record(
    store: DuckDBStore,
    *,
    job_name: str,
    run_date: date,
    status: str,
    started_at: datetime,
    detail: str = "",
) -> None:
    init_kernel(store)
    store.upsert_df(
        "job_run",
        pd.DataFrame(
            [
                {
                    "job_name": job_name,
                    "run_date": run_date,
                    "status": status,
                    "started_at": started_at,
                    "finished_at": datetime.now(),
                    "detail": detail,
                }
            ]
        ),
    )
