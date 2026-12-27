"""Data steward: audits canonical datasets and produces a memo."""

from __future__ import annotations

from datetime import datetime

from tg.agents.schemas import DataQualityMemo
from tg.kernel.asof import AsOf
from tg.kernel.audit import audit_all
from tg.kernel.store import DuckDBStore


def run(store: DuckDBStore, as_of: AsOf) -> dict:
    rows = audit_all(store)
    canonical = [row for row in rows if row["status"] != "legacy"]
    stale = [row["dataset"] for row in canonical if row["status"] == "stale"]
    missing = [row["dataset"] for row in canonical if row["status"] == "missing"]
    empty = [row["dataset"] for row in canonical if row["status"] == "empty"]
    ok = [row["dataset"] for row in canonical if row["status"] == "ok"]

    notes: list[str] = []
    if stale:
        notes.append("stale datasets: " + ", ".join(stale))
    if missing:
        notes.append("missing datasets: " + ", ".join(missing))
    if empty:
        notes.append("empty datasets: " + ", ".join(empty))
    if not notes:
        notes.append("all canonical datasets are present and fresh")

    memo = DataQualityMemo(
        as_of=str(as_of),
        generated_at=datetime.now().isoformat(timespec="seconds"),
        datasets_ok=len(ok),
        datasets_stale=len(stale),
        datasets_missing=len(missing),
        datasets_empty=len(empty),
        stale_names=stale,
        missing_names=missing,
        notes=notes,
    )
    return memo.to_dict()
