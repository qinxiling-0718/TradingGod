"""Live ingestion orchestration.

Each dataset is fetched into a canonical DataFrame, upserted, and registered
in the dataset catalog. Failures are isolated per dataset so a long backfill
can resume.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

import pandas as pd

from tg.ingest.normalize import attach_meta, new_run_id
from tg.ingest.universe import universe_codes, universe_etf_codes
from tg.kernel.catalog import register_dataset
from tg.kernel.contracts import DATASETS
from tg.kernel.store import DuckDBStore

TUSHARE_DATASETS = {
    "trading_calendar",
    "security_master",
}
AKSHARE_DATASETS = {
    "industry_price_daily",
    "industry_valuation_daily",
    "financials",
    "consensus_snapshot",
    "index_daily_bar",
    "etf_bar",
    "equity_bar",
    "adj_factor",
    "corporate_action",
    "equity_valuation_daily",
    "margin_daily",
    "macro_rate_daily",
    "market_valuation_daily",
    "etf_share_daily",
}

INDEX_CODES = [
    "000300.SH",
    "000905.SH",
    "000852.SH",
    "000001.SH",
    "399001.SZ",
    "399006.SZ",
    "000688.SH",
    "000015.SH",
]


def _write(
    store: DuckDBStore,
    table: str,
    frame: pd.DataFrame,
    dry_run: bool,
) -> int:
    if frame is None or frame.empty:
        return 0
    if not dry_run:
        store.ensure_table(DATASETS[table])
        store.upsert_df(table, frame)
        register_dataset(store, table)
    return len(frame)


def rebuild_calendar(store: DuckDBStore, dry_run: bool = False) -> int:
    """Derive the exchange calendar from observed industry trading dates.

    Used because the Tushare trade_cal quota is one call per hour and the
    current token has already exhausted it.
    """
    if not store.table_exists("industry_price_daily"):
        return 0
    df = store.query(
        "SELECT DISTINCT trade_date FROM industry_price_daily "
        "WHERE trade_date IS NOT NULL ORDER BY trade_date"
    )
    dates = pd.Series(pd.to_datetime(df["trade_date"]))
    if dates.empty:
        return 0
    calendar = pd.DataFrame(
        {
            "exchange": "SSE",
            "cal_date": dates.dt.date,
            "is_open": True,
            "prev_trade_date": dates.shift(1).dt.date,
            "next_trade_date": dates.shift(-1).dt.date,
        }
    )
    calendar = attach_meta(
        calendar,
        event_time=dates,
        knowledge_time=dates + pd.Timedelta(hours=15),
        source="derived:industry_price_daily",
        quality="partial",
        run_id=new_run_id("calendar"),
    )
    return _write(store, "trading_calendar", calendar, dry_run)


def densify_adj_factor(
    store: DuckDBStore,
    factors: pd.DataFrame,
    codes: list[str],
    start: str,
    end: str,
) -> pd.DataFrame:
    """Forward-fill sparse hfq factors onto every observed daily bar.

    Preserves prior cumulative adj_factor values already stored before ``start``
    (or present in ``factors`` before ``start``) so incremental top-ups never
    reset a stock's adj_factor back to 1.0 when no ex-dividend date occurs inside
    ``[start, end]``.
    """
    if not store.table_exists("equity_bar"):
        return factors if factors is not None else pd.DataFrame()
    quoted = ", ".join("'" + code.replace("'", "''") + "'" for code in codes)
    bars = store.query(
        "SELECT ts_code, trade_date FROM equity_bar "
        f"WHERE freq = '1d' AND ts_code IN ({quoted}) "
        f"AND trade_date BETWEEN DATE '{start}' AND DATE '{end}'"
    )
    if bars.empty:
        return factors if factors is not None else pd.DataFrame()

    bars = bars.copy()
    bars["trade_date"] = pd.to_datetime(bars["trade_date"]).dt.normalize()

    known_frames: list[pd.DataFrame] = []
    if store.table_exists("adj_factor"):
        prior = store.query(
            "SELECT ts_code, trade_date, adj_factor FROM adj_factor "
            f"WHERE ts_code IN ({quoted}) AND trade_date < DATE '{start}'"
        )
        if not prior.empty:
            prior = prior.copy()
            prior["trade_date"] = pd.to_datetime(prior["trade_date"]).dt.normalize()
            prior["adj_factor"] = pd.to_numeric(prior["adj_factor"], errors="coerce")
            known_frames.append(prior[["ts_code", "trade_date", "adj_factor"]])

    if factors is not None and not factors.empty:
        f_clean = factors[["ts_code", "trade_date", "adj_factor"]].copy()
        f_clean["trade_date"] = pd.to_datetime(f_clean["trade_date"]).dt.normalize()
        f_clean["adj_factor"] = pd.to_numeric(f_clean["adj_factor"], errors="coerce")
        known_frames.append(f_clean)

    if known_frames:
        known = (
            pd.concat(known_frames, ignore_index=True)
            .dropna(subset=["ts_code", "trade_date", "adj_factor"])
            .drop_duplicates(["ts_code", "trade_date"], keep="last")
            .sort_values(["trade_date", "ts_code"])
        )
        merged_parts: list[pd.DataFrame] = []
        for tc, b_grp in bars.sort_values("trade_date").groupby("ts_code", sort=False):
            k_grp = known[known["ts_code"] == tc].sort_values("trade_date")
            if k_grp.empty:
                part = b_grp.copy()
                part["adj_factor"] = 1.0
            else:
                part = pd.merge_asof(
                    b_grp,
                    k_grp[["trade_date", "adj_factor"]],
                    on="trade_date",
                    direction="backward",
                )
                part["adj_factor"] = part["adj_factor"].bfill().fillna(1.0)
            merged_parts.append(part)
        merged = pd.concat(merged_parts, ignore_index=True)
    else:
        merged = bars.copy()
        merged["adj_factor"] = 1.0

    merged["trade_date"] = merged["trade_date"].dt.date
    merged = merged.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    return attach_meta(
        merged,
        event_time=pd.to_datetime(merged["trade_date"]),
        knowledge_time=pd.to_datetime(merged["trade_date"]) + pd.Timedelta(hours=15),
        source="akshare:hfq_factor_dense",
        quality="ok",
        run_id=new_run_id("adj-dense"),
    )


def merge_valuation_close(
    store: DuckDBStore,
    valuation: pd.DataFrame,
    codes: list[str],
    start: str,
    end: str,
) -> pd.DataFrame:
    if valuation is None or valuation.empty:
        return pd.DataFrame()
    if not store.table_exists("equity_bar"):
        return valuation
    quoted = ", ".join("'" + code.replace("'", "''") + "'" for code in codes)
    bars = store.query(
        "SELECT ts_code, trade_date, close FROM equity_bar "
        f"WHERE freq = '1d' AND ts_code IN ({quoted}) "
        f"AND trade_date BETWEEN DATE '{start}' AND DATE '{end}'"
    )
    if bars.empty:
        return valuation
    bars = bars.copy()
    bars["trade_date"] = pd.to_datetime(bars["trade_date"]).dt.date
    frame = valuation.copy()
    frame["trade_date"] = pd.to_datetime(frame["trade_date"]).dt.date
    merged = frame.merge(
        bars.rename(columns={"close": "bar_close"}),
        on=["ts_code", "trade_date"],
        how="left",
    )
    merged["close"] = merged["bar_close"].where(
        merged["bar_close"].notna(), merged["close"]
    )
    return merged.drop(columns=["bar_close"])


def ingest_dataset(
    store: DuckDBStore,
    dataset: str,
    *,
    source: Optional[str] = None,
    start: str = "2015-01-01",
    end: Optional[str] = None,
    universe: str = "core",
    limit: Optional[int] = None,
    codes: Optional[str] = None,
    dry_run: bool = False,
) -> dict[str, int]:
    end = end or date.today().isoformat()
    resolved_source = source or ("tushare" if dataset in TUSHARE_DATASETS else "akshare")
    selected_codes = (
        [code.strip() for code in codes.split(",") if code.strip()]
        if codes
        else universe_codes(store, universe, limit)
    )

    if resolved_source == "tushare":
        from tg.ingest.sources.tushare_source import TushareSource

        src = TushareSource()
        if dataset == "trading_calendar":
            return {dataset: rebuild_calendar(store, dry_run)}
        if dataset == "security_master":
            frame = src.fetch_stock_basic()
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "index_daily_bar":
            frame = src.fetch_index_daily(INDEX_CODES, start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "etf_bar":
            etf_codes, etf_names = universe_etf_codes(limit)
            if codes:
                etf_codes = [c.strip() for c in codes.split(",") if c.strip()]
            frame = src.fetch_etf_bars(etf_codes, etf_names, start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "equity_bar":
            frame = src.fetch_equity_bars(selected_codes, start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "margin_daily":
            frame = src.fetch_margin_daily(start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "macro_rate_daily":
            frame = src.fetch_macro_rates(start)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "market_valuation_daily":
            frame = src.fetch_market_valuation()
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "etf_share_daily":
            tdates = None
            if store.table_exists("index_daily_bar"):
                tdf = store.query(
                    f"SELECT DISTINCT trade_date FROM index_daily_bar "
                    f"WHERE trade_date >= DATE '{start}' - INTERVAL 10 DAY "
                    f"AND trade_date <= DATE '{end}' ORDER BY trade_date"
                )
                if not tdf.empty:
                    tdates = [pd.Timestamp(x).date() for x in tdf["trade_date"]]
            frame = src.fetch_etf_share_daily(start, end, trade_dates=tdates)
            return {dataset: _write(store, dataset, frame, dry_run)}

        codes = selected_codes
        if dataset == "equity_bar":
            frame = src.fetch_daily(codes, start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "adj_factor":
            frame = src.fetch_adj_factor(codes, start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "equity_valuation_daily":
            frame = src.fetch_daily_basic(codes, start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "corporate_action":
            frame = src.fetch_dividend(codes)
            return {dataset: _write(store, dataset, frame, dry_run)}
        raise ValueError(f"Unsupported tushare dataset: {dataset}")

    if resolved_source == "akshare":
        from tg.ingest.sources.akshare_source import AKShareSource

        src = AKShareSource()
        if dataset == "industry_price_daily":
            frame = src.fetch_sw_prices()
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "industry_valuation_daily":
            frame = src.fetch_sw_valuation(start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "index_daily_bar":
            frame = src.fetch_index_daily(INDEX_CODES, start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "etf_bar":
            etf_codes, etf_names = universe_etf_codes(limit)
            if codes:
                etf_codes = [c.strip() for c in codes.split(",") if c.strip()]
            frame = src.fetch_etf_bars(etf_codes, etf_names, start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "equity_bar":
            frame = src.fetch_equity_bars(selected_codes, start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "margin_daily":
            frame = src.fetch_margin_daily(start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "macro_rate_daily":
            frame = src.fetch_macro_rates(start)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "market_valuation_daily":
            frame = src.fetch_market_valuation()
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "etf_share_daily":
            tdates = None
            if store.table_exists("index_daily_bar"):
                tdf = store.query(
                    f"SELECT DISTINCT trade_date FROM index_daily_bar "
                    f"WHERE trade_date >= DATE '{start}' - INTERVAL 10 DAY "
                    f"AND trade_date <= DATE '{end}' ORDER BY trade_date"
                )
                if not tdf.empty:
                    tdates = [pd.Timestamp(x).date() for x in tdf["trade_date"]]
            frame = src.fetch_etf_share_daily(start, end, trade_dates=tdates)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "adj_factor":
            frame = src.fetch_adj_factor(selected_codes, start, end)
            frame = densify_adj_factor(store, frame, selected_codes, start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "corporate_action":
            frame = src.fetch_dividends(selected_codes)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "equity_valuation_daily":
            frame = src.fetch_equity_valuation(selected_codes)
            frame = merge_valuation_close(store, frame, selected_codes, start, end)
            return {dataset: _write(store, dataset, frame, dry_run)}
        if dataset == "financials":
            codes = selected_codes
            frames = src.fetch_financials(codes, start_year=int(start[:4]))
            counts = {}
            for table, frame in frames.items():
                counts[table] = _write(store, table, frame, dry_run)
            return counts
        if dataset == "consensus_snapshot":
            codes = selected_codes
            frame = src.fetch_consensus(codes, date.fromisoformat(end))
            return {dataset: _write(store, dataset, frame, dry_run)}
        raise ValueError(f"Unsupported akshare dataset: {dataset}")

    raise ValueError(f"Unknown source: {resolved_source}")


def ingest_all(
    store: DuckDBStore,
    *,
    start: str = "2015-01-01",
    end: Optional[str] = None,
    universe: str = "core",
    limit: Optional[int] = None,
    dry_run: bool = False,
) -> dict[str, dict[str, int]]:
    end = end or date.today().isoformat()
    jobs = [
        ("industry_price_daily", "akshare", "2014-01-01"),
        ("trading_calendar", "tushare", "1990-01-01"),
        ("security_master", "tushare", "2020-01-01"),
        ("index_daily_bar", "akshare", "2014-01-01"),
        ("etf_bar", "akshare", "2014-01-01"),
        ("equity_bar", "akshare", start),
        ("adj_factor", "akshare", start),
        ("margin_daily", "akshare", "2015-01-01"),
        ("macro_rate_daily", "akshare", "2015-01-01"),
        ("market_valuation_daily", "akshare", "2005-01-01"),
        ("etf_share_daily", "akshare", "2023-10-01"),
        ("equity_valuation_daily", "akshare", start),
        ("corporate_action", "akshare", start),
        ("industry_valuation_daily", "akshare", "2026-05-01"),
        ("financials", "akshare", start),
        ("consensus_snapshot", "akshare", end),
    ]
    results: dict[str, dict[str, int]] = {}
    for dataset, source, job_start in jobs:
        if dataset == "security_master" and store.table_exists("security_master"):
            count = store.query("SELECT count(*) AS n FROM security_master").iloc[0]["n"]
            if count:
                results[dataset] = {"skipped": int(count)}
                print(f"\n==> {dataset} skipped (already {count:,} rows)")
                continue
        print(f"\n==> {dataset} ({source})")
        try:
            results[dataset] = ingest_dataset(
                store,
                dataset,
                source=source,
                start=job_start,
                end=end,
                universe=universe,
                limit=limit,
                dry_run=dry_run,
            )
            print(f"    {results[dataset]}")
        except Exception as exc:  # noqa: BLE001 - continue the backfill
            results[dataset] = {"error": str(exc)[:300]}
            print(f"    FAILED: {str(exc)[:300]}")
    return results
