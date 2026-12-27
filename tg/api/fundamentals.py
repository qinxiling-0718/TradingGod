"""Fundamentals read APIs. Tables may be empty in v0; the contract is fixed."""

from __future__ import annotations

from typing import Optional, Sequence

import pandas as pd

from tg.api.industry import AsOfLike
from tg.kernel.asof import asof_predicate
from tg.kernel.store import DuckDBStore

_FUNDAMENTAL_TABLES = {
    "income": ("income_q", "revenue, net_profit, eps, yoy"),
    "balance": ("balance_q", "total_assets, total_equity, net_debt"),
    "cashflow": ("cashflow_q", "ocf, capex, fcf"),
}


def get_fundamentals(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    statement: str = "income",
    ts_codes: Optional[Sequence[str]] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    if statement not in _FUNDAMENTAL_TABLES:
        raise ValueError(f"Unknown statement: {statement}")
    table, fields = _FUNDAMENTAL_TABLES[statement]
    where = [asof_predicate(as_of)]
    if start:
        where.append(f"report_period >= DATE '{start}'")
    if end:
        where.append(f"report_period <= DATE '{end}'")
    if ts_codes:
        quoted = ", ".join("'" + code.replace("'", "''") + "'" for code in ts_codes)
        where.append(f"ts_code IN ({quoted})")
    sql = (
        f"SELECT ts_code, report_period, rev, ann_date, {fields}, quality_flag "
        f'FROM "{table}" WHERE '
        + " AND ".join(where)
        + " ORDER BY report_period, ts_code"
    )
    return store.query(sql)
