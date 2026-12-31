"""Zero-hindsight IPO-chronological A-share control pool builder.

Why IPO-chronological code-modulo sampling?
  1. `config/universe.yaml` (41 stocks) was hand-picked in Dec 2026 AFTER observing
     2016-2026 winners (severe hindsight & survivorship bias).
  2. Sampling current (2026) CSI300/CSI500 constituents ALSO suffers from index-inclusion
     hindsight bias (winners entered the index, losers were expelled).
  3. A-share numeric stock codes within each board are assigned chronologically at IPO.
     Deterministic equal-stride sampling over early IPO code ranges (listed by ~2020,
     excluding all 41 `universe.yaml` stocks, with ZERO filter on 2026 market cap,
     profitability, ST status, or price return) produces an objective base-rate control
     cohort covering SH Main, SZ Main/SME, ChiNext, and STAR boards.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import time
from pathlib import Path
from typing import Optional

import duckdb
import numpy as np
import pandas as pd

from tg.kernel.universe import load_universe
from tools.stock_health_board import _fetch_one_fin_v3

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONTROL_DB = PROJECT_ROOT / "data" / "prosecutor_control.duckdb"

DEFAULT_BOARD_TARGETS: dict[str, int] = {
    "SH_MAIN": 45,
    "SZ_MAIN": 45,
    "CHINEXT": 30,
    "STAR": 20,
}


def _classify_early_cohort_board(code6: str) -> Optional[tuple[str, str]]:
    """Map bare 6-digit code in pre-2021 IPO range to (ts_code, board) or None."""
    if not (isinstance(code6, str) and len(code6) == 6 and code6.isdigit()):
        return None
    n = int(code6)
    if (600000 <= n <= 601999) or (603000 <= n <= 603899):
        return f"{code6}.SH", "SH_MAIN"
    if (1 <= n <= 999) or (2001 <= n <= 2970):
        return f"{code6}.SZ", "SZ_MAIN"
    if 300001 <= n <= 300820:
        return f"{code6}.SZ", "CHINEXT"
    if 688001 <= n <= 688399:
        return f"{code6}.SH", "STAR"
    return None


def select_unbiased_control_codes(
    all_codes_df: pd.DataFrame,
    exclude_ts_codes: set[str],
    board_targets: Optional[dict[str, int]] = None,
) -> pd.DataFrame:
    """Deterministically sample evenly spaced codes by IPO code order per board."""
    targets = board_targets or DEFAULT_BOARD_TARGETS
    rows: list[dict[str, str]] = []
    for _, r in all_codes_df.iterrows():
        c6 = str(r["code"]).strip().zfill(6)
        nm = str(r["name"]).strip()
        classified = _classify_early_cohort_board(c6)
        if classified is None:
            continue
        ts_code, board = classified
        if ts_code in exclude_ts_codes:
            continue
        rows.append({"ts_code": ts_code, "code": c6, "name": nm, "board": board})

    cand = pd.DataFrame(rows)
    if cand.empty:
        return cand

    picked_parts: list[pd.DataFrame] = []
    for board, k in targets.items():
        sub = cand[cand["board"] == board].sort_values("code").reset_index(drop=True)
        if sub.empty or k <= 0:
            continue
        if len(sub) <= k:
            picked_parts.append(sub)
        else:
            idx = np.linspace(0, len(sub) - 1, k, dtype=int)
            idx = np.unique(idx)
            picked_parts.append(sub.iloc[idx])

    return pd.concat(picked_parts, ignore_index=True) if picked_parts else pd.DataFrame()


def _sina_symbol(ts_code: str) -> str:
    code, exch = ts_code.split(".")
    return ("sh" if exch == "SH" else "sz") + code


def _fetch_one_control_bars(
    ts_code: str,
    start_compact: str = "20160101",
    end_compact: str = "20261231",
) -> Optional[pd.DataFrame]:
    """Fetch raw daily bars + hfq-factor sequentially (Sina uses py_mini_racer V8, not thread-safe)."""
    import akshare as ak

    sym = _sina_symbol(ts_code)
    raw_df = fac_df = None
    for attempt in range(3):
        try:
            raw_df = ak.stock_zh_a_daily(
                symbol=sym, start_date=start_compact, end_date=end_compact, adjust=""
            )
            fac_df = ak.stock_zh_a_daily(
                symbol=sym, start_date="19900101", end_date=end_compact, adjust="hfq-factor"
            )
            break
        except Exception:
            time.sleep(0.35 * (attempt + 1))

    if raw_df is None or raw_df.empty:
        return None

    r = raw_df.copy()
    r["dt_ns"] = pd.to_datetime(r["date"]).dt.normalize().astype("datetime64[ns]")
    r = r.sort_values("dt_ns").reset_index(drop=True)

    if fac_df is not None and not fac_df.empty and "hfq_factor" in fac_df.columns:
        f = fac_df.copy()
        f["dt_ns"] = pd.to_datetime(f["date"]).dt.normalize().astype("datetime64[ns]")
        f["hfq_factor"] = pd.to_numeric(f["hfq_factor"], errors="coerce")
        f = f.dropna(subset=["dt_ns", "hfq_factor"]).sort_values("dt_ns")
        if not f.empty:
            m = pd.merge_asof(
                r, f[["dt_ns", "hfq_factor"]], on="dt_ns", direction="backward"
            )
            m["hfq_factor"] = m["hfq_factor"].bfill().fillna(1.0)
        else:
            m = r.assign(hfq_factor=1.0)
    else:
        m = r.assign(hfq_factor=1.0)

    af = pd.to_numeric(m["hfq_factor"], errors="coerce").fillna(1.0)
    op = pd.to_numeric(m["open"], errors="coerce")
    hi = pd.to_numeric(m["high"], errors="coerce")
    lo = pd.to_numeric(m["low"], errors="coerce")
    cl = pd.to_numeric(m["close"], errors="coerce")

    out = pd.DataFrame(
        {
            "ts_code": ts_code,
            "trade_date": m["dt_ns"].dt.date,
            "open": op,
            "high": hi,
            "low": lo,
            "close": cl,
            "adj_open": op * af,
            "adj_high": hi * af,
            "adj_low": lo * af,
            "adj_close": cl * af,
            "volume": pd.to_numeric(m["volume"], errors="coerce"),
            "amount": pd.to_numeric(m["amount"], errors="coerce"),
            "outstanding_share": pd.to_numeric(m.get("outstanding_share"), errors="coerce"),
            "turnover": pd.to_numeric(m.get("turnover"), errors="coerce"),
        }
    )
    return out.dropna(subset=["trade_date", "close", "adj_close"]).drop_duplicates(
        ["ts_code", "trade_date"], keep="last"
    )


def build_control_pool(
    db_path: Path = DEFAULT_CONTROL_DB,
    *,
    start: str = "2016-01-01",
    end: str = "2026-12-31",
    max_workers: int = 6,
    with_financials: bool = True,
) -> dict[str, int]:
    """Build or refresh the unbiased A-share control pool in `data/prosecutor_control.duckdb`."""
    import akshare as ak

    t0 = time.time()
    universe = load_universe()
    exclude = set(universe.stock_codes(tradable_only=False))

    print("[CONTROL] Fetching full A-share code directory...", flush=True)
    all_codes = ak.stock_info_a_code_name()
    selected = select_unbiased_control_codes(all_codes, exclude)
    codes = selected["ts_code"].tolist()
    print(
        f"[CONTROL] Selected {len(codes)} unbiased IPO-stratified control stocks: "
        f"{selected['board'].value_counts().to_dict()}",
        flush=True,
    )

    start_c = start.replace("-", "")
    end_c = end.replace("-", "")
    # Fetch Sina daily bars sequentially (py_mini_racer V8 crashes under multi-threaded init on Windows)
    bar_frames: list[pd.DataFrame] = []
    for idx, c in enumerate(codes, 1):
        res = _fetch_one_control_bars(c, start_c, end_c)
        if res is not None and not res.empty:
            bar_frames.append(res)
        if idx % 20 == 0 or idx == len(codes):
            print(
                f"[CONTROL] Bars fetched {idx}/{len(codes)} (ok={len(bar_frames)}, {time.time()-t0:.1f}s)...",
                flush=True,
            )
        time.sleep(0.05)

    bars_all = pd.concat(bar_frames, ignore_index=True) if bar_frames else pd.DataFrame()
    valid_codes = set(bars_all["ts_code"].unique()) if not bars_all.empty else set()
    selected_valid = selected[selected["ts_code"].isin(valid_codes)].reset_index(drop=True)

    fin_all = pd.DataFrame()
    if with_financials and valid_codes:
        print(
            f"[CONTROL] Fetching Eastmoney PIT quarterly financials for {len(valid_codes)} stocks...",
            flush=True,
        )
        fin_parts: list[pd.DataFrame] = []
        with cf.ThreadPoolExecutor(max_workers=max_workers) as ex:
            for idx, res in enumerate(ex.map(_fetch_one_fin_v3, sorted(valid_codes)), 1):
                if res is not None and not res.empty:
                    fin_parts.append(res)
                if idx % 35 == 0 or idx == len(valid_codes):
                    print(
                        f"[CONTROL] Financials fetched {idx}/{len(valid_codes)} (ok={len(fin_parts)})...",
                        flush=True,
                    )
        if fin_parts:
            fin_all = pd.concat(fin_parts, ignore_index=True)
            fin_all["report_dt"] = pd.to_datetime(fin_all["report_dt"], errors="coerce").dt.date
            fin_all["notice_dt"] = pd.to_datetime(fin_all["notice_dt"], errors="coerce").dt.date
            num_cols = [
                "TOTAL_OPERATE_INCOME",
                "YSTZ",
                "YSHZ",
                "PARENT_NETPROFIT",
                "SJLTZ",
                "SJLHZ",
                "XSMLL",
                "WEIGHTAVG_ROE",
                "TOTALOPERATEREVE",
                "MAIN_NP",
                "KCFJCXSYJLR",
                "KCFJCXSYJLRTZ",
                "CHZZTS",
                "YSZKZZTS",
                "INVENTORY",
                "ACCOUNTS_RECE",
                "MONETARYFUNDS",
                "NETCASH_OPERATE",
            ]
            for col in num_cols:
                if col in fin_all.columns:
                    fin_all[col] = pd.to_numeric(fin_all[col], errors="coerce")
            fin_all = (
                fin_all.dropna(subset=["ts_code", "report_dt", "notice_dt"])
                .drop_duplicates(["ts_code", "report_dt"], keep="last")
                .sort_values(["ts_code", "report_dt"])
                .reset_index(drop=True)
            )

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute("DROP TABLE IF EXISTS control_universe")
        conn.register("_cu", selected_valid)
        conn.execute("CREATE TABLE control_universe AS SELECT * FROM _cu")
        conn.unregister("_cu")

        if not bars_all.empty:
            conn.execute("DROP TABLE IF EXISTS control_bars")
            conn.register("_cb", bars_all)
            conn.execute("CREATE TABLE control_bars AS SELECT * FROM _cb")
            conn.unregister("_cb")

        if not fin_all.empty:
            conn.execute("DROP TABLE IF EXISTS control_financials_pit")
            conn.register("_cf", fin_all)
            conn.execute("CREATE TABLE control_financials_pit AS SELECT * FROM _cf")
            conn.unregister("_cf")
    finally:
        conn.close()

    summary = {
        "stocks": int(len(selected_valid)),
        "bar_rows": int(len(bars_all)),
        "fin_rows": int(len(fin_all)),
        "elapsed_sec": round(time.time() - t0, 1),
    }
    print(f"[CONTROL] Done -> {summary}", flush=True)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build unbiased A-share control pool")
    parser.add_argument("--db", default=str(DEFAULT_CONTROL_DB))
    parser.add_argument("--start", default="2016-01-01")
    parser.add_argument("--end", default="2026-12-31")
    parser.add_argument("--no-fin", action="store_true")
    args = parser.parse_args()
    build_control_pool(
        Path(args.db),
        start=args.start,
        end=args.end,
        with_financials=not args.no_fin,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
