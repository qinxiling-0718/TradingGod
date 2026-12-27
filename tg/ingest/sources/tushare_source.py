"""Tushare source adapter.

Available on the current token: trade_cal, stock_basic, daily, adj_factor,
daily_basic, dividend, index_daily. SW indices, financial statements and
forecast APIs are not permitted; AKShare covers those.
"""

from __future__ import annotations

import os
import time
from typing import Optional

import pandas as pd

from tg.ingest.normalize import attach_meta, new_run_id, parse_date
from tg.kernel.config import load_env


def _compact(date_text: str) -> str:
    return date_text.replace("-", "")


def _exchange_of(ts_code: str) -> str:
    return ts_code.split(".")[-1] if "." in ts_code else "UNKNOWN"


def normalize_trade_cal(df: pd.DataFrame, run_id: str) -> pd.DataFrame:
    out = pd.DataFrame(
        {
            "exchange": "SSE",
            "cal_date": pd.to_datetime(df["cal_date"].astype(str), format="%Y%m%d").dt.date,
            "is_open": df["is_open"].astype(int).astype(bool),
            "prev_trade_date": pd.to_datetime(
                df["pretrade_date"].astype(str), format="%Y%m%d", errors="coerce"
            ).dt.date,
            "next_trade_date": pd.NaT,
        }
    )
    out = out.sort_values("cal_date").reset_index(drop=True)
    out["next_trade_date"] = out["cal_date"].shift(-1)
    return attach_meta(
        out,
        event_time=pd.to_datetime(out["cal_date"]),
        knowledge_time=pd.to_datetime(out["cal_date"]),
        source="tushare:trade_cal",
        quality="ok",
        run_id=run_id,
    )


def normalize_stock_basic(df: pd.DataFrame, run_id: str) -> pd.DataFrame:
    list_dates = pd.to_datetime(
        df["list_date"].astype(str), format="%Y%m%d", errors="coerce"
    )
    delist_dates = pd.to_datetime(
        df.get("delist_date", pd.Series([None] * len(df))).astype(str),
        format="%Y%m%d",
        errors="coerce",
    )
    out = pd.DataFrame(
        {
            "ts_code": df["ts_code"].astype(str),
            "symbol": df["symbol"].astype(str),
            "name": df["name"].astype(str),
            "exchange": df["ts_code"].astype(str).map(_exchange_of),
            "board": df.get("market", pd.Series([None] * len(df))),
            "list_date": list_dates.dt.date,
            "delist_date": delist_dates.dt.date,
            "industry_l1": None,
            "industry_l2": df.get("industry"),
            "status": "listed",
        }
    )
    event = list_dates.fillna(pd.Timestamp("1990-01-01"))
    return attach_meta(
        out,
        event_time=event,
        knowledge_time=event,
        source="tushare:stock_basic",
        quality="ok",
        run_id=run_id,
    )


def normalize_daily(df: pd.DataFrame, run_id: str) -> pd.DataFrame:
    trade_date = pd.to_datetime(df["trade_date"].astype(str), format="%Y%m%d")
    out = pd.DataFrame(
        {
            "ts_code": df["ts_code"].astype(str),
            "trade_date": trade_date.dt.date,
            "freq": "1d",
            "open": pd.to_numeric(df["open"], errors="coerce"),
            "high": pd.to_numeric(df["high"], errors="coerce"),
            "low": pd.to_numeric(df["low"], errors="coerce"),
            "close": pd.to_numeric(df["close"], errors="coerce"),
            "pre_close": pd.to_numeric(df["pre_close"], errors="coerce"),
            "volume": pd.to_numeric(df["vol"], errors="coerce") * 100.0,
            "amount": pd.to_numeric(df["amount"], errors="coerce") * 1000.0,
        }
    )
    return attach_meta(
        out,
        event_time=trade_date,
        knowledge_time=trade_date + pd.Timedelta(hours=15),
        source="tushare:daily",
        quality="ok",
        run_id=run_id,
    )


def normalize_adj_factor(df: pd.DataFrame, run_id: str) -> pd.DataFrame:
    trade_date = pd.to_datetime(df["trade_date"].astype(str), format="%Y%m%d")
    out = pd.DataFrame(
        {
            "ts_code": df["ts_code"].astype(str),
            "trade_date": trade_date.dt.date,
            "adj_factor": pd.to_numeric(df["adj_factor"], errors="coerce"),
        }
    )
    return attach_meta(
        out,
        event_time=trade_date,
        knowledge_time=trade_date + pd.Timedelta(hours=15),
        source="tushare:adj_factor",
        quality="ok",
        run_id=run_id,
    )


def normalize_daily_basic(df: pd.DataFrame, run_id: str) -> pd.DataFrame:
    trade_date = pd.to_datetime(df["trade_date"].astype(str), format="%Y%m%d")
    out = pd.DataFrame(
        {
            "ts_code": df["ts_code"].astype(str),
            "trade_date": trade_date.dt.date,
            "close": pd.to_numeric(df.get("close"), errors="coerce"),
            "turnover_rate": pd.to_numeric(df.get("turnover_rate"), errors="coerce"),
            "turnover_rate_f": pd.to_numeric(df.get("turnover_rate_f"), errors="coerce"),
            "volume_ratio": pd.to_numeric(df.get("volume_ratio"), errors="coerce"),
            "pe": pd.to_numeric(df.get("pe"), errors="coerce"),
            "pe_ttm": pd.to_numeric(df.get("pe_ttm"), errors="coerce"),
            "pb": pd.to_numeric(df.get("pb"), errors="coerce"),
            "ps": pd.to_numeric(df.get("ps"), errors="coerce"),
            "ps_ttm": pd.to_numeric(df.get("ps_ttm"), errors="coerce"),
            "dv_ratio": pd.to_numeric(df.get("dv_ratio"), errors="coerce"),
            "dv_ttm": pd.to_numeric(df.get("dv_ttm"), errors="coerce"),
            "total_mv": pd.to_numeric(df.get("total_mv"), errors="coerce") * 1e4,
            "circ_mv": pd.to_numeric(df.get("circ_mv"), errors="coerce") * 1e4,
        }
    )
    return attach_meta(
        out,
        event_time=trade_date,
        knowledge_time=trade_date + pd.Timedelta(hours=15),
        source="tushare:daily_basic",
        quality="ok",
        run_id=run_id,
    )


def normalize_dividend(df: pd.DataFrame, run_id: str) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame()
    frame = df.copy()
    frame["ex_date_parsed"] = pd.to_datetime(
        frame["ex_date"].astype(str), format="%Y%m%d", errors="coerce"
    )
    frame["ann_date_parsed"] = pd.to_datetime(
        frame["ann_date"].astype(str), format="%Y%m%d", errors="coerce"
    )
    frame["record_date_parsed"] = pd.to_datetime(
        frame["record_date"].astype(str), format="%Y%m%d", errors="coerce"
    )
    frame = frame.dropna(subset=["ex_date_parsed"])

    cash = frame[pd.to_numeric(frame.get("cash_div"), errors="coerce").fillna(0) > 0]
    split = frame[pd.to_numeric(frame.get("stk_div"), errors="coerce").fillna(0) > 0]

    rows = []
    for _, row in cash.iterrows():
        rows.append(
            {
                "ts_code": str(row["ts_code"]),
                "ex_date": row["ex_date_parsed"].date(),
                "action_type": "cash_dividend",
                "cash_div": float(row.get("cash_div") or 0.0),
                "split_ratio": None,
                "record_date": (
                    row["record_date_parsed"].date()
                    if pd.notna(row["record_date_parsed"])
                    else None
                ),
                "_ann": row["ann_date_parsed"],
            }
        )
    for _, row in split.iterrows():
        rows.append(
            {
                "ts_code": str(row["ts_code"]),
                "ex_date": row["ex_date_parsed"].date(),
                "action_type": "stock_split",
                "cash_div": None,
                "split_ratio": float(row.get("stk_div") or 0.0),
                "record_date": (
                    row["record_date_parsed"].date()
                    if pd.notna(row["record_date_parsed"])
                    else None
                ),
                "_ann": row["ann_date_parsed"],
            }
        )
    if not rows:
        return pd.DataFrame()
    out = pd.DataFrame(rows)
    quality = out["_ann"].isna().map({True: "partial", False: "ok"})
    knowledge = out["_ann"].fillna(pd.to_datetime(out["ex_date"]))
    knowledge = pd.to_datetime(knowledge) + pd.Timedelta(hours=18)
    out = out.drop(columns=["_ann"]).drop_duplicates(
        subset=["ts_code", "ex_date", "action_type"], keep="last"
    )
    quality = quality.loc[out.index]
    knowledge = knowledge.loc[out.index]
    return attach_meta(
        out,
        event_time=pd.to_datetime(out["ex_date"]),
        knowledge_time=knowledge,
        source="tushare:dividend",
        quality="ok",
        run_id=run_id,
    ).assign(quality_flag=quality)


INDEX_NAMES = {
    "000300.SH": "沪深300",
    "000905.SH": "中证500",
    "000852.SH": "中证1000",
    "000001.SH": "上证指数",
    "399006.SZ": "创业板指",
}


def normalize_index_daily(df: pd.DataFrame, run_id: str) -> pd.DataFrame:
    trade_date = pd.to_datetime(df["trade_date"].astype(str), format="%Y%m%d")
    out = pd.DataFrame(
        {
            "index_code": df["ts_code"].astype(str),
            "index_name": df["ts_code"].astype(str).map(INDEX_NAMES),
            "trade_date": trade_date.dt.date,
            "open": pd.to_numeric(df["open"], errors="coerce"),
            "high": pd.to_numeric(df["high"], errors="coerce"),
            "low": pd.to_numeric(df["low"], errors="coerce"),
            "close": pd.to_numeric(df["close"], errors="coerce"),
            "pre_close": pd.to_numeric(df["pre_close"], errors="coerce"),
            "volume": pd.to_numeric(df.get("vol"), errors="coerce") * 100.0,
            "amount": pd.to_numeric(df.get("amount"), errors="coerce") * 1000.0,
        }
    )
    return attach_meta(
        out,
        event_time=trade_date,
        knowledge_time=trade_date + pd.Timedelta(hours=15),
        source="tushare:index_daily",
        quality="ok",
        run_id=run_id,
    )


class TushareSource:
    name = "tushare"

    def __init__(self, token: Optional[str] = None):
        load_env()
        self._token = token or os.getenv("TUSHARE_TOKEN", "")
        if not self._token:
            raise RuntimeError(
                "TUSHARE_TOKEN is missing. Add it to .env or the environment."
            )
        import tushare as ts

        ts.set_token(self._token)
        self.pro = ts.pro_api()

    def _call(self, fn, **kwargs):
        last: Exception | None = None
        for attempt in range(3):
            try:
                return fn(**kwargs)
            except Exception as exc:  # noqa: BLE001 - vendor errors are opaque
                last = exc
                message = str(exc)
                if "频率超限" in message:
                    # Hourly/daily quotas must not be retried in a loop.
                    raise RuntimeError(message) from exc
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"Tushare call failed: {last}")

    def fetch_trade_cal(self, start: str, end: str) -> pd.DataFrame:
        df = self._call(
            self.pro.trade_cal,
            exchange="SSE",
            start_date=_compact(start),
            end_date=_compact(end),
        )
        return normalize_trade_cal(df, new_run_id("tushare-cal"))

    def fetch_stock_basic(self) -> pd.DataFrame:
        df = self._call(
            self.pro.stock_basic,
            exchange="",
            list_status="L",
            fields="ts_code,symbol,name,area,industry,market,list_date,delist_date",
        )
        return normalize_stock_basic(df, new_run_id("tushare-basic"))

    def fetch_daily(self, ts_codes: list[str], start: str, end: str) -> pd.DataFrame:
        frames = []
        run_id = new_run_id("tushare-daily")
        for index, code in enumerate(ts_codes, start=1):
            try:
                df = self._call(
                    self.pro.daily,
                    ts_code=code,
                    start_date=_compact(start),
                    end_date=_compact(end),
                )
                if df is not None and not df.empty:
                    frames.append(normalize_daily(df, run_id))
            except Exception as exc:  # noqa: BLE001
                print(f"  [tushare] daily {code} failed: {str(exc)[:80]}")
            if index % 20 == 0:
                print(f"  [tushare] daily {index}/{len(ts_codes)}")
            time.sleep(1.25)  # 50 requests/minute quota
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def fetch_adj_factor(
        self, ts_codes: list[str], start: str, end: str
    ) -> pd.DataFrame:
        frames = []
        run_id = new_run_id("tushare-adj")
        for index, code in enumerate(ts_codes, start=1):
            try:
                df = self._call(
                    self.pro.adj_factor,
                    ts_code=code,
                    start_date=_compact(start),
                    end_date=_compact(end),
                )
                if df is not None and not df.empty:
                    frames.append(normalize_adj_factor(df, run_id))
            except Exception as exc:  # noqa: BLE001
                print(f"  [tushare] adj_factor {code} failed: {str(exc)[:80]}")
            if index % 20 == 0:
                print(f"  [tushare] adj_factor {index}/{len(ts_codes)}")
            time.sleep(0.15)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def fetch_daily_basic(
        self, ts_codes: list[str], start: str, end: str
    ) -> pd.DataFrame:
        frames = []
        run_id = new_run_id("tushare-valuation")
        for index, code in enumerate(ts_codes, start=1):
            try:
                df = self._call(
                    self.pro.daily_basic,
                    ts_code=code,
                    start_date=_compact(start),
                    end_date=_compact(end),
                )
                if df is not None and not df.empty:
                    frames.append(normalize_daily_basic(df, run_id))
            except Exception as exc:  # noqa: BLE001
                print(f"  [tushare] daily_basic {code} failed: {str(exc)[:80]}")
            if index % 20 == 0:
                print(f"  [tushare] daily_basic {index}/{len(ts_codes)}")
            time.sleep(0.35)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def fetch_dividend(self, ts_codes: list[str]) -> pd.DataFrame:
        frames = []
        run_id = new_run_id("tushare-dividend")
        for index, code in enumerate(ts_codes, start=1):
            try:
                df = self._call(self.pro.dividend, ts_code=code)
                if df is not None and not df.empty:
                    normalized = normalize_dividend(df, run_id)
                    if not normalized.empty:
                        frames.append(normalized)
            except Exception as exc:  # noqa: BLE001
                print(f"  [tushare] dividend {code} failed: {str(exc)[:80]}")
            if index % 20 == 0:
                print(f"  [tushare] dividend {index}/{len(ts_codes)}")
            time.sleep(0.35)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def fetch_index_daily(
        self, index_codes: list[str], start: str, end: str
    ) -> pd.DataFrame:
        frames = []
        run_id = new_run_id("tushare-index")
        for code in index_codes:
            df = self._call(
                self.pro.index_daily,
                ts_code=code,
                start_date=_compact(start),
                end_date=_compact(end),
            )
            if df is not None and not df.empty:
                frames.append(normalize_index_daily(df, run_id))
            time.sleep(0.15)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
