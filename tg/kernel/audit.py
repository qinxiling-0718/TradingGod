"""Data quality audit for canonical and legacy tables."""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

import pandas as pd

from tg.kernel.contracts import DATASETS, KERNEL_DATASETS
from tg.kernel.store import DuckDBStore

STALE_LIMITS = {
    "1d": 10,
    "1w": 21,
    "1m": 45,
    "1q": 150,
    "static": None,
    "event": 365,
}


def _as_date(value) -> Optional[date]:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.date()
    if isinstance(value, date):
        return value
    return pd.to_datetime(value).date()


def audit_dataset(store: DuckDBStore, name: str) -> dict:
    spec = DATASETS[name]
    if not store.table_exists(name):
        return {
            "dataset": name,
            "status": "missing",
            "rows": 0,
            "pk_duplicates": 0,
            "stale_days": None,
            "quality": {},
        }

    summary = store.query(
        f'SELECT count(*) AS rows, min(event_time) AS min_event, '
        f'max(event_time) AS max_event, max(knowledge_time) AS max_knowledge '
        f'FROM "{name}"'
    ).iloc[0]
    rows = int(summary["rows"] or 0)
    max_event = _as_date(summary["max_event"])

    pk = ", ".join(f'"{column}"' for column in spec.pk)
    duplicate_row = store.query(
        f'SELECT count(*) AS n FROM (SELECT {pk} FROM "{name}" '
        f"GROUP BY {pk} HAVING count(*) > 1)"
    ).iloc[0]
    duplicates = int(duplicate_row["n"] or 0)

    quality_df = store.query(
        f'SELECT quality_flag, count(*) AS n FROM "{name}" GROUP BY 1 ORDER BY 1'
    )
    quality = {
        str(row["quality_flag"]): int(row["n"]) for _, row in quality_df.iterrows()
    }

    null_rates: dict[str, float] = {}
    key_columns = [
        column for column in spec.all_columns if not column.nullable
    ]
    for column in key_columns:
        null_row = store.query(
            f'SELECT sum(CASE WHEN "{column.name}" IS NULL THEN 1 ELSE 0 END) AS n '
            f'FROM "{name}"'
        ).iloc[0]
        null_value = null_row["n"]
        null_count = 0 if pd.isna(null_value) else int(null_value)
        null_rates[column.name] = round(null_count / max(rows, 1), 4)

    stale_days = (
        None
        if spec.freq == "static" or max_event is None
        else (date.today() - max_event).days
    )
    stale_limit = STALE_LIMITS.get(spec.freq, 30)
    status = "ok"
    if rows == 0:
        status = "empty"
    elif duplicates > 0:
        status = "duplicate_pk"
    elif spec.freq == "static":
        status = "ok"
    elif stale_limit is not None and stale_days is not None and stale_days > stale_limit:
        status = "stale"
    elif any(rate > 0 for rate in null_rates.values()):
        status = "nulls"

    return {
        "dataset": name,
        "status": status,
        "rows": rows,
        "pk_duplicates": duplicates,
        "min_event": str(_as_date(summary["min_event"]) or ""),
        "max_event": str(max_event or ""),
        "max_knowledge": str(summary["max_knowledge"] or ""),
        "stale_days": stale_days,
        "quality": quality,
        "null_rates": null_rates,
    }


def audit_all(store: DuckDBStore) -> list[dict]:
    results = [audit_dataset(store, name) for name in DATASETS]

    known = set(DATASETS) | set(KERNEL_DATASETS)
    tables = store.query(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'main' ORDER BY table_name"
    )["table_name"].tolist()
    for table in tables:
        if table in known:
            continue
        row = store.query(f'SELECT count(*) AS n FROM "{table}"').iloc[0]
        results.append(
            {
                "dataset": table,
                "status": "legacy",
                "rows": int(row["n"] or 0),
                "pk_duplicates": 0,
                "stale_days": None,
                "quality": {},
            }
        )
    return results


def format_audit(rows: list[dict]) -> str:
    lines = [
        f"{'dataset':<30} {'status':<14} {'rows':>10} {'stale_d':>8} {'dup_pk':>7}"
    ]
    lines.append("-" * 74)
    for row in rows:
        lines.append(
            f"{row['dataset']:<30} {row['status']:<14} "
            f"{row['rows']:>10,} "
            f"{str(row.get('stale_days', '')):>8} "
            f"{row.get('pk_duplicates', 0):>7}"
        )
    return "\n".join(lines)
