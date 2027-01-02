"""Isolated cache for retrospective research. Nothing writes to TradingGod's trading database."""
from __future__ import annotations

import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "cache" / "market_research"
REPLAYS = ROOT / "local_research" / "replays"
CN = timezone(timedelta(hours=8))
FIELDS = ["ts_code", "trade_date", "pct_chg", "amount", "vol"]
HISTORY = 65


def _validate(frame: pd.DataFrame, day: str) -> pd.DataFrame:
    if (set(FIELDS) - set(frame) or len(frame) < 1000 or len(frame) >= 6000
            or not frame.trade_date.astype(str).eq(day).all()
            or frame.ts_code.duplicated().any() or frame.ts_code.isna().any()):
        raise ValueError(f"{day} 缺少完整截面、出现重复、错日或触及接口上限")
    result = frame[FIELDS].copy()
    result["trade_date"] = result["trade_date"].astype(str)
    return result


def _write(frame, path):
    if not path.exists():
        temp = path.with_suffix(f".{os.getpid()}.tmp")
        frame.to_csv(temp, index=False, encoding="utf-8")
        temp.replace(path)


def _client():
    import tushare as ts

    # Support the project's local token or the user's existing Tushare SDK login.
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if not token and (ROOT / ".env").is_file():
        for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
            if line.strip().startswith("TUSHARE_TOKEN="):
                token = line.partition("=")[2].strip().strip("\"'")
                break
    return ts.pro_api(token, timeout=12) if token else ts.pro_api(timeout=12)


def load_history(as_of: date, *, sync=False, folder=CACHE, count=HISTORY, client=None,
                 max_downloads=None):
    """Require the actual last exchange session, never fill a missing day with a prior close."""
    end = as_of.strftime("%Y%m%d")
    now = datetime.now(CN)
    if as_of > now.date() or (as_of == now.date() and now.hour < 18):
        raise ValueError("只在北京时间当日 18 时以后读取完整日线")
    if sync:
        folder.mkdir(parents=True, exist_ok=True)

    first = time.monotonic()
    calls = 0

    def query(api, **params):
        nonlocal client, calls, first
        if not sync:
            raise FileNotFoundError(f"{end} 未缓存完整行情，请用 --sync 单独准备")
        try:
            if calls == 45:
                time.sleep(max(0.0, 61 - (time.monotonic() - first)))
                first, calls = time.monotonic(), 0
            calls += 1
            if client is None:
                client = _client()
            return getattr(client, api)(**params)
        except Exception as exc:
            if "频率" in str(exc):
                limit = re.search(r"(\d+)次/(分钟|小时|天)", str(exc))
                raise RuntimeError("行情源频率上限 " + (limit[0] if limit else "请稍后续传")) from None
            raise RuntimeError(f"{api} 未返回所需截面，请检查行情权限、频率或网络") from None

    path = folder / f"calendar_{end}.csv"
    local = ROOT / "data" / "cache" / "cn_trade_dates.csv"
    if path.is_file():
        cal = pd.read_csv(path, dtype=str)
    elif local.is_file() and client is None:
        dates = pd.read_csv(local, dtype=str).trade_date.str.replace("-", "", regex=False)
        cal = pd.DataFrame({"cal_date": dates[dates <= end].tail(120)})
    else:
        start = (as_of - timedelta(days=160)).strftime("%Y%m%d")
        cal = query("trade_cal", exchange="SSE", start_date=start, end_date=end, is_open="1")
    days = sorted(cal.cal_date.astype(str).unique())[-count:]
    if len(days) != count or days[-1] != end or any(len(d) != 8 or not d.isdigit() for d in days):
        raise ValueError("需要指定实际交易日且保证日历完整")
    if max_downloads is not None:
        missing = sum(not (folder / f"daily_{d}.csv").is_file() for d in days)
        if missing > max_downloads:
            raise FileNotFoundError("须先单独补齐日线，晨报只增量取数")
    if sync:
        _write(cal, path)
    daily = []
    for day in reversed(days):
        path = folder / f"daily_{day}.csv"
        if path.is_file():
            df = pd.read_csv(path, dtype={"trade_date": str})
        else:
            df = query("daily", trade_date=day, fields=",".join(FIELDS))
        df = _validate(df, day)
        if sync:
            _write(df, path)
        daily.append(df)
    sizes = pd.Series([len(df) for df in daily])
    if sizes.min() < 0.9 * sizes.median() or sizes.median() < 1000:
        raise ValueError("单日行情覆盖骤降，需查明截面是否截断")
    return pd.concat(daily[::-1], ignore_index=True)
