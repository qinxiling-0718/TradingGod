"""Market data read APIs (bars, calendar)."""

from __future__ import annotations

from typing import Optional, Sequence, Union

import pandas as pd

from tg.api.industry import AsOfLike
from tg.kernel.asof import asof_predicate
from tg.kernel.store import DuckDBStore


def get_equity_bars(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    ts_codes: Optional[Sequence[str]] = None,
    freq: str = "1d",
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    where = [asof_predicate(as_of), f"freq = '{freq}'"]
    if start:
        where.append(f"trade_date >= DATE '{start}'")
    if end:
        where.append(f"trade_date <= DATE '{end}'")
    if ts_codes:
        quoted = ", ".join("'" + code.replace("'", "''") + "'" for code in ts_codes)
        where.append(f"ts_code IN ({quoted})")
    sql = (
        "SELECT ts_code, trade_date, freq, open, high, low, close, pre_close, "
        "volume, amount, quality_flag "
        'FROM equity_bar WHERE '
        + " AND ".join(where)
        + " ORDER BY trade_date, ts_code"
    )
    return store.query(sql)


def get_trading_calendar(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    exchange: str = "SSE",
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    where = [
        asof_predicate(as_of),
        f"exchange = '{exchange}'",
        "is_open = TRUE",
    ]
    if start:
        where.append(f"cal_date >= DATE '{start}'")
    if end:
        where.append(f"cal_date <= DATE '{end}'")
    sql = (
        "SELECT exchange, cal_date, is_open, prev_trade_date, next_trade_date "
        'FROM trading_calendar WHERE '
        + " AND ".join(where)
        + " ORDER BY cal_date"
    )
    return store.query(sql)


def get_index_bars(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    index_codes: Optional[Sequence[str]] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    where = [asof_predicate(as_of)]
    if index_codes:
        quoted = ", ".join("'" + code.replace("'", "''") + "'" for code in index_codes)
        where.append(f"index_code IN ({quoted})")
    if start:
        where.append(f"trade_date >= DATE '{start}'")
    if end:
        where.append(f"trade_date <= DATE '{end}'")
    sql = (
        "SELECT index_code, index_name, trade_date, open, high, low, close, "
        "pre_close, volume, amount, quality_flag "
        'FROM index_daily_bar WHERE '
        + " AND ".join(where)
        + " ORDER BY trade_date, index_code"
    )
    return store.query(sql)


def get_equity_valuation(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    ts_codes: Optional[Sequence[str]] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    where = [asof_predicate(as_of)]
    if ts_codes:
        quoted = ", ".join("'" + code.replace("'", "''") + "'" for code in ts_codes)
        where.append(f"ts_code IN ({quoted})")
    if start:
        where.append(f"trade_date >= DATE '{start}'")
    if end:
        where.append(f"trade_date <= DATE '{end}'")
    sql = (
        "SELECT ts_code, trade_date, close, turnover_rate, turnover_rate_f, "
        "volume_ratio, pe, pe_ttm, pb, ps, ps_ttm, dv_ratio, dv_ttm, "
        "total_mv, circ_mv, quality_flag "
        'FROM equity_valuation_daily WHERE '
        + " AND ".join(where)
        + " ORDER BY trade_date, ts_code"
    )
    return store.query(sql)


def get_adj_factors(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    ts_codes: Optional[Sequence[str]] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    where = [asof_predicate(as_of)]
    if ts_codes:
        quoted = ", ".join("'" + code.replace("'", "''") + "'" for code in ts_codes)
        where.append(f"ts_code IN ({quoted})")
    if start:
        where.append(f"trade_date >= DATE '{start}'")
    if end:
        where.append(f"trade_date <= DATE '{end}'")
    sql = (
        "SELECT ts_code, trade_date, adj_factor, quality_flag "
        "FROM adj_factor WHERE "
        + " AND ".join(where)
        + " ORDER BY trade_date, ts_code"
    )
    return store.query(sql)


def get_equity_bars_adjusted(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    ts_codes: Optional[Sequence[str]] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    """PIT daily equity bars joined with cumulative HFQ adj_factor."""
    bars = get_equity_bars(
        as_of, store, ts_codes=ts_codes, freq="1d", start=start, end=end
    )
    if bars.empty:
        return bars
    factors = get_adj_factors(
        as_of, store, ts_codes=ts_codes, start=start, end=end
    )
    if factors.empty:
        bars = bars.copy()
        bars["adj_factor"] = 1.0
    else:
        bars = bars.merge(
            factors[["ts_code", "trade_date", "adj_factor"]],
            on=["ts_code", "trade_date"],
            how="left",
        ).sort_values(["ts_code", "trade_date"])
        bars["adj_factor"] = (
            bars.groupby("ts_code")["adj_factor"].ffill().bfill().fillna(1.0)
        )
    for col in ("open", "high", "low", "close"):
        bars[f"adj_{col}"] = bars[col] * bars["adj_factor"]
    return bars.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)


def get_etf_bars(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    ts_codes: Optional[Sequence[str]] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    where = [asof_predicate(as_of)]
    if ts_codes:
        quoted = ", ".join("'" + code.replace("'", "''") + "'" for code in ts_codes)
        where.append(f"ts_code IN ({quoted})")
    if start:
        where.append(f"trade_date >= DATE '{start}'")
    if end:
        where.append(f"trade_date <= DATE '{end}'")
    sql = (
        "SELECT ts_code, name, trade_date, open, high, low, close, "
        "adj_factor, adj_close, volume, amount, quality_flag "
        "FROM etf_bar WHERE "
        + " AND ".join(where)
        + " ORDER BY trade_date, ts_code"
    )
    return store.query(sql)


def get_margin_daily(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    exchange: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    where = [asof_predicate(as_of)]
    if exchange:
        safe = exchange.replace("'", "''")
        where.append(f"exchange = '{safe}'")
    if start:
        where.append(f"trade_date >= DATE '{start}'")
    if end:
        where.append(f"trade_date <= DATE '{end}'")
    sql = (
        "SELECT exchange, trade_date, margin_balance, margin_buy, "
        "short_balance, short_sell_vol, total_balance, quality_flag "
        "FROM margin_daily WHERE "
        + " AND ".join(where)
        + " ORDER BY trade_date, exchange"
    )
    return store.query(sql)


def get_macro_rates(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    where = [asof_predicate(as_of)]
    if start:
        where.append(f"trade_date >= DATE '{start}'")
    if end:
        where.append(f"trade_date <= DATE '{end}'")
    sql = (
        "SELECT trade_date, cn_2y, cn_5y, cn_10y, cn_30y, cn_10y_2y, us_10y, quality_flag "
        "FROM macro_rate_daily WHERE "
        + " AND ".join(where)
        + " ORDER BY trade_date"
    )
    return store.query(sql)


def get_market_valuation(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    index_codes: Optional[Sequence[str]] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    where = [asof_predicate(as_of)]
    if index_codes:
        quoted = ", ".join("'" + code.replace("'", "''") + "'" for code in index_codes)
        where.append(f"index_code IN ({quoted})")
    if start:
        where.append(f"trade_date >= DATE '{start}'")
    if end:
        where.append(f"trade_date <= DATE '{end}'")
    sql = (
        "SELECT index_code, index_name, trade_date, pe_ttm, pe_median, pe_static, quality_flag "
        "FROM market_valuation_daily WHERE "
        + " AND ".join(where)
        + " ORDER BY trade_date, index_code"
    )
    return store.query(sql)


def get_etf_share_daily(
    as_of: AsOfLike,
    store: DuckDBStore,
    *,
    ts_codes: Optional[Sequence[str]] = None,
    etf_groups: Optional[Sequence[str]] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> pd.DataFrame:
    where = [asof_predicate(as_of)]
    if ts_codes:
        quoted = ", ".join("'" + code.replace("'", "''") + "'" for code in ts_codes)
        where.append(f"ts_code IN ({quoted})")
    if etf_groups:
        quoted_g = ", ".join("'" + g.replace("'", "''") + "'" for g in etf_groups)
        where.append(f"etf_group IN ({quoted_g})")
    if start:
        where.append(f"trade_date >= DATE '{start}'")
    if end:
        where.append(f"trade_date <= DATE '{end}'")
    sql = (
        "SELECT ts_code, name, etf_group, trade_date, shares, close, "
        "volume, amount, net_flow_cny, aum_cny, quality_flag "
        "FROM etf_share_daily WHERE "
        + " AND ".join(where)
        + " ORDER BY trade_date, ts_code"
    )
    return store.query(sql)
