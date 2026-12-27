"""Shared normalization helpers for live ingestion."""

from __future__ import annotations

from datetime import date, datetime
from typing import Iterable, Union

import pandas as pd


def new_run_id(prefix: str) -> str:
    return f"{prefix}-{datetime.now():%Y%m%d%H%M%S}"


def parse_date(value) -> date | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip()
    if not text or text.lower() in ("nan", "nat", "none"):
        return None
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    parsed = pd.to_datetime(text, errors="coerce")
    return None if pd.isna(parsed) else parsed.date()


def attach_meta(
    df: pd.DataFrame,
    *,
    event_time: Union[pd.Series, Iterable],
    knowledge_time: Union[pd.Series, Iterable],
    source: str,
    quality: str,
    run_id: str,
) -> pd.DataFrame:
    out = df.copy()
    event = pd.to_datetime(event_time)
    knowledge = pd.to_datetime(knowledge_time)
    out["event_time"] = event.date() if isinstance(event, pd.Timestamp) else event.dt.date
    out["knowledge_time"] = knowledge
    out["source"] = source
    out["quality_flag"] = quality
    out["ingest_run_id"] = run_id
    out["schema_version"] = 1
    return out
