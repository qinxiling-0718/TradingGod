"""Read-only data loader for the Prosecutor suite.

Opens `data/trading_god.duckdb` and `data/prosecutor_control.duckdb` strictly in
read-only mode so prosecution audits never mutate upstream tables.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal, Optional

import duckdb
import pandas as pd

from prosecutor.control_pool import DEFAULT_CONTROL_DB
from tg.ingest.sources.akshare_source import SW_L1_SECTOR_CODES
from tg.kernel.asof import AsOf
from tg.kernel.universe import load_universe
from tools.stock_health_board import FIN_CACHE_PATH, SHARES_CACHE_PATH

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TG_DB = PROJECT_ROOT / "data" / "trading_god.duckdb"


@dataclass
class MacroMarketBundle:
    as_of: AsOf
    index_close: pd.DataFrame
    index_high: pd.DataFrame
    index_low: pd.DataFrame
    index_volume: pd.DataFrame
    industry_close: pd.DataFrame
    industry_name_close: pd.DataFrame
    industry_amount: pd.DataFrame
    etf_raw_close: pd.DataFrame
    etf_adj_open: pd.DataFrame
    etf_adj_close: pd.DataFrame
    etf_volume: pd.DataFrame
    etf_amount: pd.DataFrame
    alla_pe: pd.Series
    cyb_pe: pd.Series
    hs300_pe: pd.Series
    cn10y: pd.Series
    us10y: pd.Series
    sse_margin: pd.Series
    etf_share_df: pd.DataFrame


@dataclass
class StockPoolBundle:
    pool_name: str
    meta: pd.DataFrame  # ts_code, name, group_tag, risk_bucket, term_pe, tradable
    raw_close: pd.DataFrame
    adj_open: pd.DataFrame
    adj_high: pd.DataFrame
    adj_low: pd.DataFrame
    adj_close: pd.DataFrame
    volume: pd.DataFrame
    amount: pd.DataFrame
    shares_yi: pd.DataFrame  # daily or static total/outstanding shares in 亿股
    fin_pit: pd.DataFrame


def _ro_query(db_path: Path, sql: str) -> pd.DataFrame:
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        return conn.execute(sql).df()
    finally:
        conn.close()


def load_macro_market_bundle(
    as_of: AsOf | str | date = "2026-12-30",
    db_path: Path = DEFAULT_TG_DB,
    start: str = "2014-01-01",
) -> MacroMarketBundle:
    """Load strictly PIT macro, index, SW31, ETF, valuation, rate, margin, and ETF share panels."""
    resolved = AsOf.parse(as_of)
    pit = (
        f"knowledge_time <= TIMESTAMP '{resolved.value.isoformat()} 23:59:59' "
        f"AND event_time <= DATE '{resolved.value.isoformat()}'"
    )
    end_s = resolved.value.isoformat()

    idx_df = _ro_query(
        db_path,
        f"SELECT index_code, trade_date, open, high, low, close, volume, amount "
        f"FROM index_daily_bar WHERE {pit} AND trade_date BETWEEN DATE '{start}' AND DATE '{end_s}'",
    )
    idx_df["trade_date"] = pd.to_datetime(idx_df["trade_date"])
    index_close = idx_df.pivot_table(index="trade_date", columns="index_code", values="close", aggfunc="last").sort_index()
    index_high = idx_df.pivot_table(index="trade_date", columns="index_code", values="high", aggfunc="last").sort_index()
    index_low = idx_df.pivot_table(index="trade_date", columns="index_code", values="low", aggfunc="last").sort_index()
    index_volume = idx_df.pivot_table(index="trade_date", columns="index_code", values="volume", aggfunc="last").sort_index()

    sw_quoted = ", ".join(f"'{c}'" for c in SW_L1_SECTOR_CODES)
    ind_df = _ro_query(
        db_path,
        f"SELECT sector_code, sector_name, trade_date, close, amount "
        f"FROM industry_price_daily WHERE {pit} AND sector_code IN ({sw_quoted}) "
        f"AND trade_date BETWEEN DATE '{start}' AND DATE '{end_s}'",
    )
    ind_df["trade_date"] = pd.to_datetime(ind_df["trade_date"])
    industry_close = ind_df.pivot_table(index="trade_date", columns="sector_code", values="close", aggfunc="last").sort_index()
    industry_name_close = ind_df.pivot_table(index="trade_date", columns="sector_name", values="close", aggfunc="last").sort_index()
    industry_amount = ind_df.pivot_table(index="trade_date", columns="sector_code", values="amount", aggfunc="last").sort_index()

    etf_df = _ro_query(
        db_path,
        f"SELECT ts_code, trade_date, open, close, adj_factor, adj_close, volume, amount "
        f"FROM etf_bar WHERE {pit} AND trade_date BETWEEN DATE '{start}' AND DATE '{end_s}'",
    )
    etf_df["trade_date"] = pd.to_datetime(etf_df["trade_date"])
    etf_df["adj_open"] = etf_df["open"] * etf_df["adj_factor"]
    etf_raw_close = etf_df.pivot_table(index="trade_date", columns="ts_code", values="close", aggfunc="last").sort_index()
    etf_adj_open = etf_df.pivot_table(index="trade_date", columns="ts_code", values="adj_open", aggfunc="last").sort_index()
    etf_adj_close = etf_df.pivot_table(index="trade_date", columns="ts_code", values="adj_close", aggfunc="last").sort_index()
    etf_volume = etf_df.pivot_table(index="trade_date", columns="ts_code", values="volume", aggfunc="last").sort_index()
    etf_amount = etf_df.pivot_table(index="trade_date", columns="ts_code", values="amount", aggfunc="last").sort_index()

    mv_df = _ro_query(
        db_path,
        f"SELECT index_code, trade_date, pe_ttm, pe_median, pe_static "
        f"FROM market_valuation_daily WHERE {pit} AND trade_date <= DATE '{end_s}'",
    )
    mv_df["trade_date"] = pd.to_datetime(mv_df["trade_date"])
    sub_a = mv_df[mv_df["index_code"] == "ALL_A"].drop_duplicates("trade_date", keep="last").sort_values("trade_date").set_index("trade_date")
    alla_pe = sub_a["pe_median"].where(sub_a["pe_median"].notna(), sub_a["pe_ttm"]) if not sub_a.empty else pd.Series(dtype=float)
    sub_h = mv_df[mv_df["index_code"] == "000300.SH"].drop_duplicates("trade_date", keep="last").sort_values("trade_date").set_index("trade_date")
    hs300_pe = sub_h["pe_ttm"].where(sub_h["pe_ttm"].notna(), sub_h["pe_static"]) if not sub_h.empty else pd.Series(dtype=float)
    sub_c = mv_df[mv_df["index_code"] == "399006.SZ"].drop_duplicates("trade_date", keep="last").sort_values("trade_date").set_index("trade_date")
    cyb_pe = sub_c["pe_ttm"] if not sub_c.empty else pd.Series(dtype=float)

    rate_df = _ro_query(
        db_path,
        f"SELECT trade_date, cn_10y, us_10y FROM macro_rate_daily WHERE {pit} AND trade_date <= DATE '{end_s}'",
    )
    rate_df["trade_date"] = pd.to_datetime(rate_df["trade_date"])
    rate_df = rate_df.drop_duplicates("trade_date", keep="last").sort_values("trade_date").set_index("trade_date")
    cn10y = pd.to_numeric(rate_df["cn_10y"], errors="coerce").dropna() if not rate_df.empty else pd.Series(dtype=float)
    us10y = pd.to_numeric(rate_df["us_10y"], errors="coerce").dropna() if not rate_df.empty else pd.Series(dtype=float)

    mgn_df = _ro_query(
        db_path,
        f"SELECT trade_date, margin_balance FROM margin_daily WHERE {pit} AND exchange = 'SSE' AND trade_date <= DATE '{end_s}'",
    )
    mgn_df["trade_date"] = pd.to_datetime(mgn_df["trade_date"])
    sse_margin = (
        mgn_df.drop_duplicates("trade_date", keep="last")
        .sort_values("trade_date")
        .set_index("trade_date")["margin_balance"]
        if not mgn_df.empty
        else pd.Series(dtype=float)
    )

    sh_df = _ro_query(
        db_path,
        f"SELECT ts_code, name, etf_group, trade_date, shares, close, volume, amount, net_flow_cny, aum_cny "
        f"FROM etf_share_daily WHERE {pit} AND trade_date <= DATE '{end_s}'",
    )

    return MacroMarketBundle(
        as_of=resolved,
        index_close=index_close,
        index_high=index_high,
        index_low=index_low,
        index_volume=index_volume,
        industry_close=industry_close,
        industry_name_close=industry_name_close,
        industry_amount=industry_amount,
        etf_raw_close=etf_raw_close,
        etf_adj_open=etf_adj_open,
        etf_adj_close=etf_adj_close,
        etf_volume=etf_volume,
        etf_amount=etf_amount,
        alla_pe=alla_pe,
        cyb_pe=cyb_pe,
        hs300_pe=hs300_pe,
        cn10y=cn10y,
        us10y=us10y,
        sse_margin=sse_margin,
        etf_share_df=sh_df,
    )


def load_stock_pool_bundle(
    pool: Literal["core41", "control"] = "core41",
    *,
    as_of: AsOf | str | date = "2026-12-30",
    tg_db_path: Path = DEFAULT_TG_DB,
    control_db_path: Path = DEFAULT_CONTROL_DB,
    start: str = "2016-01-01",
) -> StockPoolBundle:
    """Load unified OHLCV + adjustment + share-count + PIT quarterly financial panels."""
    resolved = AsOf.parse(as_of)
    end_s = resolved.value.isoformat()

    if pool == "core41":
        uni = load_universe()
        meta = pd.DataFrame(
            [
                {
                    "ts_code": s.ts_code,
                    "name": s.name,
                    "group_tag": s.bucket,
                    "risk_bucket": s.risk_bucket or s.bucket,
                    "term_pe": float(s.term_pe) if s.term_pe else 25.0,
                    "tradable": bool(s.tradable),
                }
                for s in uni.stocks
            ]
        )
        pit = (
            f"knowledge_time <= TIMESTAMP '{end_s} 23:59:59' "
            f"AND event_time <= DATE '{end_s}'"
        )
        codes_q = ", ".join(f"'{c}'" for c in meta["ts_code"])
        bars = _ro_query(
            tg_db_path,
            f"SELECT ts_code, trade_date, open, high, low, close, volume, amount "
            f"FROM equity_bar WHERE {pit} AND freq = '1d' AND ts_code IN ({codes_q}) "
            f"AND trade_date BETWEEN DATE '{start}' AND DATE '{end_s}'",
        )
        adjs = _ro_query(
            tg_db_path,
            f"SELECT ts_code, trade_date, adj_factor FROM adj_factor "
            f"WHERE {pit} AND ts_code IN ({codes_q}) AND trade_date BETWEEN DATE '{start}' AND DATE '{end_s}'",
        )
        bars["trade_date"] = pd.to_datetime(bars["trade_date"]).dt.normalize().astype("datetime64[ns]")
        adjs["trade_date"] = pd.to_datetime(adjs["trade_date"]).dt.normalize().astype("datetime64[ns]")
        m = bars.merge(adjs, on=["ts_code", "trade_date"], how="left").sort_values(["ts_code", "trade_date"])
        m["adj_factor"] = m.groupby("ts_code")["adj_factor"].ffill().bfill().fillna(1.0)
        for col in ("open", "high", "low", "close"):
            m[f"adj_{col}"] = m[col] * m["adj_factor"]

        raw_close = m.pivot_table(index="trade_date", columns="ts_code", values="close", aggfunc="last").sort_index()
        adj_open = m.pivot_table(index="trade_date", columns="ts_code", values="adj_open", aggfunc="last").sort_index()
        adj_high = m.pivot_table(index="trade_date", columns="ts_code", values="adj_high", aggfunc="last").sort_index()
        adj_low = m.pivot_table(index="trade_date", columns="ts_code", values="adj_low", aggfunc="last").sort_index()
        adj_close = m.pivot_table(index="trade_date", columns="ts_code", values="adj_close", aggfunc="last").sort_index()
        volume = m.pivot_table(index="trade_date", columns="ts_code", values="volume", aggfunc="last").sort_index()
        amount = m.pivot_table(index="trade_date", columns="ts_code", values="amount", aggfunc="last").sort_index()

        # Reconstruct split-consistent historical share count:
        # Since adj_factor scales proportionally with share splits/dividends (mostly splits for share count),
        # `static_shares_now * (adj_factor_t / adj_factor_now)` corrects major split distortions!
        # We store static shares here and also let Dossier 3 compare static vs split-adjusted!
        shares_df = pd.DataFrame(index=raw_close.index, columns=raw_close.columns, dtype=float)
        if SHARES_CACHE_PATH.exists():
            sc = pd.read_csv(SHARES_CACHE_PATH)
            for _, r in sc.iterrows():
                tc = str(r["ts_code"])
                if tc in shares_df.columns and pd.notna(r.get("total_shares_yi")):
                    shares_df[tc] = float(r["total_shares_yi"])

        fin_pit = pd.DataFrame()
        if FIN_CACHE_PATH.exists():
            fin_all = pd.read_csv(FIN_CACHE_PATH)
            fin_all["report_dt"] = pd.to_datetime(fin_all["report_dt"])
            fin_all["notice_dt"] = pd.to_datetime(fin_all["notice_dt"])
            fin_pit = fin_all[fin_all["notice_dt"] <= pd.Timestamp(resolved.value)].copy()

        return StockPoolBundle(
            pool_name="core41",
            meta=meta,
            raw_close=raw_close,
            adj_open=adj_open,
            adj_high=adj_high,
            adj_low=adj_low,
            adj_close=adj_close,
            volume=volume,
            amount=amount,
            shares_yi=shares_df,
            fin_pit=fin_pit,
        )

    # Unbiased control pool
    if not control_db_path.exists():
        raise FileNotFoundError(
            f"Control pool DB not found at {control_db_path}. Run `uv run python -m prosecutor build-control` first."
        )
    cu = _ro_query(control_db_path, "SELECT ts_code, name, board FROM control_universe ORDER BY ts_code")
    meta = pd.DataFrame(
        {
            "ts_code": cu["ts_code"],
            "name": cu["name"],
            "group_tag": cu["board"],
            "risk_bucket": cu["board"],
            "term_pe": 25.0,
            "tradable": True,
        }
    )
    cb = _ro_query(
        control_db_path,
        f"SELECT * FROM control_bars WHERE trade_date BETWEEN DATE '{start}' AND DATE '{end_s}'",
    )
    cb["trade_date"] = pd.to_datetime(cb["trade_date"]).dt.normalize().astype("datetime64[ns]")
    raw_close = cb.pivot_table(index="trade_date", columns="ts_code", values="close", aggfunc="last").sort_index()
    adj_open = cb.pivot_table(index="trade_date", columns="ts_code", values="adj_open", aggfunc="last").sort_index()
    adj_high = cb.pivot_table(index="trade_date", columns="ts_code", values="adj_high", aggfunc="last").sort_index()
    adj_low = cb.pivot_table(index="trade_date", columns="ts_code", values="adj_low", aggfunc="last").sort_index()
    adj_close = cb.pivot_table(index="trade_date", columns="ts_code", values="adj_close", aggfunc="last").sort_index()
    volume = cb.pivot_table(index="trade_date", columns="ts_code", values="volume", aggfunc="last").sort_index()
    amount = cb.pivot_table(index="trade_date", columns="ts_code", values="amount", aggfunc="last").sort_index()
    out_sh = cb.pivot_table(index="trade_date", columns="ts_code", values="outstanding_share", aggfunc="last").sort_index()
    shares_yi = out_sh / 1e8

    fin_pit = pd.DataFrame()
    conn = duckdb.connect(str(control_db_path), read_only=True)
    try:
        has_fin = conn.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = 'control_financials_pit'"
        ).fetchone()[0] > 0
        if has_fin:
            fin_all = conn.execute("SELECT * FROM control_financials_pit").df()
            fin_all["report_dt"] = pd.to_datetime(fin_all["report_dt"])
            fin_all["notice_dt"] = pd.to_datetime(fin_all["notice_dt"])
            fin_pit = fin_all[fin_all["notice_dt"] <= pd.Timestamp(resolved.value)].copy()
    finally:
        conn.close()

    return StockPoolBundle(
        pool_name="control_unbiased",
        meta=meta,
        raw_close=raw_close,
        adj_open=adj_open,
        adj_high=adj_high,
        adj_low=adj_low,
        adj_close=adj_close,
        volume=volume,
        amount=amount,
        shares_yi=shares_yi,
        fin_pit=fin_pit,
    )
