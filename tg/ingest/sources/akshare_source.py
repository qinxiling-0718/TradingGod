"""AKShare source adapter.

Covers the gaps in the current Tushare token: SW industry index history,
SW industry valuation, Sina financial statements (with announcement dates),
and THS analyst consensus snapshots.
"""

from __future__ import annotations

import time
from datetime import date, datetime
from typing import Iterable, Optional

import pandas as pd

from tg.ingest.normalize import attach_meta, new_run_id, parse_date

SW_L1_SECTOR_MAP: dict[str, tuple[str, str]] = {
    "801010": ("sw_agriculture", "农林牧渔"),
    "801030": ("sw_chemical", "基础化工"),
    "801040": ("sw_steel", "钢铁"),
    "801050": ("sw_nonferrous", "有色金属"),
    "801080": ("sw_electronics", "电子"),
    "801880": ("sw_auto_l1", "汽车"),
    "801110": ("sw_home_appliance", "家用电器"),
    "801120": ("sw_food_beverage", "食品饮料"),
    "801130": ("sw_textile_apparel", "纺织服饰"),
    "801140": ("sw_light_mfg", "轻工制造"),
    "801150": ("sw_pharma", "医药生物"),
    "801160": ("sw_utilities", "公用事业"),
    "801170": ("sw_transportation", "交通运输"),
    "801180": ("sw_real_estate", "房地产"),
    "801200": ("sw_retail", "商贸零售"),
    "801210": ("sw_social_services", "社会服务"),
    "801780": ("sw_bank", "银行"),
    "801790": ("sw_nonbank_fin", "非银金融"),
    "801230": ("sw_conglomerate", "综合"),
    "801710": ("sw_building_materials", "建筑材料"),
    "801720": ("sw_building_decoration", "建筑装饰"),
    "801730": ("sw_electric_equipment", "电力设备"),
    "801890": ("sw_machinery_l1", "机械设备"),
    "801740": ("sw_national_defense", "国防军工"),
    "801750": ("sw_computer_l1", "计算机"),
    "801760": ("sw_media", "传媒"),
    "801770": ("sw_telecom_l1", "通信"),
    "801950": ("sw_coal", "煤炭"),
    "801960": ("sw_petroleum", "石油石化"),
    "801970": ("sw_env_protection", "环保"),
    "801980": ("sw_beauty_care", "美容护理"),
}

SW_L1_SECTOR_CODES: tuple[str, ...] = tuple(
    sector_code for sector_code, _ in SW_L1_SECTOR_MAP.values()
)

# Superset preserving legacy L2 tech sub-sectors alongside all 31 official SW L1 industries.
SW_SECTOR_MAP: dict[str, tuple[str, str]] = {
    **SW_L1_SECTOR_MAP,
    "801081": ("sw_semiconductor", "半导体"),
    "801084": ("sw_optoelectronics", "光学光电子"),
    "801101": ("sw_computer_equipment", "计算机设备"),
    "801103": ("sw_it_services", "IT服务"),
    "801104": ("sw_software", "软件开发"),
    "801102": ("sw_telecom_equipment", "通信设备"),
    "801223": ("sw_telecom_services", "通信服务"),
    "801074": ("sw_specialized_equipment", "专用设备"),
}


def _compact(value: str) -> str:
    return value.replace("-", "")


def _sina_code(ts_code: str) -> str:
    code, exchange = ts_code.split(".")
    return {"SH": "sh", "SZ": "sz", "BJ": "bj"}.get(exchange, "sh") + code


def _legal_deadline(report_period: date) -> date:
    if report_period.month == 3:
        return date(report_period.year, 4, 30)
    if report_period.month == 6:
        return date(report_period.year, 8, 31)
    if report_period.month == 9:
        return date(report_period.year, 10, 31)
    return date(report_period.year + 1, 4, 30)


def normalize_sw_prices(df: pd.DataFrame, sw_code: str, run_id: str) -> pd.DataFrame:
    sector_code, sector_name = SW_SECTOR_MAP.get(
        sw_code, (f"sw_{sw_code}", sw_code)
    )
    trade_date = pd.to_datetime(df["日期"])
    out = pd.DataFrame(
        {
            "sector_code": sector_code,
            "sector_name": sector_name,
            "trade_date": trade_date.dt.date,
            "open": pd.to_numeric(df["开盘"], errors="coerce"),
            "high": pd.to_numeric(df["最高"], errors="coerce"),
            "low": pd.to_numeric(df["最低"], errors="coerce"),
            "close": pd.to_numeric(df["收盘"], errors="coerce"),
            "volume": pd.to_numeric(df["成交量"], errors="coerce"),
            "amount": pd.to_numeric(df["成交额"], errors="coerce"),
            "sw_code": sw_code,
        }
    )
    return attach_meta(
        out,
        event_time=trade_date,
        knowledge_time=trade_date + pd.Timedelta(hours=15),
        source="akshare:sw_index",
        quality="ok",
        run_id=run_id,
    )


def normalize_sw_valuation(df: pd.DataFrame, run_id: str) -> pd.DataFrame:
    trade_date = pd.to_datetime(df["发布日期"])
    out = pd.DataFrame(
        {
            "index_code": df["指数代码"].astype(str) + ".SI",
            "sector_name": df["指数名称"].astype(str),
            "trade_date": trade_date.dt.date,
            "pe_ttm": pd.to_numeric(df["市盈率"], errors="coerce"),
            "pb": pd.to_numeric(df["市净率"], errors="coerce"),
            "dividend_yield": pd.to_numeric(df["股息率"], errors="coerce") / 100.0,
            "float_mv": pd.to_numeric(df["流通市值"], errors="coerce") * 1e8,
            "total_mv": None,
        }
    )
    return attach_meta(
        out,
        event_time=trade_date,
        knowledge_time=trade_date + pd.Timedelta(hours=15),
        source="akshare:sw_analysis",
        quality="ok",
        run_id=run_id,
    )


def _select(frame: pd.DataFrame, column: str) -> pd.Series:
    if column in frame.columns:
        return frame[column]
    return pd.Series([None] * len(frame), index=frame.index)


def _prepare_statement(df: pd.DataFrame, ts_code: str, run_id: str) -> pd.DataFrame:
    frame = df.copy()
    if "类型" in frame.columns:
        frame = frame[frame["类型"].astype(str).str.contains("合并", na=False)]
    frame["report_period"] = frame["报告日"].map(parse_date)
    # Sina's 公告日期 is unreliable for older rows; 更新日期 tracks when the
    # vendor actually published/updated the statement. Add one day for safety.
    updated_raw = (
        frame["更新日期"] if "更新日期" in frame.columns else pd.Series([None] * len(frame))
    )
    updated = pd.to_datetime(updated_raw, errors="coerce")
    announced = frame["公告日期"].map(parse_date)
    knowledge = updated.dt.normalize() + pd.Timedelta(days=1)
    frame["ann_date"] = knowledge.dt.date
    frame["ann_date"] = frame["ann_date"].where(frame["ann_date"].notna(), announced)
    frame = frame.dropna(subset=["report_period"])
    frame = frame.drop_duplicates(
        subset=["report_period", "ann_date"], keep="last"
    ).sort_values(["report_period", "ann_date"])
    frame["rev"] = frame.groupby("report_period").cumcount() + 1
    frame["ts_code"] = ts_code
    return frame


def normalize_income(df: pd.DataFrame, ts_code: str, run_id: str) -> pd.DataFrame:
    frame = _prepare_statement(df, ts_code, run_id)
    out = pd.DataFrame(
        {
            "ts_code": frame["ts_code"],
            "report_period": frame["report_period"],
            "rev": frame["rev"],
            "ann_date": frame["ann_date"],
            "revenue": pd.to_numeric(_select(frame, "营业总收入"), errors="coerce"),
            "net_profit": pd.to_numeric(
                _select(frame, "归属于母公司所有者的净利润"), errors="coerce"
            ),
            "eps": pd.to_numeric(_select(frame, "基本每股收益"), errors="coerce"),
            "yoy": None,
        }
    )
    out = out.dropna(subset=["revenue"])
    quality = out["ann_date"].isna().map({True: "estimated", False: "ok"})
    knowledge = out["ann_date"].where(
        out["ann_date"].notna(),
        out["report_period"].map(_legal_deadline),
    )
    out["ann_date"] = knowledge
    return attach_meta(
        out,
        event_time=pd.to_datetime(out["report_period"]),
        knowledge_time=pd.to_datetime(knowledge) + pd.Timedelta(hours=18),
        source="akshare:sina_income",
        quality="ok",
        run_id=run_id,
    ).assign(quality_flag=quality)


def normalize_balance(df: pd.DataFrame, ts_code: str, run_id: str) -> pd.DataFrame:
    frame = _prepare_statement(df, ts_code, run_id)
    cash = pd.to_numeric(_select(frame, "货币资金"), errors="coerce").fillna(0)
    short_debt = pd.to_numeric(_select(frame, "短期借款"), errors="coerce").fillna(0)
    long_debt = pd.to_numeric(_select(frame, "长期借款"), errors="coerce").fillna(0)
    bonds = pd.to_numeric(_select(frame, "应付债券"), errors="coerce").fillna(0)
    equity = pd.to_numeric(
        _select(frame, "所有者权益(或股东权益)合计"), errors="coerce"
    )
    if equity.isna().all():
        equity = pd.to_numeric(
            _select(frame, "归属于母公司股东权益合计"), errors="coerce"
        )
    out = pd.DataFrame(
        {
            "ts_code": frame["ts_code"],
            "report_period": frame["report_period"],
            "rev": frame["rev"],
            "ann_date": frame["ann_date"],
            "total_assets": pd.to_numeric(_select(frame, "资产总计"), errors="coerce"),
            "total_equity": equity,
            "net_debt": short_debt + long_debt + bonds - cash,
        }
    )
    quality = out["ann_date"].isna().map({True: "estimated", False: "ok"})
    knowledge = out["ann_date"].where(
        out["ann_date"].notna(),
        out["report_period"].map(_legal_deadline),
    )
    out["ann_date"] = knowledge
    return attach_meta(
        out,
        event_time=pd.to_datetime(out["report_period"]),
        knowledge_time=pd.to_datetime(knowledge) + pd.Timedelta(hours=18),
        source="akshare:sina_balance",
        quality="ok",
        run_id=run_id,
    ).assign(quality_flag=quality)


def normalize_cashflow(df: pd.DataFrame, ts_code: str, run_id: str) -> pd.DataFrame:
    frame = _prepare_statement(df, ts_code, run_id)
    ocf = pd.to_numeric(
        _select(frame, "经营活动产生的现金流量净额"), errors="coerce"
    )
    capex = pd.to_numeric(
        _select(frame, "购建固定资产、无形资产和其他长期资产所支付的现金"),
        errors="coerce",
    )
    out = pd.DataFrame(
        {
            "ts_code": frame["ts_code"],
            "report_period": frame["report_period"],
            "rev": frame["rev"],
            "ann_date": frame["ann_date"],
            "ocf": ocf,
            "capex": capex,
            "fcf": ocf - capex,
        }
    )
    quality = out["ann_date"].isna().map({True: "estimated", False: "ok"})
    knowledge = out["ann_date"].where(
        out["ann_date"].notna(),
        out["report_period"].map(_legal_deadline),
    )
    out["ann_date"] = knowledge
    return attach_meta(
        out,
        event_time=pd.to_datetime(out["report_period"]),
        knowledge_time=pd.to_datetime(knowledge) + pd.Timedelta(hours=18),
        source="akshare:sina_cashflow",
        quality="ok",
        run_id=run_id,
    ).assign(quality_flag=quality)


def add_revenue_yoy(income: pd.DataFrame) -> pd.DataFrame:
    if income.empty:
        return income
    frame = income.copy()
    frame["report_period"] = pd.to_datetime(frame["report_period"]).dt.date
    frame["prior_period"] = frame["report_period"].map(
        lambda value: value.replace(year=value.year - 1)
    )
    prior = frame[["ts_code", "report_period", "revenue"]].rename(
        columns={"report_period": "prior_period", "revenue": "prior_revenue"}
    )
    frame = frame.merge(prior, on=["ts_code", "prior_period"], how="left")
    frame["yoy"] = frame["revenue"] / frame["prior_revenue"] - 1.0
    return frame.drop(columns=["prior_period", "prior_revenue"])


def normalize_adj_factor(
    df: pd.DataFrame, ts_code: str, run_id: str
) -> pd.DataFrame:
    dates = pd.to_datetime(df["date"])
    out = pd.DataFrame(
        {
            "ts_code": ts_code,
            "trade_date": dates.dt.date,
            "adj_factor": pd.to_numeric(df["hfq_factor"], errors="coerce"),
        }
    ).dropna(subset=["adj_factor"])
    return attach_meta(
        out,
        event_time=dates,
        knowledge_time=dates + pd.Timedelta(hours=15),
        source="akshare:hfq_factor",
        quality="ok",
        run_id=run_id,
    )


def normalize_dividends(
    df: pd.DataFrame, ts_code: str, run_id: str
) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    frame = df.copy()
    frame["ex_date"] = pd.to_datetime(frame["除权日"], errors="coerce")
    frame["ann_date"] = pd.to_datetime(frame["实施方案公告日期"], errors="coerce")
    frame["record_date"] = pd.to_datetime(frame["股权登记日"], errors="coerce")
    frame = frame.dropna(subset=["ex_date"])
    rows = []
    for _, row in frame.iterrows():
        cash_per_10 = pd.to_numeric(row.get("派息比例"), errors="coerce")
        stock_per_10 = pd.to_numeric(row.get("送股比例"), errors="coerce")
        transfer_per_10 = pd.to_numeric(row.get("转增比例"), errors="coerce")
        cash = 0.0 if pd.isna(cash_per_10) else float(cash_per_10) / 10.0
        split = 0.0 if pd.isna(stock_per_10) else float(stock_per_10) / 10.0
        split += 0.0 if pd.isna(transfer_per_10) else float(transfer_per_10) / 10.0
        if cash > 0:
            rows.append(
                {
                    "ts_code": ts_code,
                    "ex_date": row["ex_date"].date(),
                    "action_type": "cash_dividend",
                    "cash_div": cash,
                    "split_ratio": None,
                    "record_date": (
                        row["record_date"].date()
                        if pd.notna(row["record_date"])
                        else None
                    ),
                    "_ann": row["ann_date"],
                }
            )
        if split > 0:
            rows.append(
                {
                    "ts_code": ts_code,
                    "ex_date": row["ex_date"].date(),
                    "action_type": "stock_split",
                    "cash_div": None,
                    "split_ratio": split,
                    "record_date": (
                        row["record_date"].date()
                        if pd.notna(row["record_date"])
                        else None
                    ),
                    "_ann": row["ann_date"],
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
        source="akshare:dividend_cninfo",
        quality="ok",
        run_id=run_id,
    ).assign(quality_flag=quality)


def normalize_equity_valuation(
    pe: pd.DataFrame | None,
    pb: pd.DataFrame | None,
    market_cap: pd.DataFrame | None,
    ts_code: str,
    run_id: str,
) -> pd.DataFrame:
    frames = []
    if pe is not None and not pe.empty:
        frames.append(pe.rename(columns={"value": "pe_ttm"}).set_index("date"))
    if pb is not None and not pb.empty:
        frames.append(pb.rename(columns={"value": "pb"}).set_index("date"))
    if market_cap is not None and not market_cap.empty:
        frames.append(
            market_cap.rename(columns={"value": "total_mv"}).set_index("date")
        )
    if not frames:
        return pd.DataFrame()
    merged = pd.concat(frames, axis=1).reset_index()
    merged["ts_code"] = ts_code
    merged = merged.rename(columns={"index": "trade_date", "date": "trade_date"})
    merged["trade_date"] = pd.to_datetime(merged["trade_date"]).dt.date
    pe_values = (
        pd.to_numeric(merged["pe_ttm"], errors="coerce")
        if "pe_ttm" in merged.columns
        else None
    )
    pb_values = (
        pd.to_numeric(merged["pb"], errors="coerce")
        if "pb" in merged.columns
        else None
    )
    mv_values = (
        pd.to_numeric(merged["total_mv"], errors="coerce") * 1e8
        if "total_mv" in merged.columns
        else None
    )
    out = pd.DataFrame(
        {
            "ts_code": merged["ts_code"],
            "trade_date": merged["trade_date"],
            "close": None,
            "turnover_rate": None,
            "turnover_rate_f": None,
            "volume_ratio": None,
            "pe": None,
            "pe_ttm": pe_values,
            "pb": pb_values,
            "ps": None,
            "ps_ttm": None,
            "dv_ratio": None,
            "dv_ttm": None,
            "total_mv": mv_values,
            "circ_mv": None,
        }
    ).dropna(subset=["trade_date"])
    return attach_meta(
        out,
        event_time=pd.to_datetime(out["trade_date"]),
        knowledge_time=pd.to_datetime(out["trade_date"]) + pd.Timedelta(hours=15),
        source="akshare:baidu_valuation",
        quality="ok",
        run_id=run_id,
    )


INDEX_SYMBOLS = {
    "000300.SH": ("sh000300", "沪深300"),
    "000905.SH": ("sh000905", "中证500"),
    "000852.SH": ("sh000852", "中证1000"),
    "000001.SH": ("sh000001", "上证指数"),
    "399001.SZ": ("sz399001", "深证成指"),
    "399006.SZ": ("sz399006", "创业板指"),
    "000688.SH": ("sh000688", "科创50"),
    "000015.SH": ("sh000015", "上证红利"),
    "000922.SH": ("sh000922", "中证红利"),
}


def compute_etf_adj_factor(nav_df: pd.DataFrame | None) -> pd.DataFrame:
    """Derive piecewise-constant cumulative total-return adjustment factor from ETF NAV + daily growth rate.

    On regular days raw NAV return matches daily total return; on ex-dividend or
    split dates, (1 + tr_ret) / (1 + raw_ret) captures the exact reinvestment/split factor.
    """
    if nav_df is None or nav_df.empty:
        return pd.DataFrame(columns=["trade_date", "adj_factor"])
    frame = nav_df.copy()
    dcol = "净值日期" if "净值日期" in frame.columns else frame.columns[0]
    ncol = "单位净值" if "单位净值" in frame.columns else frame.columns[1]
    gcol = "日增长率" if "日增长率" in frame.columns else (frame.columns[2] if len(frame.columns) > 2 else None)

    frame["trade_date"] = pd.to_datetime(frame[dcol], errors="coerce").dt.date
    frame["nav"] = pd.to_numeric(frame[ncol], errors="coerce")
    frame = frame.dropna(subset=["trade_date", "nav"]).drop_duplicates("trade_date", keep="last").sort_values("trade_date")
    if frame.empty or gcol is None:
        return pd.DataFrame(columns=["trade_date", "adj_factor"])

    tr_ret = pd.to_numeric(frame[gcol], errors="coerce") / 100.0
    raw_ret = frame["nav"].pct_change()
    denom = 1.0 + raw_ret
    step = (1.0 + tr_ret) / denom.where(denom > 0.05)
    # Piecewise constant on normal days (ignore <0.5% NAV rounding jitter);
    # capture exact cash dividend (>0.5%) and split/reverse-split jumps.
    clean_step = step.where(
        step.notna() & (step > 0.1) & (step < 10.0) & ((step - 1.0).abs() > 0.005),
        1.0,
    )
    clean_step.iloc[0] = 1.0
    frame["adj_factor"] = clean_step.cumprod()
    return frame[["trade_date", "adj_factor"]].reset_index(drop=True)


def normalize_etf_bars(
    sina_df: pd.DataFrame,
    nav_df: pd.DataFrame | None,
    ts_code: str,
    name: str,
    run_id: str,
) -> pd.DataFrame:
    if sina_df is None or sina_df.empty:
        return pd.DataFrame()
    frame = sina_df.copy()
    dcol = "date" if "date" in frame.columns else ("日期" if "日期" in frame.columns else frame.columns[0])
    frame["trade_date"] = pd.to_datetime(frame[dcol], errors="coerce").dt.date
    frame = frame.dropna(subset=["trade_date"]).drop_duplicates("trade_date", keep="last").sort_values("trade_date")

    def _col(names: tuple[str, ...]) -> pd.Series:
        for candidate in names:
            if candidate in frame.columns:
                return pd.to_numeric(frame[candidate], errors="coerce")
        return pd.Series([None] * len(frame), index=frame.index)

    out = pd.DataFrame(
        {
            "ts_code": ts_code,
            "name": name,
            "trade_date": frame["trade_date"],
            "open": _col(("open", "开盘")),
            "high": _col(("high", "最高")),
            "low": _col(("low", "最低")),
            "close": _col(("close", "收盘")),
            "volume": _col(("volume", "成交量")),
            "amount": _col(("amount", "成交额")),
        }
    ).dropna(subset=["close"])

    factors = compute_etf_adj_factor(nav_df)
    if not factors.empty:
        out = out.merge(factors, on="trade_date", how="left").sort_values("trade_date")
        out["adj_factor"] = out["adj_factor"].ffill().bfill().fillna(1.0)
        quality = "ok"
    else:
        out["adj_factor"] = 1.0
        quality = "partial"
    out["adj_close"] = out["close"] * out["adj_factor"]

    dates = pd.to_datetime(out["trade_date"])
    return attach_meta(
        out,
        event_time=dates,
        knowledge_time=dates + pd.Timedelta(hours=15),
        source="akshare:etf_sina_nav_adj",
        quality=quality,
        run_id=run_id,
    )


def normalize_sina_equity_bars(
    df: pd.DataFrame, ts_code: str, run_id: str
) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    frame = df.copy()
    dates = pd.to_datetime(frame["date"], errors="coerce")
    frame = frame.assign(_dt=dates).dropna(subset=["_dt"]).drop_duplicates("_dt", keep="last").sort_values("_dt")
    close = pd.to_numeric(frame["close"], errors="coerce")
    out = pd.DataFrame(
        {
            "ts_code": ts_code,
            "trade_date": frame["_dt"].dt.date,
            "freq": "1d",
            "open": pd.to_numeric(frame["open"], errors="coerce"),
            "high": pd.to_numeric(frame["high"], errors="coerce"),
            "low": pd.to_numeric(frame["low"], errors="coerce"),
            "close": close,
            "pre_close": close.shift(1),
            "volume": pd.to_numeric(frame["volume"], errors="coerce"),
            "amount": pd.to_numeric(frame.get("amount"), errors="coerce"),
        }
    ).dropna(subset=["close"])
    ev = pd.to_datetime(out["trade_date"])
    return attach_meta(
        out,
        event_time=ev,
        knowledge_time=ev + pd.Timedelta(hours=15),
        source="akshare:sina_daily",
        quality="ok",
        run_id=run_id,
    )


def normalize_margin_sse(df: pd.DataFrame, run_id: str) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    frame = df.copy()
    dates = pd.to_datetime(frame["信用交易日期"].astype(str), errors="coerce")
    frame = frame.assign(_dt=dates).dropna(subset=["_dt"]).drop_duplicates("_dt", keep="last").sort_values("_dt")
    margin_bal = pd.to_numeric(_select(frame, "融资余额"), errors="coerce")
    short_bal = pd.to_numeric(_select(frame, "融券余量金额"), errors="coerce")
    total_bal = pd.to_numeric(_select(frame, "融资融券余额"), errors="coerce")
    total_bal = total_bal.where(total_bal.notna(), margin_bal.fillna(0) + short_bal.fillna(0))
    out = pd.DataFrame(
        {
            "exchange": "SSE",
            "trade_date": frame["_dt"].dt.date,
            "margin_balance": margin_bal,
            "margin_buy": pd.to_numeric(_select(frame, "融资买入额"), errors="coerce"),
            "short_balance": short_bal,
            "short_sell_vol": pd.to_numeric(_select(frame, "融券卖出量"), errors="coerce"),
            "total_balance": total_bal,
        }
    )
    ev = pd.to_datetime(out["trade_date"])
    # Official SSE margin statistics for day T are published on T+1 morning (~08:30).
    return attach_meta(
        out,
        event_time=ev,
        knowledge_time=ev + pd.Timedelta(days=1, hours=8, minutes=30),
        source="akshare:margin_sse",
        quality="ok",
        run_id=run_id,
    )


def normalize_macro_rates(df: pd.DataFrame, run_id: str) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    frame = df.copy()
    dates = pd.to_datetime(frame["日期"], errors="coerce")
    frame = frame.assign(_dt=dates).dropna(subset=["_dt"]).drop_duplicates("_dt", keep="last").sort_values("_dt")
    out = pd.DataFrame(
        {
            "trade_date": frame["_dt"].dt.date,
            "cn_2y": pd.to_numeric(_select(frame, "中国国债收益率2年"), errors="coerce"),
            "cn_5y": pd.to_numeric(_select(frame, "中国国债收益率5年"), errors="coerce"),
            "cn_10y": pd.to_numeric(_select(frame, "中国国债收益率10年"), errors="coerce"),
            "cn_30y": pd.to_numeric(_select(frame, "中国国债收益率30年"), errors="coerce"),
            "cn_10y_2y": pd.to_numeric(_select(frame, "中国国债收益率10年-2年"), errors="coerce"),
            "us_10y": pd.to_numeric(_select(frame, "美国国债收益率10年"), errors="coerce"),
        }
    ).dropna(subset=["cn_10y"], how="all")
    ev = pd.to_datetime(out["trade_date"])
    return attach_meta(
        out,
        event_time=ev,
        knowledge_time=ev + pd.Timedelta(hours=18),
        source="akshare:bond_zh_us_rate",
        quality="ok",
        run_id=run_id,
    )


def normalize_market_valuation(
    alla_df: pd.DataFrame | None,
    hs300_df: pd.DataFrame | None,
    cyb_df: pd.DataFrame | None,
    run_id: str,
) -> pd.DataFrame:
    """Normalize LeGuLeGu All-A, HS300, and ChiNext PE series into market_valuation_daily."""
    frames: list[pd.DataFrame] = []

    if alla_df is not None and not alla_df.empty:
        f = alla_df.copy()
        dcol = "date" if "date" in f.columns else f.columns[0]
        dt = pd.to_datetime(f[dcol], errors="coerce")
        f = f.assign(_dt=dt).dropna(subset=["_dt"]).drop_duplicates("_dt", keep="last").sort_values("_dt")
        out = pd.DataFrame(
            {
                "index_code": "ALL_A",
                "index_name": "全A市场",
                "trade_date": f["_dt"].dt.date,
                "pe_ttm": pd.to_numeric(f.get("averagePETTM"), errors="coerce"),
                "pe_median": pd.to_numeric(f.get("middlePETTM"), errors="coerce"),
                "pe_static": pd.to_numeric(f.get("middlePELYR"), errors="coerce"),
            }
        ).dropna(subset=["pe_median", "pe_ttm"], how="all")
        if not out.empty:
            frames.append(out)

    if hs300_df is not None and not hs300_df.empty:
        f = hs300_df.copy()
        dcol = "日期" if "日期" in f.columns else f.columns[0]
        dt = pd.to_datetime(f[dcol], errors="coerce")
        f = f.assign(_dt=dt).dropna(subset=["_dt"]).drop_duplicates("_dt", keep="last").sort_values("_dt")
        pe_ttm = pd.to_numeric(f.get("滚动市盈率"), errors="coerce")
        pe_static = pd.to_numeric(f.get("静态市盈率"), errors="coerce")
        pe_med = pd.to_numeric(f.get("滚动市盈率中位数", f.get("静态市盈率中位数")), errors="coerce")
        out = pd.DataFrame(
            {
                "index_code": "000300.SH",
                "index_name": "沪深300",
                "trade_date": f["_dt"].dt.date,
                "pe_ttm": pe_ttm.where(pe_ttm.notna(), pe_static),
                "pe_median": pe_med,
                "pe_static": pe_static,
            }
        ).dropna(subset=["pe_ttm", "pe_static"], how="all")
        if not out.empty:
            frames.append(out)

    if cyb_df is not None and not cyb_df.empty:
        f = cyb_df.copy()
        dcol = "日期" if "日期" in f.columns else f.columns[0]
        dt = pd.to_datetime(f[dcol], errors="coerce")
        f = f.assign(_dt=dt).dropna(subset=["_dt"]).drop_duplicates("_dt", keep="last").sort_values("_dt")
        pe_avg = pd.to_numeric(f.get("平均市盈率"), errors="coerce")
        out = pd.DataFrame(
            {
                "index_code": "399006.SZ",
                "index_name": "创业板",
                "trade_date": f["_dt"].dt.date,
                "pe_ttm": pe_avg,
                "pe_median": pe_avg,
                "pe_static": pe_avg,
            }
        ).dropna(subset=["pe_ttm"])
        if not out.empty:
            frames.append(out)

    if not frames:
        return pd.DataFrame()
    combined = pd.concat(frames, ignore_index=True)
    ev = pd.to_datetime(combined["trade_date"])
    return attach_meta(
        combined,
        event_time=ev,
        knowledge_time=ev + pd.Timedelta(hours=18),
        source="akshare:legulegu_pe",
        quality="ok",
        run_id=run_id,
    )


def normalize_index_daily(
    df: pd.DataFrame, ts_code: str, run_id: str
) -> pd.DataFrame:
    trade_date = pd.to_datetime(df["date"])
    out = pd.DataFrame(
        {
            "index_code": ts_code,
            "index_name": INDEX_SYMBOLS.get(ts_code, (None, ts_code))[1],
            "trade_date": trade_date.dt.date,
            "open": pd.to_numeric(df["open"], errors="coerce"),
            "high": pd.to_numeric(df["high"], errors="coerce"),
            "low": pd.to_numeric(df["low"], errors="coerce"),
            "close": pd.to_numeric(df["close"], errors="coerce"),
            "pre_close": None,
            "volume": pd.to_numeric(df.get("volume"), errors="coerce"),
            "amount": None,
        }
    )
    return attach_meta(
        out,
        event_time=trade_date,
        knowledge_time=trade_date + pd.Timedelta(hours=15),
        source="akshare:index_daily",
        quality="partial",
        run_id=run_id,
    )


def normalize_consensus(
    df: pd.DataFrame, ts_code: str, snapshot_date: date, run_id: str
) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    mean = pd.to_numeric(df["均值"], errors="coerce")
    low = pd.to_numeric(df["最小值"], errors="coerce")
    high = pd.to_numeric(df["最大值"], errors="coerce")
    out = pd.DataFrame(
        {
            "ts_code": ts_code,
            "snapshot_date": snapshot_date,
            "fiscal_year": df["年度"].astype(str).str.extract(r"(\d{4})")[0],
            "eps_mean": mean,
            "eps_min": low,
            "eps_max": high,
            "n_analysts": pd.to_numeric(df["预测机构数"], errors="coerce"),
            "dispersion": (high - low) / mean.abs().replace(0, pd.NA),
        }
    ).dropna(subset=["fiscal_year", "eps_mean"])
    if out.empty:
        return out
    out["fiscal_year"] = out["fiscal_year"].astype(int)
    return attach_meta(
        out,
        event_time=pd.Timestamp(snapshot_date),
        knowledge_time=pd.Timestamp(snapshot_date) + pd.Timedelta(hours=18),
        source="akshare:ths_forecast",
        quality="ok",
        run_id=run_id,
    )


NATIONAL_TEAM_ETF_GROUPS: dict[str, str] = {
    # HS300 Big-4
    "510300": "HS300", "510310": "HS300", "510330": "HS300", "159919": "HS300",
    # SSE50
    "510050": "SZ50", "510710": "SZ50",
    # CSI500
    "510500": "CSI500", "510510": "CSI500", "159922": "CSI500",
    # CSI1000 / 2000
    "512100": "CSI1000", "159845": "CSI1000", "560010": "CSI1000", "563300": "CSI1000",
    # CSI A500 major vehicles
    "512050": "A500", "159338": "A500", "560530": "A500", "159339": "A500",
    "512060": "A500", "159353": "A500", "563360": "A500", "159351": "A500",
    "512090": "A500", "159336": "A500",
    # ChiNext
    "159915": "ChiNext", "159949": "ChiNext", "159952": "ChiNext", "159977": "ChiNext",
    # STAR50 / STAR100
    "588000": "STAR", "588080": "STAR", "588050": "STAR", "588090": "STAR",
    "588800": "STAR", "588030": "STAR", "588120": "STAR",
    # Dividend defense anchors
    "510880": "DIVIDEND", "512890": "DIVIDEND",
}


def normalize_etf_share_daily(
    raw_shares: pd.DataFrame,
    prices: Optional[pd.DataFrame],
    run_id: str,
) -> pd.DataFrame:
    """Normalize SSE/SZSE daily ETF shares and compute split-neutralized net flow (CNY).

    Conservative PIT rule: knowledge_time = trade_date + 1 day 08:30 so
    exchange share disclosures never leak into same-day close decisions.
    """
    if raw_shares is None or raw_shares.empty:
        return pd.DataFrame()

    df = raw_shares.copy()
    df["code"] = df["code"].astype(str).str.extract(r"(\d{6})")[0]
    df["trade_date"] = pd.to_datetime(df["trade_date"], errors="coerce").dt.date
    df["shares"] = pd.to_numeric(df["shares"], errors="coerce")
    df = df.dropna(subset=["code", "trade_date", "shares"])
    if df.empty:
        return pd.DataFrame()

    df = (
        df.drop_duplicates(subset=["code", "trade_date"], keep="last")
        .sort_values(["code", "trade_date"])
        .reset_index(drop=True)
    )
    df["etf_group"] = df["code"].map(lambda c: NATIONAL_TEAM_ETF_GROUPS.get(c, "OTHER"))
    df["ts_code"] = df["code"].map(
        lambda c: f"{c}.SH" if c.startswith(("5", "6")) else f"{c}.SZ"
    )

    if prices is not None and not prices.empty:
        px = prices.copy()
        px["code"] = px["code"].astype(str).str.extract(r"(\d{6})")[0]
        px["trade_date"] = pd.to_datetime(px["trade_date"], errors="coerce").dt.date
        px["close"] = pd.to_numeric(px["close"], errors="coerce")
        px["volume"] = pd.to_numeric(px.get("volume"), errors="coerce")
        px = px.drop_duplicates(subset=["code", "trade_date"], keep="last")
        df = df.merge(px[["code", "trade_date", "close", "volume"]], on=["code", "trade_date"], how="left")
    else:
        df["close"] = float("nan")
        df["volume"] = float("nan")

    df = df.sort_values(["code", "trade_date"]).reset_index(drop=True)
    df["close"] = df.groupby("code")["close"].ffill().bfill()
    prev_shares = df.groupby("code")["shares"].shift(1)
    d_shares = df["shares"] - prev_shares
    pct_sh = d_shares / prev_shares.replace(0, float("nan"))

    # Neutralize T0 or T+1 ETF share splits / reverse-split consolidations
    prev_close = df.groupby("code")["close"].shift(1)
    next_close = df.groupby("code")["close"].shift(-1)
    sh_ratio = df["shares"] / prev_shares.replace(0, float("nan"))
    pr_t0 = df["close"] / prev_close.replace(0, float("nan"))
    pr_t1 = next_close / df["close"].replace(0, float("nan"))
    pr_2d = next_close / prev_close.replace(0, float("nan"))
    is_split = (pct_sh.abs() > 0.35) & (
        ((pr_t0 * sh_ratio - 1.0).abs() < 0.15)
        | ((pr_t1 * sh_ratio - 1.0).abs() < 0.15)
        | ((pr_2d * sh_ratio - 1.0).abs() < 0.15)
    )
    d_shares = d_shares.where(~is_split, 0.0).fillna(0.0)

    df["net_flow_cny"] = d_shares * df["close"]
    df["aum_cny"] = df["shares"] * df["close"]
    df["amount"] = df["volume"] * df["close"]

    out = df[
        [
            "ts_code",
            "name",
            "etf_group",
            "trade_date",
            "shares",
            "close",
            "volume",
            "amount",
            "net_flow_cny",
            "aum_cny",
        ]
    ].copy()
    dates = pd.to_datetime(out["trade_date"])
    return attach_meta(
        out,
        event_time=dates,
        knowledge_time=dates + pd.Timedelta(days=1, hours=8, minutes=30),
        source="akshare:exchange_etf_scale",
        quality="ok",
        run_id=run_id,
    )


class AKShareSource:
    name = "akshare"

    def fetch_sw_prices(self, codes: Optional[Iterable[str]] = None) -> pd.DataFrame:
        import akshare as ak

        selected = list(codes or SW_SECTOR_MAP)
        run_id = new_run_id("akshare-sw")
        frames = []
        for index, code in enumerate(selected, start=1):
            try:
                df = ak.index_hist_sw(symbol=code, period="day")
                if df is not None and not df.empty:
                    frames.append(normalize_sw_prices(df, code, run_id))
            except Exception as exc:  # noqa: BLE001
                print(f"  [akshare] sw {code} failed: {str(exc)[:100]}")
            if index % 5 == 0:
                print(f"  [akshare] sw {index}/{len(selected)}")
            time.sleep(0.1)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def fetch_sw_valuation(self, start: str, end: str) -> pd.DataFrame:
        import akshare as ak

        run_id = new_run_id("akshare-sw-val")
        df = ak.index_analysis_daily_sw(
            symbol="一级行业",
            start_date=_compact(start),
            end_date=_compact(end),
        )
        if df is None or df.empty:
            return pd.DataFrame()
        return normalize_sw_valuation(df, run_id)

    def fetch_financials(
        self,
        ts_codes: list[str],
        start_year: int = 2015,
    ) -> dict[str, pd.DataFrame]:
        import akshare as ak

        run_id = new_run_id("akshare-fin")
        statements = {
            "income_q": ("利润表", normalize_income),
            "balance_q": ("资产负债表", normalize_balance),
            "cashflow_q": ("现金流量表", normalize_cashflow),
        }
        frames: dict[str, list[pd.DataFrame]] = {key: [] for key in statements}
        for index, ts_code in enumerate(ts_codes, start=1):
            stock = _sina_code(ts_code)
            for table, (symbol, normalizer) in statements.items():
                try:
                    df = ak.stock_financial_report_sina(stock=stock, symbol=symbol)
                    if df is not None and not df.empty:
                        normalized = normalizer(df, ts_code, run_id)
                        normalized = normalized[
                            pd.to_datetime(normalized["report_period"]).dt.year
                            >= start_year
                        ]
                        if not normalized.empty:
                            frames[table].append(normalized)
                except Exception as exc:  # noqa: BLE001
                    if index <= 3:
                        print(
                            f"  [akshare] {symbol} {ts_code} failed: {str(exc)[:100]}"
                        )
                time.sleep(0.1)
            if index % 10 == 0:
                print(f"  [akshare] financials {index}/{len(ts_codes)}")

        result = {}
        for table, parts in frames.items():
            if parts:
                combined = pd.concat(parts, ignore_index=True)
                if table == "income_q":
                    combined = add_revenue_yoy(combined)
                result[table] = combined
            else:
                result[table] = pd.DataFrame()
        return result

    def fetch_adj_factor(
        self, ts_codes: list[str], start: str, end: str
    ) -> pd.DataFrame:
        import akshare as ak

        run_id = new_run_id("akshare-adj")
        frames = []
        for index, ts_code in enumerate(ts_codes, start=1):
            try:
                df = ak.stock_zh_a_daily(
                    symbol=_sina_code(ts_code),
                    start_date=_compact(start),
                    end_date=_compact(end),
                    adjust="hfq-factor",
                )
                if df is not None and not df.empty:
                    frames.append(normalize_adj_factor(df, ts_code, run_id))
            except Exception as exc:  # noqa: BLE001
                if index <= 3:
                    print(f"  [akshare] adj {ts_code} failed: {str(exc)[:100]}")
            if index % 20 == 0:
                print(f"  [akshare] adj {index}/{len(ts_codes)}")
            time.sleep(0.2)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def fetch_equity_valuation(self, ts_codes: list[str]) -> pd.DataFrame:
        import akshare as ak

        run_id = new_run_id("akshare-valuation")
        frames = []
        for index, ts_code in enumerate(ts_codes, start=1):
            symbol = ts_code.split(".")[0]
            pe = pb = mv = None
            try:
                pe = ak.stock_zh_valuation_baidu(
                    symbol=symbol, indicator="市盈率(TTM)", period="近五年"
                )
            except Exception:  # noqa: BLE001
                pass
            try:
                pb = ak.stock_zh_valuation_baidu(
                    symbol=symbol, indicator="市净率", period="近五年"
                )
            except Exception:  # noqa: BLE001
                pass
            try:
                mv = ak.stock_zh_valuation_baidu(
                    symbol=symbol, indicator="总市值", period="近五年"
                )
            except Exception:  # noqa: BLE001
                pass
            normalized = normalize_equity_valuation(pe, pb, mv, ts_code, run_id)
            if not normalized.empty:
                frames.append(normalized)
            if index % 10 == 0:
                print(f"  [akshare] valuation {index}/{len(ts_codes)}")
            time.sleep(0.3)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def fetch_dividends(self, ts_codes: list[str]) -> pd.DataFrame:
        import akshare as ak

        run_id = new_run_id("akshare-dividend")
        frames = []
        for index, ts_code in enumerate(ts_codes, start=1):
            try:
                df = ak.stock_dividend_cninfo(symbol=ts_code.split(".")[0])
                normalized = normalize_dividends(df, ts_code, run_id)
                if not normalized.empty:
                    frames.append(normalized)
            except Exception as exc:  # noqa: BLE001
                if index <= 3:
                    print(f"  [akshare] dividend {ts_code} failed: {str(exc)[:100]}")
            if index % 20 == 0:
                print(f"  [akshare] dividend {index}/{len(ts_codes)}")
            time.sleep(0.2)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def fetch_index_daily(
        self, index_codes: list[str], start: str, end: str
    ) -> pd.DataFrame:
        import akshare as ak

        run_id = new_run_id("akshare-index")
        frames = []
        for ts_code in index_codes:
            symbol = INDEX_SYMBOLS.get(ts_code, (None, None))[0]
            if not symbol:
                continue
            try:
                df = ak.stock_zh_index_daily(symbol=symbol)
                if df is not None and not df.empty:
                    normalized = normalize_index_daily(df, ts_code, run_id)
                    normalized = normalized[
                        (normalized["trade_date"] >= pd.Timestamp(start).date())
                        & (normalized["trade_date"] <= pd.Timestamp(end).date())
                    ]
                    if not normalized.empty:
                        frames.append(normalized)
            except Exception as exc:  # noqa: BLE001
                print(f"  [akshare] index {ts_code} failed: {str(exc)[:100]}")
            time.sleep(0.2)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def fetch_etf_bars(
        self,
        ts_codes: list[str],
        names: Optional[dict[str, str]] = None,
        start: str = "2015-01-01",
        end: Optional[str] = None,
    ) -> pd.DataFrame:
        import akshare as ak

        run_id = new_run_id("akshare-etf")
        names = names or {}
        start_d = pd.Timestamp(start).date()
        end_d = pd.Timestamp(end).date() if end else date.today()
        frames = []
        for index, ts_code in enumerate(ts_codes, start=1):
            sina_sym = _sina_code(ts_code)
            bare = ts_code.split(".")[0]
            label = names.get(ts_code, ts_code)
            try:
                raw = ak.fund_etf_hist_sina(symbol=sina_sym)
                if raw is None or raw.empty:
                    continue
                nav = None
                try:
                    nav = ak.fund_open_fund_info_em(
                        symbol=bare, indicator="单位净值走势"
                    )
                except Exception as exc:  # noqa: BLE001
                    print(f"  [akshare] etf nav {ts_code} fallback unadj: {str(exc)[:80]}")
                norm = normalize_etf_bars(raw, nav, ts_code, label, run_id)
                norm = norm[
                    (norm["trade_date"] >= start_d) & (norm["trade_date"] <= end_d)
                ]
                if not norm.empty:
                    frames.append(norm)
            except Exception as exc:  # noqa: BLE001
                print(f"  [akshare] etf {ts_code} failed: {str(exc)[:100]}")
            if index % 5 == 0:
                print(f"  [akshare] etf {index}/{len(ts_codes)}")
            time.sleep(0.25)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def fetch_equity_bars(
        self, ts_codes: list[str], start: str, end: str
    ) -> pd.DataFrame:
        import akshare as ak

        run_id = new_run_id("akshare-equity")
        frames = []
        for index, ts_code in enumerate(ts_codes, start=1):
            try:
                df = ak.stock_zh_a_daily(
                    symbol=_sina_code(ts_code),
                    start_date=_compact(start),
                    end_date=_compact(end),
                    adjust="",
                )
                if df is not None and not df.empty:
                    norm = normalize_sina_equity_bars(df, ts_code, run_id)
                    if not norm.empty:
                        frames.append(norm)
            except Exception as exc:  # noqa: BLE001
                print(f"  [akshare] equity {ts_code} failed: {str(exc)[:100]}")
            if index % 10 == 0:
                print(f"  [akshare] equity {index}/{len(ts_codes)}")
            time.sleep(0.2)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def fetch_margin_daily(self, start: str, end: str) -> pd.DataFrame:
        import akshare as ak

        run_id = new_run_id("akshare-margin")
        df = ak.stock_margin_sse(
            start_date=_compact(start), end_date=_compact(end)
        )
        return normalize_margin_sse(df, run_id)

    def fetch_macro_rates(self, start: str = "2015-01-01") -> pd.DataFrame:
        import akshare as ak

        run_id = new_run_id("akshare-rates")
        df = ak.bond_zh_us_rate(start_date=_compact(start))
        return normalize_macro_rates(df, run_id)

    def fetch_market_valuation(self) -> pd.DataFrame:
        import akshare as ak

        run_id = new_run_id("akshare-mkt-val")
        alla_df = hs300_df = cyb_df = None
        try:
            alla_df = ak.stock_a_ttm_lyr()
        except Exception as exc:  # noqa: BLE001
            print(f"  [akshare] stock_a_ttm_lyr failed: {str(exc)[:100]}")
        try:
            hs300_df = ak.stock_index_pe_lg(symbol="沪深300")
        except Exception as exc:  # noqa: BLE001
            print(f"  [akshare] stock_index_pe_lg(沪深300) failed: {str(exc)[:100]}")
        try:
            cyb_df = ak.stock_market_pe_lg(symbol="创业板")
        except Exception as exc:  # noqa: BLE001
            print(f"  [akshare] stock_market_pe_lg(创业板) failed: {str(exc)[:100]}")
        return normalize_market_valuation(alla_df, hs300_df, cyb_df, run_id)

    def fetch_etf_share_daily(
        self,
        start: str,
        end: str,
        trade_dates: Optional[list[date]] = None,
    ) -> pd.DataFrame:
        """Fetch official SSE & SZSE daily ETF shares for the National Team flagship basket."""
        import concurrent.futures as cf
        from datetime import timedelta
        import akshare as ak

        run_id = new_run_id("akshare-etf-share")
        start_d = date.fromisoformat(start)
        end_d = date.fromisoformat(end)
        # Include 5 calendar days before start so diff() computes accurate net_flow on start_d
        fetch_start_d = start_d - timedelta(days=7)
        target_codes = set(NATIONAL_TEAM_ETF_GROUPS.keys())

        # 1. SZSE range fetch (chunked by calendar month)
        sz_chunks = []
        cur = fetch_start_d
        while cur <= end_d:
            nxt_month = (
                date(cur.year + 1, 1, 1)
                if cur.month == 12
                else date(cur.year, cur.month + 1, 1)
            )
            nxt = min(nxt_month - timedelta(days=1), end_d)
            for attempt in range(3):
                try:
                    df = ak.fund_scale_daily_szse(
                        start_date=cur.strftime("%Y%m%d"),
                        end_date=nxt.strftime("%Y%m%d"),
                        symbol="ETF",
                    )
                    if df is not None and not df.empty:
                        sub = df.rename(
                            columns={
                                "日期": "trade_date",
                                "基金代码": "code",
                                "基金简称": "name",
                                "基金份额": "shares",
                            }
                        )
                        sub["code"] = sub["code"].astype(str).str.zfill(6)
                        sub = sub[sub["code"].isin(target_codes)]
                        if not sub.empty:
                            sz_chunks.append(sub[["trade_date", "code", "name", "shares"]])
                    break
                except Exception:  # noqa: BLE001
                    time.sleep(0.5 * (attempt + 1))
            cur = nxt + timedelta(days=1)

        # 2. SSE per-day fetch (parallel 6 workers)
        if trade_dates is None:
            sse_dates = [
                fetch_start_d + timedelta(days=i)
                for i in range((end_d - fetch_start_d).days + 1)
                if (fetch_start_d + timedelta(days=i)).weekday() < 5
            ]
        else:
            sse_dates = [d for d in trade_dates if fetch_start_d <= d <= end_d]

        def _one_sse(d: date) -> Optional[pd.DataFrame]:
            ds = d.strftime("%Y%m%d")
            for attempt in range(3):
                try:
                    df = ak.fund_etf_scale_sse(date=ds)
                    if df is not None and not df.empty:
                        sub = df[["基金代码", "基金简称", "基金份额"]].copy()
                        sub.columns = ["code", "name", "shares"]
                        sub["code"] = sub["code"].astype(str).str.zfill(6)
                        sub = sub[sub["code"].isin(target_codes)]
                        if not sub.empty:
                            sub["trade_date"] = d
                            return sub[["trade_date", "code", "name", "shares"]]
                    return None
                except Exception:  # noqa: BLE001
                    time.sleep(0.4 * (attempt + 1))
            return None

        sh_chunks = []
        with cf.ThreadPoolExecutor(max_workers=6) as ex:
            for res in ex.map(_one_sse, sse_dates):
                if res is not None:
                    sh_chunks.append(res)

        all_shares = [c for c in (*sh_chunks, *sz_chunks) if not c.empty]
        if not all_shares:
            return pd.DataFrame()
        raw_shares = pd.concat(all_shares, ignore_index=True)

        # 3. Fetch daily close & volume for flagship ETFs (Sina)
        px_chunks = []
        for code in sorted(target_codes):
            prefix = "sh" if code.startswith(("5", "6")) else "sz"
            try:
                pdf = ak.fund_etf_hist_sina(symbol=f"{prefix}{code}")
                if pdf is not None and not pdf.empty:
                    pdf = pdf[["date", "close", "volume"]].copy()
                    pdf["trade_date"] = pd.to_datetime(pdf["date"]).dt.date
                    pdf = pdf[
                        (pdf["trade_date"] >= fetch_start_d)
                        & (pdf["trade_date"] <= end_d)
                    ]
                    if not pdf.empty:
                        pdf["code"] = code
                        px_chunks.append(pdf[["trade_date", "code", "close", "volume"]])
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.1)

        prices = pd.concat(px_chunks, ignore_index=True) if px_chunks else pd.DataFrame()
        norm = normalize_etf_share_daily(raw_shares, prices, run_id)
        if norm.empty:
            return norm
        return norm[norm["trade_date"] >= start_d].reset_index(drop=True)

    def fetch_consensus(
        self, ts_codes: list[str], snapshot_date: Optional[date] = None
    ) -> pd.DataFrame:
        import akshare as ak

        snapshot = snapshot_date or date.today()
        run_id = new_run_id("akshare-consensus")
        frames = []
        for index, ts_code in enumerate(ts_codes, start=1):
            symbol = ts_code.split(".")[0]
            try:
                df = ak.stock_profit_forecast_ths(symbol=symbol)
                normalized = normalize_consensus(df, ts_code, snapshot, run_id)
                if not normalized.empty:
                    frames.append(normalized)
            except Exception as exc:  # noqa: BLE001
                if index <= 3:
                    print(
                        f"  [akshare] consensus {ts_code} failed: {str(exc)[:100]}"
                    )
            if index % 20 == 0:
                print(f"  [akshare] consensus {index}/{len(ts_codes)}")
            time.sleep(0.15)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
