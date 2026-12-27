"""Evidence read API."""

from __future__ import annotations

from typing import Optional

import pandas as pd

from tg.api.industry import AsOfLike
from tg.kernel.asof import asof_predicate
from tg.kernel.store import DuckDBStore


def get_evidence(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    desk: Optional[str] = None,
    chain_id: Optional[str] = None,
    min_confidence: float = 0.0,
) -> pd.DataFrame:
    where = [asof_predicate(as_of), f"confidence >= {float(min_confidence)}"]
    if desk:
        where.append(f"desk = '{desk.replace(chr(39), chr(39) * 2)}'")
    if chain_id:
        where.append(f"chain_id = '{chain_id.replace(chr(39), chr(39) * 2)}'")
    sql = (
        "SELECT evidence_id, desk, chain_id, node_id, ts_code, evidence_type, "
        "period, value, unit, direction, confidence, source_url, document_ref, "
        "curator, statement, quality_flag "
        'FROM evidence WHERE '
        + " AND ".join(where)
        + " ORDER BY evidence_id"
    )
    return store.query(sql)
