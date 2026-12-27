"""Legacy DuckDB -> canonical dataset migration.

Rules:
  - Source tables are read-only; never dropped.
  - Every migrated row gets event_time, knowledge_time, source, quality_flag,
    ingest_run_id and schema_version.
  - Upserts are keyed by the canonical primary key, so re-running is safe.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Callable, Optional

import pandas as pd

from tg.kernel.contracts import DATASETS
from tg.kernel.store import DuckDBStore

MIGRATION_DATE = date(2026, 12, 9)
QUALITY_OK = "ok"
QUALITY_PARTIAL = "partial"


def _run_id(prefix: str = "migrate") -> str:
    return f"{prefix}-{datetime.now():%Y%m%d%H%M%S}"


def _write(store: DuckDBStore, target: str, df: pd.DataFrame, dry_run: bool) -> int:
    if dry_run or df.empty:
        return len(df)
    spec = DATASETS[target]
    store.ensure_table(spec)
    return store.upsert_df(target, df)


def _drop_duplicates(df: pd.DataFrame, spec_name: str) -> pd.DataFrame:
    spec = DATASETS[spec_name]
    return df.drop_duplicates(subset=list(spec.pk), keep="last").reset_index(drop=True)


def _with_meta(
    df: pd.DataFrame,
    *,
    event_time: pd.Series,
    knowledge_time: pd.Series,
    source: str,
    quality: str,
    run_id: str,
) -> pd.DataFrame:
    out = df.copy()
    out["event_time"] = pd.to_datetime(event_time).dt.date
    out["knowledge_time"] = pd.to_datetime(knowledge_time)
    out["source"] = source
    out["quality_flag"] = quality
    out["ingest_run_id"] = run_id
    out["schema_version"] = 1
    return out


def to_ts_code(symbol: object) -> str:
    text = str(symbol).strip()
    if "." in text:
        return text
    text = text.zfill(6)
    if text.startswith("6"):
        return f"{text}.SH"
    if text.startswith(("0", "3")):
        return f"{text}.SZ"
    if text.startswith(("4", "8")):
        return f"{text}.BJ"
    return text


def _exchange_of(symbol: str) -> str:
    return symbol.split(".")[-1] if "." in symbol else "UNKNOWN"


def _board_of(symbol: str) -> str:
    code = symbol.split(".")[0]
    if code.startswith("688"):
        return "科创板"
    if code.startswith("300"):
        return "创业板"
    if code.startswith(("4", "8")):
        return "北交所"
    return "主板"


# ── Migrations ──────────────────────────────────────────────────────


def migrate_industry_prices(
    store: DuckDBStore, dry_run: bool = False
) -> pd.DataFrame:
    source = store.read_df("sw_index_daily")
    event = pd.to_datetime(source["date"])
    out = pd.DataFrame(
        {
            "sector_code": source["sector_code"].astype(str),
            "sector_name": source["sector_name"].astype(str),
            "trade_date": event.dt.date,
            "open": pd.to_numeric(source["开盘"], errors="coerce"),
            "high": pd.to_numeric(source["最高"], errors="coerce"),
            "low": pd.to_numeric(source["最低"], errors="coerce"),
            "close": pd.to_numeric(source["收盘"], errors="coerce"),
            "volume": pd.to_numeric(source["成交量"], errors="coerce"),
            "amount": pd.to_numeric(source["成交额"], errors="coerce"),
            "sw_code": source["sw_code"].astype(str),
        }
    )
    out = _with_meta(
        out,
        event_time=event,
        knowledge_time=event + pd.Timedelta(hours=15),
        source="legacy_duckdb:sw_index_daily",
        quality=QUALITY_OK,
        run_id=_run_id("sw-index"),
    )
    out = _drop_duplicates(out, "industry_price_daily")
    _write(store, "industry_price_daily", out, dry_run)
    return out


def migrate_industry_valuation(
    store: DuckDBStore, dry_run: bool = False
) -> pd.DataFrame:
    source = store.read_df("sw_industry_pe_daily")
    event = pd.to_datetime(source["trade_date"].astype(str), format="%Y%m%d")
    out = pd.DataFrame(
        {
            "index_code": source["ts_code"].astype(str),
            "sector_name": source["name"].astype(str),
            "trade_date": event.dt.date,
            "pe_ttm": pd.to_numeric(source["pe"], errors="coerce"),
            "pb": pd.to_numeric(source["pb"], errors="coerce"),
            "dividend_yield": pd.NA,
            "float_mv": pd.to_numeric(source["float_mv"], errors="coerce"),
            "total_mv": pd.to_numeric(source["total_mv"], errors="coerce"),
        }
    )
    out = _with_meta(
        out,
        event_time=event,
        knowledge_time=event + pd.Timedelta(hours=15),
        source="legacy_duckdb:sw_industry_pe_daily",
        quality=QUALITY_PARTIAL,
        run_id=_run_id("sw-pe"),
    )
    out = _drop_duplicates(out, "industry_valuation_daily")
    _write(store, "industry_valuation_daily", out, dry_run)
    return out


def migrate_security_master(
    store: DuckDBStore, dry_run: bool = False
) -> pd.DataFrame:
    source = store.read_df("stock_list")
    symbols = source["code"].astype(str).map(to_ts_code)
    event = pd.Series([date(1990, 1, 1)] * len(source))
    out = pd.DataFrame(
        {
            "ts_code": symbols,
            "symbol": source["code"].astype(str).str.zfill(6),
            "name": source["name"].astype(str),
            "exchange": symbols.map(_exchange_of),
            "board": symbols.map(_board_of),
            "list_date": pd.NA,
            "delist_date": pd.NA,
            "industry_l1": pd.NA,
            "industry_l2": pd.NA,
            "status": "listed",
        }
    )
    out = _with_meta(
        out,
        event_time=event,
        knowledge_time=pd.to_datetime(event),
        source="legacy_duckdb:stock_list",
        quality=QUALITY_PARTIAL,
        run_id=_run_id("stock-list"),
    )
    out = _drop_duplicates(out, "security_master")
    _write(store, "security_master", out, dry_run)
    return out


def migrate_consensus(
    store: DuckDBStore, dry_run: bool = False
) -> pd.DataFrame:
    source = store.read_df("forecast_snapshots")
    snapshot = pd.to_datetime(source["snapshot_date"])
    mean = pd.to_numeric(source["均值"], errors="coerce")
    low = pd.to_numeric(source["最小值"], errors="coerce")
    high = pd.to_numeric(source["最大值"], errors="coerce")
    dispersion = (high - low) / mean.abs().replace(0, pd.NA)
    out = pd.DataFrame(
        {
            "ts_code": source["ts_code"].astype(str),
            "snapshot_date": snapshot.dt.date,
            "fiscal_year": source["年度"].astype(str).str.extract(r"(\d{4})")[0].astype("Int64"),
            "eps_mean": mean,
            "eps_min": low,
            "eps_max": high,
            "n_analysts": pd.to_numeric(source["预测机构数"], errors="coerce"),
            "dispersion": dispersion,
        }
    )
    out = out.dropna(subset=["fiscal_year", "eps_mean"])
    out["fiscal_year"] = out["fiscal_year"].astype(int)
    out = _with_meta(
        out,
        event_time=snapshot,
        knowledge_time=snapshot + pd.Timedelta(hours=18),
        source="legacy_duckdb:forecast_snapshots",
        quality=QUALITY_OK,
        run_id=_run_id("consensus"),
    )
    out = _drop_duplicates(out, "consensus_snapshot")
    _write(store, "consensus_snapshot", out, dry_run)
    return out


_VERIFICATION_CONFIDENCE = {"已确认": 1.0, "部分确认": 0.5, "待核实": 0.0}


def _parse_observed(value: object) -> date:
    text = str(value)
    match = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    if match:
        return datetime.strptime(match.group(1), "%Y-%m-%d").date()
    return MIGRATION_DATE


def migrate_evidence(
    store: DuckDBStore, dry_run: bool = False
) -> pd.DataFrame:
    source = store.read_df("cycle_evidence")
    observed = source["observed_at"].map(_parse_observed)
    out = pd.DataFrame(
        {
            "evidence_id": source["evidence_id"].astype(str),
            "desk": "growth",
            "chain_id": source["chain_id"].astype(str),
            "node_id": source["node"].astype(str),
            "ts_code": pd.NA,
            "evidence_type": source["indicator"].astype(str),
            "period": source["observed_at"].astype(str),
            "value": pd.NA,
            "unit": pd.NA,
            "direction": source["direction"].astype(str),
            "confidence": source["verification"].map(_VERIFICATION_CONFIDENCE),
            "source_url": source["source"].astype(str),
            "document_ref": source["note"].astype(str),
            "curator": "legacy",
            "statement": source["statement"].astype(str),
        }
    )
    out["confidence"] = out["confidence"].fillna(0.0)
    event = pd.Series(observed)
    out = _with_meta(
        out,
        event_time=event,
        knowledge_time=pd.to_datetime(event) + pd.Timedelta(hours=18),
        source="legacy_duckdb:cycle_evidence",
        quality=QUALITY_PARTIAL,
        run_id=_run_id("evidence"),
    )
    out = _drop_duplicates(out, "evidence")
    _write(store, "evidence", out, dry_run)
    return out


def migrate_weekly_bars(
    store: DuckDBStore, dry_run: bool = False
) -> pd.DataFrame:
    source = store.read_df("stock_prices_weekly")
    event = pd.to_datetime(source["date"])
    out = pd.DataFrame(
        {
            "ts_code": source["symbol"].map(to_ts_code),
            "trade_date": event.dt.date,
            "freq": "1w",
            "open": pd.to_numeric(source["open"], errors="coerce"),
            "high": pd.to_numeric(source["high"], errors="coerce"),
            "low": pd.to_numeric(source["low"], errors="coerce"),
            "close": pd.to_numeric(source["close"], errors="coerce"),
            "pre_close": pd.NA,
            "volume": pd.to_numeric(source["vol"], errors="coerce"),
            "amount": pd.NA,
        }
    )
    out = _with_meta(
        out,
        event_time=event,
        knowledge_time=event + pd.Timedelta(hours=15),
        source="legacy_duckdb:stock_prices_weekly",
        quality=QUALITY_PARTIAL,
        run_id=_run_id("weekly"),
    )
    out = _drop_duplicates(out, "equity_bar")
    _write(store, "equity_bar", out, dry_run)
    return out


def migrate_calendar(
    store: DuckDBStore, dry_run: bool = False
) -> pd.DataFrame:
    source = store.read_df("sw_index_daily", columns=["date"])
    dates = pd.Series(sorted(pd.to_datetime(source["date"]).dt.normalize().unique()))
    out = pd.DataFrame(
        {
            "exchange": "SW",
            "cal_date": dates.dt.date,
            "is_open": True,
            "prev_trade_date": dates.shift(1).dt.date,
            "next_trade_date": dates.shift(-1).dt.date,
        }
    )
    out = _with_meta(
        out,
        event_time=dates,
        knowledge_time=dates + pd.Timedelta(hours=15),
        source="legacy_duckdb:sw_index_daily",
        quality=QUALITY_PARTIAL,
        run_id=_run_id("calendar"),
    )
    out = _drop_duplicates(out, "trading_calendar")
    _write(store, "trading_calendar", out, dry_run)
    return out


# ── Dispatch ────────────────────────────────────────────────────────

SOURCE_TO_TARGET = {
    "sw_index_daily": "industry_price_daily",
    "sw_industry_pe_daily": "industry_valuation_daily",
    "stock_list": "security_master",
    "forecast_snapshots": "consensus_snapshot",
    "cycle_evidence": "evidence",
    "stock_prices_weekly": "equity_bar",
}

TARGET_TO_MIGRATION: dict[str, Callable[[DuckDBStore, bool], pd.DataFrame]] = {
    "industry_price_daily": migrate_industry_prices,
    "industry_valuation_daily": migrate_industry_valuation,
    "security_master": migrate_security_master,
    "consensus_snapshot": migrate_consensus,
    "evidence": migrate_evidence,
    "equity_bar": migrate_weekly_bars,
    "trading_calendar": migrate_calendar,
}


def migrate_target(
    store: DuckDBStore, target: str, dry_run: bool = False
) -> pd.DataFrame:
    if target not in TARGET_TO_MIGRATION:
        raise ValueError(
            f"No migration for target '{target}'. "
            f"Available: {', '.join(sorted(TARGET_TO_MIGRATION))}"
        )
    return TARGET_TO_MIGRATION[target](store, dry_run)


def migrate_source(
    store: DuckDBStore,
    source_table: str,
    target: Optional[str] = None,
    dry_run: bool = False,
) -> pd.DataFrame:
    resolved = target or SOURCE_TO_TARGET.get(source_table)
    if not resolved:
        raise ValueError(f"Unknown source table: {source_table}")
    return migrate_target(store, resolved, dry_run)


def migrate_all(store: DuckDBStore, dry_run: bool = False) -> dict[str, int]:
    results: dict[str, int] = {}
    for target in TARGET_TO_MIGRATION:
        frame = migrate_target(store, target, dry_run)
        results[target] = len(frame)
    return results
