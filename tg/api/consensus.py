"""Consensus estimates read API."""

from __future__ import annotations

from typing import Optional, Sequence

import pandas as pd

from tg.api.industry import AsOfLike
from tg.kernel.asof import asof_predicate
from tg.kernel.store import DuckDBStore


def get_consensus(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    ts_codes: Optional[Sequence[str]] = None,
    fiscal_years: Optional[Sequence[int]] = None,
) -> pd.DataFrame:
    where = [asof_predicate(as_of)]
    if ts_codes:
        quoted = ", ".join("'" + code.replace("'", "''") + "'" for code in ts_codes)
        where.append(f"ts_code IN ({quoted})")
    if fiscal_years:
        years = ", ".join(str(int(year)) for year in fiscal_years)
        where.append(f"fiscal_year IN ({years})")
    sql = (
        "SELECT ts_code, snapshot_date, fiscal_year, eps_mean, eps_min, eps_max, "
        "n_analysts, dispersion, quality_flag "
        'FROM consensus_snapshot WHERE '
        + " AND ".join(where)
        + " ORDER BY snapshot_date, ts_code, fiscal_year"
    )
    return store.query(sql)
