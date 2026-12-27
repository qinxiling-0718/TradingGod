"""Universe resolution from declarative config/universe.yaml and DuckDB tables."""

from __future__ import annotations

from typing import Literal

from tg.ingest.migrate_legacy import to_ts_code
from tg.kernel.store import DuckDBStore
from tg.kernel.universe import load_universe

UniverseKind = Literal["core", "ai", "all"]


def _table_codes(store: DuckDBStore, table: str, column: str) -> set[str]:
    if not store.table_exists(table):
        return set()
    df = store.read_df(table, columns=[column])
    if df.empty:
        return set()
    return {str(value) for value in df[column].dropna().unique()}


def universe_codes(
    store: DuckDBStore,
    kind: UniverseKind = "core",
    limit: int | None = None,
) -> list[str]:
    if kind == "core":
        cfg = load_universe()
        ordered = cfg.stock_codes(tradable_only=False)
        return ordered[:limit] if limit else ordered

    if kind == "all":
        codes = _table_codes(store, "security_master", "ts_code")
        if not codes:
            codes = _table_codes(store, "stock_list", "code")
            codes = {to_ts_code(code) for code in codes}
    else:
        codes = set()
        codes |= _table_codes(store, "analyst_forecast", "ts_code")
        weekly = _table_codes(store, "stock_prices_weekly", "symbol")
        codes |= {to_ts_code(code) for code in weekly}
        if not codes:
            codes |= _table_codes(store, "ai_stock_universe", "ts_code")
        codes = {code for code in codes if code and "." in code}

    ordered = sorted(codes)
    return ordered[:limit] if limit else ordered


def universe_etf_codes(limit: int | None = None) -> tuple[list[str], dict[str, str]]:
    cfg = load_universe()
    codes = cfg.etf_codes(tradable_only=False)
    names = {e.ts_code: e.name for e in cfg.etfs}
    if limit:
        codes = codes[:limit]
    return codes, names
