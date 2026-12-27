"""Read-only, point-in-time data APIs.

Rule: every public function requires an explicit ``as_of``. Callers must not
issue raw SQL against canonical tables.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional, Sequence, Union

import pandas as pd

from tg.kernel.asof import AsOf, asof_predicate
from tg.kernel.store import DuckDBStore

AsOfLike = Union[AsOf, date, datetime, str]


def _sector_filter(sectors: Optional[Sequence[str]]) -> str:
    if not sectors:
        return ""
    quoted = ", ".join("'" + sector.replace("'", "''") + "'" for sector in sectors)
    return f" AND sector_code IN ({quoted})"


def get_industry_prices(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    sectors: Optional[Sequence[str]] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    """SW industry index bars visible at ``as_of``."""
    where = [asof_predicate(as_of)]
    if start:
        where.append(f"trade_date >= DATE '{start}'")
    if end:
        where.append(f"trade_date <= DATE '{end}'")
    where.append("sector_code IS NOT NULL")
    sql = (
        "SELECT sector_code, sector_name, trade_date, open, high, low, close, "
        "volume, amount, sw_code, quality_flag "
        'FROM industry_price_daily WHERE '
        + " AND ".join(where)
        + _sector_filter(sectors)
        + " ORDER BY trade_date, sector_code"
    )
    return store.query(sql)


def get_industry_valuation(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    index_codes: Optional[Sequence[str]] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    """Industry valuation rows visible at ``as_of``."""
    where = [asof_predicate(as_of)]
    if start:
        where.append(f"trade_date >= DATE '{start}'")
    if end:
        where.append(f"trade_date <= DATE '{end}'")
    if index_codes:
        quoted = ", ".join("'" + code.replace("'", "''") + "'" for code in index_codes)
        where.append(f"index_code IN ({quoted})")
    sql = (
        "SELECT index_code, sector_name, trade_date, pe_ttm, pb, dividend_yield, "
        "float_mv, total_mv, quality_flag "
        'FROM industry_valuation_daily WHERE '
        + " AND ".join(where)
        + " ORDER BY trade_date, index_code"
    )
    return store.query(sql)
