"""核心个股池离线体检看板工具 v3.0（黑暗森林全维雷达）：
《PCA同源β集群 + Mauboussin价格反推 + 三大物理排雷 + 20D独立脱钩声呐 + 去极值筹码出清》.

定位：纯只读离线洞察工具（不改动策略/仓位代码、不触发下单、严格遵守 PIT as_of）。
用法：
    uv run python tools/stock_health_board.py --as-of 2026-12-29
    uv run python tools/stock_health_board.py --as-of 2026-12-29 --out report.md
    uv run python tools/stock_health_board.py --as-of 2026-12-29 --refresh-fin
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import time
from datetime import timedelta
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
import requests

from tg.api.industry import get_industry_prices
from tg.api.market import get_equity_bars_adjusted, get_index_bars
from tg.ingest.sources.akshare_source import SW_L1_SECTOR_CODES
from tg.kernel.asof import AsOf
from tg.kernel.regime import latest_four_factor_dashboard
from tg.kernel.store import DuckDBStore
from tg.kernel.universe import load_universe

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIN_CACHE_PATH = PROJECT_ROOT / "data" / "cache" / "core41_financials_v3_pit.csv"
SHARES_CACHE_PATH = PROJECT_ROOT / "data" / "cache" / "core41_shares.csv"
EM_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"

# 31 canonical SW L1 sectors mapping from Eastmoney PUBLISHNAME
EM_TO_SW_L1: dict[str, str] = {
    "半导体": "电子", "电子元件": "电子", "元件": "电子", "消费电子": "电子", "光学光电子": "电子", "电子化学品": "电子",
    "通信设备": "通信", "通信服务": "通信",
    "软件开发": "计算机", "计算机设备": "计算机", "IT服务": "计算机", "互联网服务": "计算机",
    "游戏": "传媒", "文化传媒": "传媒", "广告营销": "传媒",
    "电池": "电力设备", "光伏设备": "电力设备", "电网设备": "电力设备", "风电设备": "电力设备", "电源设备": "电力设备", "电机": "电力设备",
    "汽车整车": "汽车", "汽车零部件": "汽车", "汽车服务": "汽车",
    "医疗服务": "医药生物", "化学制药": "医药生物", "生物制品": "医药生物", "医疗器械": "医药生物", "中药": "医药生物", "医药商业": "医药生物",
    "通用设备": "机械设备", "专用设备": "机械设备", "自动化设备": "机械设备", "工程机械": "机械设备", "轨交设备": "机械设备", "仪器仪表": "机械设备",
    "航天航空": "国防军工", "航天装备": "国防军工", "船舶制造": "国防军工", "军工电子": "国防军工", "航海装备": "国防军工", "航空装备": "国防军工",
    "小家电": "家用电器", "白色家电": "家用电器", "黑色家电": "家用电器", "厨卫电器": "家用电器", "家电零部件": "家用电器",
    "航运港口": "交通运输", "航空机场": "交通运输", "物流行业": "交通运输", "铁路公路": "交通运输",
    "贵金属": "有色金属", "小金属": "有色金属", "工业金属": "有色金属", "能源金属": "有色金属", "有色金属": "有色金属",
    "化学制品": "基础化工", "化学原料": "基础化工", "塑料制品": "基础化工", "橡胶制品": "基础化工", "化纤行业": "基础化工", "农化制品": "基础化工", "非金属材料": "基础化工",
    "银行": "银行", "证券": "非银金融", "保险": "非银金融", "多元金融": "非银金融",
    "电力行业": "公用事业", "石油行业": "石油石化", "煤炭行业": "煤炭", "钢铁行业": "钢铁",
    "食品饮料": "食品饮料", "酿酒行业": "食品饮料",
}

BUCKET_CN: dict[str, str] = {
    "tech_offense": "大科技进攻",
    "defensive_dividend": "避险红利资源",
    "energy_export": "能源电力出海",
    "commercial_space": "商业航天",
    "innovative_pharma": "创新药与AI医药",
    "consumer_growth": "国内消费成长",
    "consumer_elec_export": "消费电子出海",
}


def _fetch_em_table(
    filter_expr: str,
    report_name: str,
    columns: str,
    sort_col: str = "REPORT_DATE",
    page_size: int = 24,
) -> pd.DataFrame:
    params = {
        "reportName": report_name,
        "columns": columns,
        "filter": filter_expr,
        "pageNumber": 1,
        "pageSize": page_size,
        "sortColumns": sort_col,
        "sortTypes": -1,
        "source": "WEB",
        "client": "WEB",
    }
    for attempt in range(3):
        try:
            r = requests.get(EM_URL, params=params, timeout=15).json()
            res = r.get("result")
            if res and res.get("data"):
                return pd.DataFrame(res["data"])
            return pd.DataFrame()
        except Exception:
            time.sleep(0.35 * (attempt + 1))
    return pd.DataFrame()


def _fetch_one_fin_v3(ts_code: str) -> Optional[pd.DataFrame]:
    """Fetch complete PIT quarterly bundle (CPD + Main + Balance + Cashflow) for one ticker."""
    sym = ts_code.split(".")[0]
    cpd = _fetch_em_table(
        f'(SECURITY_CODE="{sym}")',
        "RPT_LICO_FN_CPD",
        "SECURITY_CODE,SECURITY_NAME_ABBR,REPORTDATE,NOTICE_DATE,TOTAL_OPERATE_INCOME,YSTZ,YSHZ,PARENT_NETPROFIT,SJLTZ,SJLHZ,XSMLL,WEIGHTAVG_ROE,PUBLISHNAME",
        sort_col="REPORTDATE",
        page_size=28,
    )
    if cpd.empty:
        return None
    cpd["report_dt"] = pd.to_datetime(cpd["REPORTDATE"], errors="coerce").dt.normalize()
    cpd["notice_dt"] = pd.to_datetime(cpd["NOTICE_DATE"], errors="coerce").dt.normalize()
    cpd = cpd.dropna(subset=["report_dt", "notice_dt"]).drop_duplicates("report_dt", keep="first")

    main = _fetch_em_table(
        f'(SECUCODE="{ts_code}")',
        "RPT_F10_FINANCE_MAINFINADATA",
        "SECUCODE,REPORT_DATE,TOTALOPERATEREVE,PARENTNETPROFIT,KCFJCXSYJLR,KCFJCXSYJLRTZ,XSMLL,CHZZTS,YSZKZZTS",
        sort_col="REPORT_DATE",
        page_size=28,
    )
    bal = _fetch_em_table(
        f'(SECURITY_CODE="{sym}")',
        "RPT_DMSK_FN_BALANCE",
        "ALL",
        sort_col="REPORT_DATE",
        page_size=24,
    )
    cf = _fetch_em_table(
        f'(SECURITY_CODE="{sym}")',
        "RPT_DMSK_FN_CASHFLOW",
        "SECURITY_CODE,REPORT_DATE,NETCASH_OPERATE",
        sort_col="REPORT_DATE",
        page_size=24,
    )

    out = cpd[
        [c for c in ["report_dt", "notice_dt", "PUBLISHNAME", "TOTAL_OPERATE_INCOME", "YSTZ", "YSHZ",
                     "PARENT_NETPROFIT", "SJLTZ", "SJLHZ", "XSMLL", "WEIGHTAVG_ROE"] if c in cpd.columns]
    ].copy()

    if not main.empty and "REPORT_DATE" in main.columns:
        main["report_dt"] = pd.to_datetime(main["REPORT_DATE"], errors="coerce").dt.normalize()
        main = main.drop_duplicates("report_dt", keep="first")
        mcols = [c for c in ["report_dt", "TOTALOPERATEREVE", "PARENTNETPROFIT", "KCFJCXSYJLR",
                             "KCFJCXSYJLRTZ", "CHZZTS", "YSZKZZTS"] if c in main.columns]
        m_ren = main[mcols].rename(columns={"PARENTNETPROFIT": "MAIN_NP"})
        out = out.merge(m_ren, on="report_dt", how="left")

    if not bal.empty and "REPORT_DATE" in bal.columns:
        bal["report_dt"] = pd.to_datetime(bal["REPORT_DATE"], errors="coerce").dt.normalize()
        bal = bal.drop_duplicates("report_dt", keep="first")
        bcols = [c for c in ["report_dt", "INVENTORY", "ACCOUNTS_RECE", "MONETARYFUNDS"] if c in bal.columns]
        out = out.merge(bal[bcols], on="report_dt", how="left")

    if not cf.empty and "REPORT_DATE" in cf.columns:
        cf["report_dt"] = pd.to_datetime(cf["REPORT_DATE"], errors="coerce").dt.normalize()
        cf = cf.drop_duplicates("report_dt", keep="first")
        ccols = [c for c in ["report_dt", "NETCASH_OPERATE"] if c in cf.columns]
        out = out.merge(cf[ccols], on="report_dt", how="left")

    out["ts_code"] = ts_code
    return out


def load_core_financials(ts_codes: list[str], refresh: bool = False) -> pd.DataFrame:
    """Load or fetch v3 PIT quarterly financials (with exact NOTICE_DATE, deduct NP, AR, inventory, OCF)."""
    if FIN_CACHE_PATH.exists() and not refresh:
        df = pd.read_csv(FIN_CACHE_PATH)
        have = set(df["ts_code"].unique())
        missing = [c for c in ts_codes if c not in have]
        if not missing:
            df["report_dt"] = pd.to_datetime(df["report_dt"])
            df["notice_dt"] = pd.to_datetime(df["notice_dt"])
            return df
    else:
        df = pd.DataFrame()
        missing = list(ts_codes)

    frames = [df] if not df.empty else []
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        for res in ex.map(_fetch_one_fin_v3, missing):
            if res is not None:
                frames.append(res)
    if not frames:
        return pd.DataFrame()

    out = pd.concat(frames, ignore_index=True)
    out["report_dt"] = pd.to_datetime(out["report_dt"], errors="coerce").dt.normalize()
    out["notice_dt"] = pd.to_datetime(out["notice_dt"], errors="coerce").dt.normalize()

    num_cols = [
        "TOTAL_OPERATE_INCOME", "YSTZ", "YSHZ", "PARENT_NETPROFIT", "SJLTZ", "SJLHZ",
        "XSMLL", "WEIGHTAVG_ROE", "TOTALOPERATEREVE", "MAIN_NP", "KCFJCXSYJLR",
        "KCFJCXSYJLRTZ", "CHZZTS", "YSZKZZTS", "INVENTORY", "ACCOUNTS_RECE",
        "MONETARYFUNDS", "NETCASH_OPERATE",
    ]
    for col in num_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")

    out = (
        out.dropna(subset=["ts_code", "report_dt", "notice_dt"])
        .drop_duplicates(["ts_code", "report_dt"], keep="last")
        .sort_values(["ts_code", "report_dt"])
        .reset_index(drop=True)
    )
    out["d_ystz"] = out.groupby("ts_code")["YSTZ"].diff()
    out["d_sjltz"] = out.groupby("ts_code")["SJLTZ"].diff()
    out["d_gm_qoq"] = out.groupby("ts_code")["XSMLL"].diff()
    out["d_gm_yoy"] = out.groupby("ts_code")["XSMLL"].diff(4)

    FIN_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(FIN_CACHE_PATH, index=False, encoding="utf-8-sig")
    return out


def load_total_shares(ts_codes: list[str], refresh: bool = False) -> dict[str, float]:
    """Load or batch-fetch total share count (in 亿股) via Tencent quote for Mauboussin valuation."""
    shares_map: dict[str, float] = {}
    if SHARES_CACHE_PATH.exists() and not refresh:
        sdf = pd.read_csv(SHARES_CACHE_PATH)
        for _, r in sdf.iterrows():
            if pd.notna(r.get("total_shares_yi")):
                shares_map[str(r["ts_code"])] = float(r["total_shares_yi"])
    missing = [c for c in ts_codes if c not in shares_map]
    if missing:
        tc_list = [f"{c.split('.')[1].lower()}{c.split('.')[0]}" for c in missing]
        try:
            txt = requests.get(f"https://qt.gtimg.cn/q={','.join(tc_list)}", timeout=12).text
            for line, code in zip(txt.strip().splitlines(), missing):
                parts = line.split("~")
                if len(parts) > 46 and parts[3] and parts[45]:
                    px = float(parts[3])
                    mv_yi = float(parts[45])
                    if px > 0 and mv_yi > 0:
                        shares_map[code] = mv_yi / px
        except Exception:
            pass
        if shares_map:
            SHARES_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            pd.DataFrame(
                [{"ts_code": k, "total_shares_yi": v} for k, v in sorted(shares_map.items())]
            ).to_csv(SHARES_CACHE_PATH, index=False)
    return shares_map


def map_static_sw(pub_name: Optional[str], sw_cols: set[str]) -> str:
    if not isinstance(pub_name, str) or not pub_name.strip():
        return "未分类"
    p = pub_name.strip()
    if p in sw_cols:
        return p
    if p in EM_TO_SW_L1 and EM_TO_SW_L1[p] in sw_cols:
        return EM_TO_SW_L1[p]
    for k, v in EM_TO_SW_L1.items():
        if k in p and v in sw_cols:
            return v
    return "未分类"


def compute_implied_cagr(
    pe: Optional[float],
    term_pe: float,
    *,
    req_ret: float = 0.15,
    years: int = 3,
) -> Optional[float]:
    """Mauboussin reverse-engineered 3Y profit CAGR required to earn req_ret/yr ending at term_pe."""
    if pe is None or not np.isfinite(pe) or pe <= 0 or term_pe <= 0:
        return None
    return round(float(((pe / term_pe) ** (1.0 / years) * (1.0 + req_ret) - 1.0) * 100.0), 1)


def _compute_ttm_from_ytd(sub: pd.DataFrame, col: str) -> Optional[float]:
    if sub.empty or col not in sub.columns:
        return None
    d = sub.dropna(subset=["report_dt", col]).drop_duplicates("report_dt", keep="last").sort_values("report_dt")
    if d.empty:
        return None
    lat = d.iloc[-1]
    dt = pd.Timestamp(lat["report_dt"])
    val = float(lat[col])
    if dt.month == 12:
        return val
    prev_fy = d[d["report_dt"] == pd.Timestamp(dt.year - 1, 12, 31)]
    prev_same = d[d["report_dt"] == pd.Timestamp(dt.year - 1, dt.month, dt.day)]
    if not prev_fy.empty and not prev_same.empty:
        return val + float(prev_fy.iloc[-1][col]) - float(prev_same.iloc[-1][col])
    return val * (12.0 / max(1, dt.month))


def _single_quarter_series(sub: pd.DataFrame, col: str) -> pd.Series:
    """Convert cumulative YTD series to single-quarter values indexed by report_dt."""
    if sub.empty or col not in sub.columns:
        return pd.Series(dtype=float)
    d = sub.dropna(subset=["report_dt", col]).drop_duplicates("report_dt", keep="last").sort_values("report_dt")
    s = d.set_index("report_dt")[col].astype(float)
    out = {}
    for dt, val in s.items():
        ts = pd.Timestamp(dt)
        if ts.month == 3:
            out[ts] = val
        else:
            prev_m = ts.month - 3
            prev_day = 30 if prev_m in (6, 9) else 31
            prev_ts = pd.Timestamp(ts.year, prev_m, prev_day)
            if prev_ts in s.index:
                out[ts] = val - float(s.loc[prev_ts])
    return pd.Series(out).sort_index()


def detect_mirage_pe(sub_fin: pd.DataFrame) -> tuple[bool, str]:
    """Detect one-time BD upfront payments or accounting anomalies that distort TTM PE."""
    if sub_fin.empty:
        return False, ""
    rev_col = "TOTALOPERATEREVE" if "TOTALOPERATEREVE" in sub_fin.columns and sub_fin["TOTALOPERATEREVE"].notna().any() else "TOTAL_OPERATE_INCOME"
    sq_rev = _single_quarter_series(sub_fin, rev_col)
    sq_ded = _single_quarter_series(sub_fin, "KCFJCXSYJLR")

    # Check last 4 quarters for accounting mirage: single-quarter deduct profit >= 95% of single-quarter revenue
    if not sq_rev.empty and not sq_ded.empty:
        common = sq_rev.index.intersection(sq_ded.index)[-4:]
        for dt in common:
            rv = float(sq_rev.loc[dt])
            dv = float(sq_ded.loc[dt])
            if rv > 0 and dv > 0 and dv >= rv * 0.95:
                return True, f"会计异象({dt.strftime('%yQ'+str(dt.month//3))}扣非超营收)"

    # Check last 4 quarters for one-time BD upfront jump: single-quarter rev >= 3.5x prior median & GM >= 90%
    if len(sq_rev) >= 4 and "XSMLL" in sub_fin.columns:
        recent_gm = float(sub_fin["XSMLL"].dropna().iloc[-1]) if sub_fin["XSMLL"].notna().any() else 0.0
        if recent_gm >= 90.0:
            tail4 = sq_rev.tail(4)
            for dt, rv in tail4.items():
                prior = sq_rev[sq_rev.index < dt].tail(4)
                if len(prior) >= 2:
                    med = float(prior.median())
                    if med > 0 and rv >= med * 3.5:
                        return True, f"一次性BD首付款({dt.strftime('%yQ'+str(dt.month//3))}营收暴跳)"
    return False, ""


def classify_odds_bet(
    pe_ded: Optional[float],
    implied_cagr: Optional[float],
    ded_yoy: Optional[float],
    ocf_np: Optional[float],
    is_mirage: bool,
    ttm_ded_yi: Optional[float],
) -> str:
    """Classify what a left-side buyer is actually betting on (Time Odds vs High-Growth vs Liquidity Bubble)."""
    if is_mirage:
        return "⚠️假PE/一次性异象"
    if ttm_ded_yi is None or not np.isfinite(ttm_ded_yi):
        return "数据不足"
    if ttm_ded_yi <= 0 or pe_ded is None:
        return "🔴亏损/估值博弈"
    if implied_cagr is not None and implied_cagr <= 28.0 and (ocf_np is None or ocf_np >= 0.5):
        return "🟢基本面时间赔率"
    if (
        implied_cagr is not None
        and implied_cagr <= 45.0
        and ded_yoy is not None
        and ded_yoy >= implied_cagr
        and (ocf_np is None or ocf_np >= 0.7)
    ):
        return "🟢高增兑现赔率"
    if implied_cagr is not None and implied_cagr <= 60.0 and pe_ded < 90.0:
        return "🟡高增兑现考题"
    return "🔴估值流动性赌注"


def evaluate_minefields(
    *,
    risk_bucket: str,
    static_sw: str,
    ar_rev_pct: Optional[float],
    inv_days: Optional[float],
    inv_rev_pct: Optional[float] = None,
    ocf_np: Optional[float],
    ttm_ocf_yi: Optional[float],
    ttm_ded_yi: Optional[float],
    is_mirage: bool,
    mirage_note: str,
    tradable: bool,
) -> list[str]:
    """Apply empirically validated physical minefield kill-switches."""
    flags: list[str] = []
    if not tradable:
        flags.append("观察对照(非核心)")
    if is_mirage:
        flags.append(mirage_note or "假PE异象")
    is_software = ("B4" in risk_bucket) or (static_sw in {"计算机", "传媒"})
    if is_software and ar_rev_pct is not None and ar_rev_pct >= 40.0:
        flags.append(f"🚨软件应收雷({ar_rev_pct:.0f}%)")
    # Guard against ultra-high-GM (>=85%) reagents/biotech where tiny COGS inflates inv_days:
    # require Inventory/TTM_Revenue >= 50% alongside inv_days >= 350 to confirm a real inventory dam.
    if inv_days is not None and inv_days >= 350.0 and (inv_rev_pct is None or inv_rev_pct >= 50.0):
        flags.append(f"存货堰塞湖({inv_days:.0f}天)")
    if ttm_ded_yi is not None and ttm_ded_yi > 0 and ttm_ocf_yi is not None and ttm_ocf_yi < 0:
        flags.append("盈利但现金流为负")
    elif ocf_np is not None and 0 <= ocf_np < 0.35:
        flags.append(f"低收现({ocf_np:.1f})")
    return flags


def classify_decoupling_sonar(
    ex20: Optional[float],
    corr20: Optional[float],
    vol_pct_250: Optional[float],
    vs_avwap60: Optional[float],
) -> str:
    """20D independent pricing sonar vs CSI500 (000905.SH) — clean mid-cap market water level."""
    if ex20 is None or corr20 is None or pd.isna(ex20) or pd.isna(corr20):
        return "数据不足"
    if corr20 < 0.60 and ex20 <= -8.0:
        return "🚨独立脱钩领跌(排雷)"
    if corr20 < 0.68 and ex20 >= 8.0:
        if (vs_avwap60 is not None and vs_avwap60 >= 20.0) or (vol_pct_250 is not None and vol_pct_250 >= 80.0):
            return "🔥独立强突(防追高)"
        return "🟢独立脱钩走强"
    if vol_pct_250 is not None and vol_pct_250 < 15.0 and corr20 < 0.72 and ex20 > -6.0:
        return "⚡缩量脱钩蓄势"
    if corr20 >= 0.78:
        return "🔗指数镜像绑定"
    return "平稳跟踪"


def compute_pca_beta_clusters(
    ret_df: pd.DataFrame,
    name_map: dict[str, str],
    *,
    window: int = 60,
    corr_threshold: float = 0.68,
) -> tuple[dict, dict[str, dict]]:
    """Compute trailing 60D PCA variance structure & greedy average-link latent β clusters."""
    sub = ret_df.tail(window).dropna(axis=1, thresh=max(30, int(window * 0.7))).fillna(0.0)
    if sub.shape[1] < 3:
        return {"pc1_pct": None, "pc3_cum_pct": None, "clusters": []}, {}

    corr = sub.corr().fillna(0.0)
    eigvals, _ = np.linalg.eigh(corr.to_numpy(dtype=float))
    eigvals = np.clip(eigvals[::-1], 0.0, None)
    evr = eigvals / max(1e-9, eigvals.sum()) * 100.0
    pc1_pct = round(float(evr[0]), 1)
    pc3_cum_pct = round(float(evr[:3].sum()), 1)

    codes = list(corr.columns)
    unassigned = set(codes)
    clusters: list[dict] = []
    stock_cluster: dict[str, dict] = {}

    while unassigned:
        best_seed = None
        best_deg = -1
        best_avg = -1.0
        for c in sorted(unassigned):
            nbrs = [o for o in unassigned if o != c and corr.loc[c, o] >= corr_threshold]
            avg_c = float(np.mean([corr.loc[c, o] for o in nbrs])) if nbrs else 0.0
            if (len(nbrs) > best_deg) or (len(nbrs) == best_deg and avg_c > best_avg):
                best_seed = c
                best_deg = len(nbrs)
                best_avg = avg_c
        if best_seed is None or best_deg == 0:
            break

        members = [best_seed]
        unassigned.remove(best_seed)
        while True:
            cand_best = None
            cand_score = -1.0
            for o in sorted(unassigned):
                avg_to_m = float(corr.loc[o, members].mean())
                min_to_m = float(corr.loc[o, members].min())
                if avg_to_m >= corr_threshold and min_to_m >= (corr_threshold - 0.12) and avg_to_m > cand_score:
                    cand_best = o
                    cand_score = avg_to_m
            if cand_best is None:
                break
            members.append(cand_best)
            unassigned.remove(cand_best)

        sub_c = corr.loc[members, members].to_numpy(dtype=float)
        mean_off = float((sub_c.sum() - len(members)) / max(1, len(members) * (len(members) - 1)))
        clusters.append({"members": members, "size": len(members), "avg_corr": round(mean_off, 2)})

    clusters.sort(key=lambda x: (-x["size"], -x["avg_corr"]))
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    cluster_summaries = []
    for idx, cl in enumerate(clusters):
        cid = f"β集群{letters[idx]}" if idx < len(letters) else f"β集群{idx+1}"
        m_names = [name_map.get(c, c) for c in cl["members"]]
        cl["id"] = cid
        cl["names"] = m_names
        short_tag = f"{cid}({cl['size']}只: {'/'.join(m_names[:2])}{'等' if cl['size']>2 else ''})"
        cl["short_tag"] = short_tag
        cluster_summaries.append(cl)
        for c in cl["members"]:
            stock_cluster[c] = {
                "cluster_id": cid,
                "cluster_tag": short_tag,
                "cluster_size": cl["size"],
                "cluster_avg_corr": cl["avg_corr"],
            }

    for c in unassigned:
        s_row = corr.loc[c].drop(labels=[c])
        max_c = float(s_row.max()) if not s_row.empty else 0.0
        stock_cluster[c] = {
            "cluster_id": "独立",
            "cluster_tag": "独立低相关因子",
            "cluster_size": 1,
            "cluster_avg_corr": round(max_c, 2),
        }

    return {"pc1_pct": pc1_pct, "pc3_cum_pct": pc3_cum_pct, "clusters": cluster_summaries}, stock_cluster


def classify_fundamental(sub_fin: pd.DataFrame) -> tuple[str, str, dict]:
    """Classify stock's latest PIT demand & gross-margin health strictly <= as_of."""
    if sub_fin.empty:
        return "财报缺失", "无可用PIT季报", {}
    last = sub_fin.iloc[-1]
    ys = last["YSTZ"]
    dys = last["d_ystz"]
    jl = last["SJLTZ"]
    djl = last["d_sjltz"]
    gm = last["XSMLL"]
    dgm_yoy = last["d_gm_yoy"]
    gm_hist = sub_fin["XSMLL"].dropna().tail(4).tolist()
    gm_trend_str = "→".join(f"{x:.1f}%" for x in gm_hist) if gm_hist else "无"

    gm_falling_2q = len(gm_hist) >= 3 and (gm_hist[-1] < gm_hist[-2] < gm_hist[-3])
    gm_expanding_2q = len(gm_hist) >= 3 and (gm_hist[-1] > gm_hist[-2] > gm_hist[-3])

    rev_col = "TOTALOPERATEREVE" if "TOTALOPERATEREVE" in sub_fin.columns and sub_fin["TOTALOPERATEREVE"].notna().any() else "TOTAL_OPERATE_INCOME"
    np_col = "MAIN_NP" if "MAIN_NP" in sub_fin.columns and sub_fin["MAIN_NP"].notna().any() else "PARENT_NETPROFIT"
    ttm_rev = _compute_ttm_from_ytd(sub_fin, rev_col)
    ttm_np = _compute_ttm_from_ytd(sub_fin, np_col)
    ttm_ded = _compute_ttm_from_ytd(sub_fin, "KCFJCXSYJLR")
    ttm_ocf = _compute_ttm_from_ytd(sub_fin, "NETCASH_OPERATE")

    ttm_rev_yi = (ttm_rev / 1e8) if ttm_rev is not None else None
    ttm_np_yi = (ttm_np / 1e8) if ttm_np is not None else None
    ttm_ded_yi = (ttm_ded / 1e8) if ttm_ded is not None else None
    ttm_ocf_yi = (ttm_ocf / 1e8) if ttm_ocf is not None else None

    ar_v = float(last["ACCOUNTS_RECE"]) / 1e8 if ("ACCOUNTS_RECE" in last.index and pd.notna(last["ACCOUNTS_RECE"])) else None
    ar_rev_pct = (ar_v / ttm_rev_yi * 100.0) if (ar_v is not None and ttm_rev_yi and ttm_rev_yi > 0) else None
    inv_v = float(last["INVENTORY"]) / 1e8 if ("INVENTORY" in last.index and pd.notna(last["INVENTORY"])) else None
    inv_rev_pct = (inv_v / ttm_rev_yi * 100.0) if (inv_v is not None and ttm_rev_yi and ttm_rev_yi > 0) else None
    inv_days = float(last["CHZZTS"]) if ("CHZZTS" in last.index and pd.notna(last["CHZZTS"])) else None
    ded_yoy = float(last["KCFJCXSYJLRTZ"]) if ("KCFJCXSYJLRTZ" in last.index and pd.notna(last["KCFJCXSYJLRTZ"])) else None
    ocf_np = (ttm_ocf_yi / ttm_np_yi) if (ttm_ocf_yi is not None and ttm_np_yi and ttm_np_yi > 0) else None
    is_mirage, mirage_note = detect_mirage_pe(sub_fin)

    info = {
        "report_period": last["report_dt"].strftime("%Y-%m"),
        "notice_date": last["notice_dt"].strftime("%Y-%m-%d"),
        "rev_yoy": None if pd.isna(ys) else round(float(ys), 1),
        "d_rev_yoy": None if pd.isna(dys) else round(float(dys), 1),
        "np_yoy": None if pd.isna(jl) else round(float(jl), 1),
        "ded_yoy": None if ded_yoy is None else round(ded_yoy, 1),
        "d_np_yoy": None if pd.isna(djl) else round(float(djl), 1),
        "gm": None if pd.isna(gm) else round(float(gm), 1),
        "d_gm_yoy": None if pd.isna(dgm_yoy) else round(float(dgm_yoy), 1),
        "gm_trend": gm_trend_str,
        "ttm_rev_yi": None if ttm_rev_yi is None else round(ttm_rev_yi, 1),
        "ttm_ded_yi": None if ttm_ded_yi is None else round(ttm_ded_yi, 1),
        "ttm_ocf_yi": None if ttm_ocf_yi is None else round(ttm_ocf_yi, 1),
        "ar_rev_pct": None if ar_rev_pct is None else round(ar_rev_pct, 1),
        "inv_rev_pct": None if inv_rev_pct is None else round(inv_rev_pct, 1),
        "inv_days": None if inv_days is None else round(inv_days, 0),
        "ocf_np": None if ocf_np is None else round(ocf_np, 2),
        "is_mirage": is_mirage,
        "mirage_note": mirage_note,
    }

    if pd.notna(ys) and ys <= -10.0 and pd.notna(jl) and jl >= 50.0:
        return "主营下滑/非经常驱动", "营收明显下滑但净利暴增，疑为投资/题材驱动", info
    if pd.notna(ys) and ys >= 25 and pd.notna(dys) and dys >= 5 and pd.notna(dgm_yoy) and dgm_yoy > 0:
        return "真需求爆发", "营收高增加速且毛利率同比扩张(定价权增强)", info
    if pd.notna(ys) and ys >= 25 and gm_expanding_2q and pd.notna(jl) and jl >= 30:
        return "真需求爆发", "营收高增且毛利率连续2季扩张", info
    if (gm_falling_2q and pd.notna(dgm_yoy) and dgm_yoy <= -2.0) or (pd.notna(dgm_yoy) and dgm_yoy <= -5.0):
        return "毛利压缩警戒", "毛利率持续/大幅压缩，警惕产能或竞争恶化", info
    if pd.notna(jl) and jl > 0 and pd.notna(djl) and djl <= -40:
        return "高增但二阶失速", "绝对增速仍正但二阶加速度骤降，警惕见顶", info
    if pd.notna(jl) and jl >= 20 and pd.notna(djl) and djl >= 20:
        return "业绩反转加速", "净利同比正增且二阶显著加速", info
    if pd.notna(ys) and ys < 0 and pd.notna(jl) and jl < 0:
        return "基本面承压", "营收与净利双降", info
    if pd.notna(ys) and ys >= 15 and pd.notna(jl) and jl >= 15:
        return "稳健高成长", "营收净利双位数稳步增长", info
    return "稳健/磨底过渡", "增速温和或处于修复过渡期", info


def build_health_board(as_of: AsOf, refresh_fin: bool = False) -> tuple[dict, pd.DataFrame]:
    """Compute the v3.0 Dark Forest Health Board across the full configured stock pool."""
    store = DuckDBStore()
    try:
        universe = load_universe()
        core_assets = list(universe.stocks)
        core_codes = [a.ts_code for a in core_assets]
        asset_by_code = {a.ts_code: a for a in core_assets}
        name_map = {a.ts_code: a.name for a in core_assets}
        bucket_map = {a.ts_code: BUCKET_CN.get(a.bucket, a.bucket) for a in core_assets}

        macro_dash = latest_four_factor_dashboard(store, as_of)

        end_d = as_of.value
        start_d = end_d - timedelta(days=1900)

        bars = get_equity_bars_adjusted(
            as_of, store, ts_codes=core_codes, start=str(start_d), end=str(end_d)
        )
        bars["trade_date"] = pd.to_datetime(bars["trade_date"])
        close = bars.pivot_table(index="trade_date", columns="ts_code", values="adj_close", aggfunc="last").sort_index()
        raw_close = bars.pivot_table(index="trade_date", columns="ts_code", values="close", aggfunc="last").sort_index()
        vol = bars.pivot_table(index="trade_date", columns="ts_code", values="volume", aggfunc="last").sort_index()
        amt = bars.pivot_table(index="trade_date", columns="ts_code", values="amount", aggfunc="last").sort_index()

        sw_start = end_d - timedelta(days=520)
        ind = get_industry_prices(
            as_of, store, sectors=list(SW_L1_SECTOR_CODES), start=str(sw_start), end=str(end_d)
        )
        ind["trade_date"] = pd.to_datetime(ind["trade_date"])
        sw_close = ind.pivot_table(index="trade_date", columns="sector_name", values="close", aggfunc="last").sort_index()
        sw_close = sw_close.reindex(close.index).ffill()
        sw_ma60 = sw_close.rolling(60, min_periods=30).mean()
        sw_ret = sw_close.pct_change(fill_method=None)
        sw_mom60 = sw_close / sw_close.shift(60) - 1.0

        idx_df = get_index_bars(as_of, store, index_codes=["000300.SH", "000905.SH"], start=str(sw_start), end=str(end_d))
        idx_df["trade_date"] = pd.to_datetime(idx_df["trade_date"])
        idx_p = idx_df.pivot_table(index="trade_date", columns="index_code", values="close", aggfunc="last").sort_index().reindex(close.index).ffill()
        hs300 = idx_p["000300.SH"] if "000300.SH" in idx_p.columns else pd.Series(dtype=float)
        csi500 = idx_p["000905.SH"] if "000905.SH" in idx_p.columns else pd.Series(dtype=float)
    finally:
        store.close()

    fin_all = load_core_financials(core_codes, refresh=refresh_fin)
    shares_map = load_total_shares(core_codes, refresh=refresh_fin)
    as_of_ts = pd.Timestamp(as_of.value)
    fin_pit = fin_all[fin_all["notice_dt"] <= as_of_ts].copy() if not fin_all.empty else pd.DataFrame()

    ret = close.pct_change(fill_method=None)
    csi500_ret = csi500.pct_change(fill_method=None) if not csi500.empty else pd.Series(dtype=float)
    sig_dt = close.index[-1]
    sw_cols = set(sw_close.columns)

    # PCA & symmetric latent β clusters (exclude non-tradable contrasts? Keep all so cross-beta stays visible)
    pca_meta, stock_clusters = compute_pca_beta_clusters(ret, name_map, window=60, corr_threshold=0.68)

    rows = []
    hs_ret60 = np.nan
    for tc in core_codes:
        if tc not in close.columns:
            continue
        asset = asset_by_code[tc]
        s_c = close[tc].dropna()
        if len(s_c) < 65:
            continue
        s_raw = raw_close[tc].reindex(s_c.index)
        s_v = vol[tc].reindex(s_c.index).fillna(0.0)
        s_amt = amt[tc].reindex(s_c.index)
        s_r = ret[tc].reindex(s_c.index)
        cur_c = float(s_c.iloc[-1])
        cur_raw = float(s_raw.iloc[-1]) if pd.notna(s_raw.iloc[-1]) else np.nan

        # 5Y position & 1Y high/low
        s_5y = s_c.tail(1250)
        pct_5y = float((s_5y <= cur_c).mean() * 100.0)
        s_1y = s_c.tail(250)
        hi_1y = float(s_1y.max())
        lo_1y = float(s_1y.min())
        gain_from_1y_lo = (cur_c / lo_1y - 1.0) * 100.0 if lo_1y > 0 else np.nan
        dd_from_1y_hi = (cur_c / hi_1y - 1.0) * 100.0 if hi_1y > 0 else np.nan

        # Chip & cost physics
        ma20 = float(s_c.tail(20).mean())
        ma250 = float(s_c.tail(250).mean()) if len(s_c) >= 120 else np.nan
        above_ma250 = bool(pd.notna(ma250) and cur_c > ma250)
        vs_ma250 = (cur_c / ma250 - 1.0) * 100.0 if pd.notna(ma250) else np.nan

        w60_c = s_c.tail(60).to_numpy(float)
        w60_v = s_v.tail(60).to_numpy(float)
        v60_sum = w60_v.sum()
        avwap60 = float((w60_c * w60_v).sum() / v60_sum) if v60_sum > 0 else cur_c
        vs_avwap60 = (cur_c / avwap60 - 1.0) * 100.0
        trap60 = float(w60_v[w60_c > cur_c].sum() / v60_sum * 100.0) if v60_sum > 0 else np.nan

        w250_c = s_c.tail(250).to_numpy(float)
        w250_v = s_v.tail(250).to_numpy(float)
        trap250 = float(w250_v[w250_c > cur_c].sum() / w250_v.sum() * 100.0) if w250_v.sum() > 0 else np.nan

        r20 = s_r.tail(20)
        v20 = s_v.tail(20)
        up_dn20 = float((v20[r20 > 0].sum() - v20[r20 < 0].sum()) / max(1e-9, v20.sum()))
        v250 = s_v.tail(250)
        v5_mean = float(s_v.tail(5).mean())
        vol_peak_max = float(v250.max())
        vol_clear = float(v5_mean / vol_peak_max) if vol_peak_max > 0 else np.nan
        vol_med250 = float(v250.median())
        vol_vs_med250 = float(v5_mean / vol_med250) if vol_med250 > 0 else np.nan
        vol_pct_250 = float((v250 <= v5_mean).mean() * 100.0) if len(v250) >= 20 else np.nan

        # Exact 5D avg amount in 亿元 (prefer canonical amount column, normalized to 元 -> 亿)
        amt5_raw = s_amt.tail(5).dropna()
        if len(amt5_raw) >= 3 and amt5_raw.mean() > 0:
            # DuckDB equity_bar.amount is stored in 元 (from Sina/akshare)
            amt_5d_yi = float(amt5_raw.mean() / 1e8) if amt5_raw.mean() > 1e6 else float(amt5_raw.mean() / 1e4)
        else:
            amt_5d_yi = float((s_raw.tail(5) * s_v.tail(5)).mean() / 1e8) if s_raw.tail(5).notna().all() else np.nan
        vr_5v60 = float(v5_mean / max(1e-9, s_v.tail(60).mean()))

        # Outlier-proof washout stage
        if pd.isna(vol_pct_250) or pd.isna(vol_vs_med250):
            washout_stage = "数据不足"
        elif vol_pct_250 < 15.0 and vol_vs_med250 < 0.60:
            washout_stage = "✅真缩干(<15%分位)"
        elif vol_pct_250 < 35.0 and vol_vs_med250 < 0.90:
            washout_stage = "⏳缩量中(15-35%)"
        else:
            washout_stage = "❌仍活跃(>=35%分位)"

        # v3.1: 20D Independent Pricing Decoupling Sonar vs CSI500 (000905.SH, unbiased mid-cap water level)
        ex20_500, corr20_500 = np.nan, np.nan
        if not csi500.empty:
            bm_sub = csi500.reindex(s_c.index).ffill()
            bm_r = csi500_ret.reindex(s_c.index)
            if len(s_c) >= 21 and bm_sub.iloc[-21] > 0:
                ret20_stk = (cur_c / float(s_c.iloc[-21]) - 1.0) * 100.0
                ret20_bm = (float(bm_sub.iloc[-1]) / float(bm_sub.iloc[-21]) - 1.0) * 100.0
                ex20_500 = ret20_stk - ret20_bm
                c20 = s_r.tail(20).corr(bm_r.tail(20))
                if pd.notna(c20):
                    corr20_500 = float(c20)
        sonar_label = classify_decoupling_sonar(
            None if pd.isna(ex20_500) else ex20_500,
            None if pd.isna(corr20_500) else corr20_500,
            None if pd.isna(vol_pct_250) else vol_pct_250,
            vs_avwap60,
        )

        # Chip & crowding flags
        chip_flags = []
        if pd.notna(vol_pct_250) and vol_pct_250 >= 85.0 and up_dn20 < 0:
            chip_flags.append("天量滞涨禁区")
        elif pd.notna(vol_pct_250) and vol_pct_250 >= 85.0:
            chip_flags.append("量能偏热防拥挤")
        if pd.notna(trap250) and trap250 > 85 and pd.notna(vol_pct_250) and vol_pct_250 >= 45.0:
            chip_flags.append("重套未缩量禁区")
        if vs_avwap60 >= 22.0:
            chip_flags.append("偏离过高防追高")
        if pct_5y >= 95.0:
            chip_flags.append("5年极限高位防补跌")
        elif pd.notna(gain_from_1y_lo) and gain_from_1y_lo >= 85.0 and above_ma250 and up_dn20 <= 0.05:
            chip_flags.append("已大涨高位钝化")
        if above_ma250 and cur_c < ma20:
            if vr_5v60 >= 1.10:
                chip_flags.append("放量破20日线派发")
            elif vr_5v60 < 0.85:
                chip_flags.append("缩量破20日线洗盘")
        if not chip_flags:
            if above_ma250 and vs_avwap60 > 0 and trap60 < 30 and up_dn20 > 0:
                chip_flags.append("筹码极干净")
            elif above_ma250 and vs_avwap60 > 0:
                chip_flags.append("成本线上方")
            elif pd.notna(vol_pct_250) and vol_pct_250 < 15.0:
                chip_flags.append("深水真地量")
            else:
                chip_flags.append("成本线下方承压")

        ret60 = (cur_c / float(s_c.iloc[-60]) - 1.0) * 100.0
        if not hs300.empty:
            hs_sub = hs300.reindex(s_c.index).ffill()
            hs_ret60 = (float(hs_sub.iloc[-1]) / float(hs_sub.iloc[-60]) - 1.0) * 100.0

        # Static & dynamic SW L1 exposure
        sub_fin = fin_pit[fin_pit["ts_code"] == tc].sort_values("report_dt") if not fin_pit.empty else pd.DataFrame()
        pub_name = str(sub_fin["PUBLISHNAME"].iloc[-1]) if (not sub_fin.empty and "PUBLISHNAME" in sub_fin.columns) else ""
        static_sw = map_static_sw(pub_name, sw_cols)
        static_sw_up = None
        if static_sw in sw_close.columns:
            sc_now = sw_close[static_sw].iloc[-1]
            sm_now = sw_ma60[static_sw].iloc[-1]
            if pd.notna(sc_now) and pd.notna(sm_now):
                static_sw_up = bool(sc_now > sm_now)

        r60_stock = s_r.tail(60)
        r180_stock = s_r.iloc[-240:-60] if len(s_r) >= 160 else s_r.head(max(1, len(s_r) - 60))
        sw_corrs = {}
        for sec in sw_ret.columns:
            sr60 = sw_ret[sec].reindex(r60_stock.index)
            if sr60.notna().sum() >= 40:
                c_val = r60_stock.corr(sr60)
                if pd.notna(c_val):
                    sw_corrs[sec] = float(c_val)
        if sw_corrs:
            dyn_sw = max(sw_corrs, key=sw_corrs.get)
            dyn_sw_corr = sw_corrs[dyn_sw]
            dyn_sw_up = bool(sw_close[dyn_sw].iloc[-1] > sw_ma60[dyn_sw].iloc[-1])
            dyn_sw_mom60 = float(sw_mom60[dyn_sw].iloc[-1] * 100.0)
            base_corr = float(r180_stock.corr(sw_ret[dyn_sw].reindex(r180_stock.index))) if len(r180_stock) >= 40 else np.nan
            corr_jump = dyn_sw_corr - base_corr if pd.notna(base_corr) else np.nan
        else:
            dyn_sw, dyn_sw_corr, dyn_sw_up, dyn_sw_mom60, corr_jump = "无", np.nan, None, np.nan, np.nan

        cl_info = stock_clusters.get(
            tc, {"cluster_id": "独立", "cluster_tag": "独立低相关因子", "cluster_size": 1, "cluster_avg_corr": np.nan}
        )
        cross_labeled = (dyn_sw != static_sw) and (pd.notna(dyn_sw_corr) and dyn_sw_corr >= 0.55)

        dyn_crashing = (dyn_sw_up is False) and pd.notna(dyn_sw_mom60) and (dyn_sw_mom60 <= -8.0)
        if dyn_crashing and pd.notna(dyn_sw_corr) and dyn_sw_corr >= 0.60:
            beta_grade = "高危β压崩"
        elif (static_sw_up is False) or (dyn_sw_up is False):
            beta_grade = "中度β逆风"
        elif pd.notna(dyn_sw_corr) and dyn_sw_corr < 0.42:
            beta_grade = "独立低相关"
        else:
            beta_grade = "顺风β护航"

        # PIT Fundamentals + Mauboussin Valuation + Minefield Kill-Switches
        fund_label, _, fund_info = classify_fundamental(sub_fin)
        rev_yoy = fund_info.get("rev_yoy")
        ttm_ded_yi = fund_info.get("ttm_ded_yi")
        ttm_ocf_yi = fund_info.get("ttm_ocf_yi")
        ar_rev_pct = fund_info.get("ar_rev_pct")
        inv_rev_pct = fund_info.get("inv_rev_pct")
        inv_days = fund_info.get("inv_days")
        ocf_np = fund_info.get("ocf_np")
        ded_yoy = fund_info.get("ded_yoy")
        is_mirage = bool(fund_info.get("is_mirage"))
        mirage_note = str(fund_info.get("mirage_note", ""))

        shares_yi = shares_map.get(tc)
        mv_yi = round(cur_raw * shares_yi, 1) if (pd.notna(cur_raw) and shares_yi) else None
        term_pe = float(asset.term_pe) if asset.term_pe else 25.0
        pe_ded = round(mv_yi / ttm_ded_yi, 1) if (mv_yi and ttm_ded_yi and ttm_ded_yi > 0) else None
        implied_3y = compute_implied_cagr(pe_ded, term_pe) if not is_mirage else None
        odds_bet = classify_odds_bet(pe_ded, implied_3y, ded_yoy, ocf_np, is_mirage, ttm_ded_yi)

        minefields = evaluate_minefields(
            risk_bucket=asset.risk_bucket,
            static_sw=static_sw,
            ar_rev_pct=ar_rev_pct,
            inv_days=inv_days,
            inv_rev_pct=inv_rev_pct,
            ocf_np=ocf_np,
            ttm_ocf_yi=ttm_ocf_yi,
            ttm_ded_yi=ttm_ded_yi,
            is_mirage=is_mirage,
            mirage_note=mirage_note,
            tradable=asset.tradable,
        )
        minefield_str = " / ".join(minefields) if minefields else "干净"

        # 5-Tier Action Grade (with v3.0 minefield & non-tradable guards!)
        has_death = any(
            ("禁区" in fl or "派发" in fl or "防追高" in fl or "防拥挤" in fl)
            for fl in chip_flags
        )
        has_software_mine = any("软件应收雷" in fl for fl in minefields)
        is_theme_rev_drop = (fund_label == "主营下滑/非经常驱动") or (rev_yoy is not None and rev_yoy < -5.0)
        strong_fund = fund_label in ("真需求爆发", "业绩反转加速", "稳健高成长")
        weak_fund = fund_label in ("毛利压缩警戒", "高增但二阶失速", "基本面承压")

        if not asset.tradable or has_software_mine:
            tier = "5_观察对照/排雷隔离"
            tier_icon = "⚫ 隔离观察"
            action = f"非核心/触及物理排雷红线({minefield_str})，严禁占主攻仓位"
        elif (
            above_ma250
            and vs_avwap60 > 0
            and trap60 < 35
            and (not has_death)
            and (not is_theme_rev_drop)
            and beta_grade != "高危β压崩"
        ):
            tier = "1_防守/独立强筹码锚"
            tier_icon = "🟢 一梯队"
            if pct_5y >= 95.0:
                action = "筹码极干净但处5年极限高位，不追单股！防守优先用红利ETF+现金"
            else:
                action = f"独立强筹码锚({odds_bet})，可重点跟踪回踩机会"
        elif above_ma250 and vs_avwap60 > 0 and is_theme_rev_drop:
            tier = "3_题材/偏热/高位钝化观察"
            tier_icon = "🟠 三梯队"
            action = "主营营收下滑属题材/非经常驱动，仅作博弈观察不作核心底仓"
        elif above_ma250 and vs_avwap60 > 0:
            tier = "3_题材/偏热/高位钝化观察"
            tier_icon = "🟠 三梯队"
            if "已大涨高位钝化" in chip_flags or "偏离过高防追高" in chip_flags or "量能偏热防拥挤" in chip_flags:
                action = "趋势强但偏热拥挤/偏离过高，严禁追高，等缩量回踩成本线"
            elif beta_grade == "高危β压崩" and trap60 < 30 and (not has_death):
                action = "逆行业β抗跌且筹码干净，待大周期与板块β翻多优先关注"
            else:
                action = "站上成本线但偏热拥挤或受β压制，勿盲目追高"
        elif strong_fund and (not above_ma250 or vs_avwap60 <= 0) and beta_grade in ("高危β压崩", "中度β逆风"):
            tier = "2_真需求被β错杀(右侧反攻首选)"
            tier_icon = "🟡 二梯队"
            if "脱钩领跌" in sonar_label:
                action = "🚨盘面独立脱钩领跌！先核查供应链/大客户隐忧，严禁左侧接飞刀"
            elif pd.notna(vol_pct_250) and vol_pct_250 < 15.0 and pd.notna(vol_vs_med250) and vol_vs_med250 < 0.60:
                action = f"已真缩干浮筹({odds_bet})！盯独立放量阳线与五维温度计交接棒"
            else:
                action = f"严禁左侧接飞刀({odds_bet})！浮筹仍在活跃换手，先等真缩量+大周期翻多"
        elif weak_fund and (not above_ma250):
            tier = "5_基本面失速/毛利压缩+破位"
            tier_icon = "⚫ 五梯队"
            action = "基本面与趋势双弱，坚决回避"
        else:
            tier = "4_深水套牢/β泥潭回避"
            tier_icon = "🔴 四梯队"
            action = f"重套牢/成本线下({odds_bet})，暂不介入"

        rows.append({
            "tier_sort": int(tier[0]),
            "梯队": tier_icon,
            "梯队说明": tier[2:],
            "代码": tc,
            "名称": name_map[tc],
            "可交易": asset.tradable,
            "宏观桶": bucket_map[tc],
            "风险归因桶": asset.risk_bucket or bucket_map[tc],
            "CIO战位": asset.tactical_role or asset.sub_theme,
            "原价": round(cur_raw, 2) if pd.notna(cur_raw) else np.nan,
            "参考市值": mv_yi,
            "5Y分位%": round(pct_5y, 1),
            "距1Y底+%": round(gain_from_1y_lo, 1) if pd.notna(gain_from_1y_lo) else np.nan,
            "距1Y顶%": round(dd_from_1y_hi, 1) if pd.notna(dd_from_1y_hi) else np.nan,
            "60D涨跌%": round(ret60, 1),
            "静态行业": static_sw,
            "静态行业态": "顺风" if static_sw_up else ("逆风" if static_sw_up is False else "无"),
            "动态60D归因板块": f"{dyn_sw}{'(跨界)' if cross_labeled else ''}",
            "板块相关": round(dyn_sw_corr, 2) if pd.notna(dyn_sw_corr) else np.nan,
            "相关跃升": round(corr_jump, 2) if pd.notna(corr_jump) else np.nan,
            "归因板块60D%": round(dyn_sw_mom60, 1) if pd.notna(dyn_sw_mom60) else np.nan,
            "PCA同源β集群": cl_info["cluster_tag"],
            "集群ID": cl_info["cluster_id"],
            "集群均相关": cl_info["cluster_avg_corr"],
            "β传染评级": beta_grade,
            "年线": "上" if above_ma250 else "下",
            "vs年线%": round(vs_ma250, 1) if pd.notna(vs_ma250) else np.nan,
            "vs成本60%": round(vs_avwap60, 1),
            "60D套牢%": round(trap60, 0) if pd.notna(trap60) else np.nan,
            "Up/Dn20": round(up_dn20, 2),
            "250D量分位%": round(vol_pct_250, 1) if pd.notna(vol_pct_250) else np.nan,
            "量/中位": round(vol_vs_med250, 2) if pd.notna(vol_vs_med250) else np.nan,
            "5日均额(亿)": round(amt_5d_yi, 1) if pd.notna(amt_5d_yi) else np.nan,
            "量/年峰": round(vol_clear, 2) if pd.notna(vol_clear) else np.nan,
            "出清进度": washout_stage,
            "20D超额500%": round(ex20_500, 1) if pd.notna(ex20_500) else np.nan,
            "20D相关500": round(corr20_500, 2) if pd.notna(corr20_500) else np.nan,
            "独立定价声呐": sonar_label,
            "筹码诊断": "/".join(chip_flags),
            "财报期": fund_info.get("report_period", "无"),
            "营收YoY%": fund_info.get("rev_yoy"),
            "营收二阶Δ": fund_info.get("d_rev_yoy"),
            "净利YoY%": fund_info.get("np_yoy"),
            "扣非YoY%": ded_yoy,
            "TTM扣非(亿)": ttm_ded_yi,
            "扣非PE": pe_ded,
            "终值PE": term_pe,
            "隐含3Y增速%": implied_3y,
            "赔率赌注": odds_bet,
            "应收/营收%": ar_rev_pct,
            "存货天数": inv_days,
            "收现比": ocf_np,
            "排雷红灯": minefield_str,
            "毛利率4季轨迹": fund_info.get("gm_trend", "无"),
            "毛利同比Δ": fund_info.get("d_gm_yoy"),
            "需求与毛利评级": fund_label,
            "操作定位": action,
        })

    df_out = pd.DataFrame(rows).sort_values(
        ["tier_sort", "250D量分位%", "60D套牢%"], ascending=[True, True, True]
    ).reset_index(drop=True)
    meta = {
        "as_of": str(as_of),
        "signal_date": sig_dt.strftime("%Y-%m-%d"),
        "macro": macro_dash,
        "pca": pca_meta,
        "hs300_ret60": round(hs_ret60, 1) if pd.notna(hs_ret60) else None,
        "count": len(df_out),
        "tradable_count": int(df_out["可交易"].sum()) if not df_out.empty else 0,
    }
    return meta, df_out


def render_markdown_report(meta: dict, df: pd.DataFrame) -> str:
    m = meta["macro"]
    nt = m.get("national_team") or {}
    pca = meta.get("pca") or {}
    n_all = meta["count"]
    n_trd = meta.get("tradable_count", n_all)

    lines: list[str] = []
    lines.append(f"# 核心个股池全维体检看板 v3.0（{n_trd} 可交易核心 + {n_all - n_trd} 观察对照）")
    lines.append("")
    lines.append(
        f"> **体检截面**：`as_of = {meta['as_of']}`（最新行情日 `{meta['signal_date']}`，财报严格 PIT `公告日 <= {meta['as_of']}`，零未来函数）"
    )
    if m.get("status") == "ok":
        lines.append(
            f"> **五维大周期背景**：**{m.get('regime_cn')}** ｜ 两融门禁：**{m.get('margin_gate_cn')}** ｜ 第五维平准基金：**{nt.get('nt_phase_cn', '无')}**（60D 宽基净申赎 `{nt.get('flows_yi', {}).get('broad_60d')} 亿`，上交所 5D 两融 `{nt.get('second_baton_margin_yi', {}).get('sse_margin_5d')} 亿`）"
        )
    lines.append(
        f"> **离线复用命令**：`uv run python tools/stock_health_board.py --as-of {meta['as_of']}`（加 `--refresh-fin` 刷新最新公告季报与股本）"
    )
    lines.append("")

    # Section 1: 5-Tier Summary
    lines.append(f"## 一、全池 {n_all} 只标的五梯队总览")
    lines.append("")
    lines.append("| 体检梯队 | 数量 | 核心含义与完整名单 |")
    lines.append("| :--- | :---: | :--- |")
    for _, grp in df.groupby("tier_sort"):
        r0 = grp.iloc[0]
        names_str = "、".join(grp["名称"].tolist())
        lines.append(f"| **{r0['梯队']}：{r0['梯队说明']}** | **{len(grp)}** | {names_str} |")
    lines.append("")

    # Section 2: PCA Latent Factor Concentration Map
    lines.append("## 二、PCA 隐含同源 β 集群透视（真实风险敞口合并核验）")
    lines.append("")
    lines.append(
        f"近 60 日主成分分析显示：**第一主成分 `PC1` 单独解释全池方差的 `{pca.get('pc1_pct')}%`，前 3 因子合计解释 `{pca.get('pc3_cum_pct')}%`**。同一集群成员在仓位上必须合并视作同一笔 β 暴露："
    )
    lines.append("")
    lines.append("| 同源 β 集群 | 股数 | 内部均相关 | 集群成员名单 |")
    lines.append("| :--- | :---: | :---: | :--- |")
    for cl in pca.get("clusters", []):
        lines.append(f"| **{cl['id']}** | {cl['size']} | `{cl['avg_corr']:.2f}` | {'、'.join(cl['names'])} |")
    indep = df[df["集群ID"] == "独立"]["名称"].tolist()
    lines.append(f"| **独立低相关因子** | {len(indep)} | `<0.68` | {'、'.join(indep)} |")
    lines.append("")

    # Section 3: Four Dark Forest Radars (Crowding / Decoupling Sonar / Washout / Minefields)
    high_crowd = df[(df["可交易"]) & ((df["5Y分位%"] >= 95.0) | (df["vs成本60%"] >= 22.0))]
    decouple_bad = df[df["独立定价声呐"].str.contains("脱钩领跌")]
    decouple_good = df[(df["可交易"]) & (df["独立定价声呐"].str.contains("脱钩走强|缩量脱钩蓄势"))]
    t2_dry = df[(df["tier_sort"] == 2) & (df["出清进度"].str.startswith("✅"))]
    t2_wait = df[(df["tier_sort"] == 2) & (~df["出清进度"].str.startswith("✅"))]
    mines = df[df["排雷红灯"] != "干净"]

    lines.append("## 三、黑暗森林四大实战雷达（20D独立声呐 / 拥挤防追高 / 去极值出清进度 / 物理排雷）")
    lines.append("")
    lines.append(f"1. **📡 20D 独立定价脱钩声呐（统一基准：中证500 `000905.SH`，先于电话会与公告发现聪明钱脚印）**：")
    if len(decouple_bad):
        lines.append("   - **🚨 独立脱钩领跌警报（严禁盲目接飞刀，先查供应链/大客户隐忧！）**：")
        for _, r in decouple_bad.iterrows():
            lines.append(
                f"     - **{r['名称']}**：20D超额中证500 `{r['20D超额500%']:+.1f}%`，20D相关骤降至 `{r['20D相关500']:.2f}` ｜ {r['赔率赌注']} ｜ 排雷：`{r['排雷红灯']}`"
            )
    if len(decouple_good):
        lines.append("   - **⚡ 独立脱钩走强 / 极度缩量蓄势（重点盯盘清单）**：")
        for _, r in decouple_good.iterrows():
            pe_s = f"{r['扣非PE']:.1f}x" if pd.notna(r["扣非PE"]) else "NA"
            cagr_s = f"{r['隐含3Y增速%']:+.1f}%" if pd.notna(r["隐含3Y增速%"]) else "NA"
            lines.append(
                f"     - **{r['名称']}**（{r['独立定价声呐']}）：20D超额500 `{r['20D超额500%']:+.1f}%` / 相关 `{r['20D相关500']:.2f}` ｜ 250D量分位 `{r['250D量分位%']:.1f}%` ｜ 扣非PE `{pe_s}` (隐含3Y `{cagr_s}`, {r['赔率赌注']})"
            )
    lines.append("")

    lines.append(f"2. **🚨 高位拥挤 / 高乖离防追高预警（`5Y分位 >= 95%` 或 `vs成本60 >= +22%`，共 {len(high_crowd)} 只）**：")
    for _, r in high_crowd.iterrows():
        lines.append(
            f"   - **{r['名称']}**（{r['梯队']}）：5Y分位 **`{r['5Y分位%']:.1f}%`**，vs成本60 `{r['vs成本60%']:+.1f}%`，250D量分位 `{r['250D量分位%']:.1f}%` ｜ {r['CIO战位']}"
        )
    lines.append("")

    lines.append(f"3. **🎯 二梯队（真需求被 β 错杀）去极值出清进度（共 {len(t2_dry) + len(t2_wait)} 只）**：")
    if len(t2_dry):
        lines.append("   - **✅ 已真缩干（`250D量分位 < 15%` 且 `量/中位 < 0.60x`）**：")
        for _, r in t2_dry.iterrows():
            cagr_s = f"{r['隐含3Y增速%']:+.1f}%" if pd.notna(r["隐含3Y增速%"]) else "NA"
            lines.append(
                f"     - **{r['名称']}**：量分位 **`{r['250D量分位%']:.1f}%`** (`{r['量/中位']:.2f}x`中位, 日均 `{r['5日均额(亿)']:.1f}亿`) ｜ {r['赔率赌注']}(隐含3Y `{cagr_s}`) ｜ {r['独立定价声呐']}"
            )
    if len(t2_wait):
        lines.append("   - **⏳/❌ 浮筹仍在活跃换手（严禁左侧接刀）**：")
        for _, r in t2_wait.iterrows():
            lines.append(
                f"     - **{r['名称']}**：{r['出清进度']} (`分位{r['250D量分位%']:.1f}%` / `{r['量/中位']:.2f}x`中位 / `{r['5日均额(亿)']:.1f}亿`) ｜ {r['赔率赌注']} ｜ 集群 `{r['集群ID']}`"
            )
    lines.append("")

    lines.append(f"4. **💣 物理排雷红灯清单（软件应收>40% / 存货堰塞湖 / 低收现 / 假PE / 观察隔离，共 {len(mines)} 只）**：")
    for _, r in mines.iterrows():
        lines.append(f"   - **{r['名称']}**（{r['风险归因桶']}）：**{r['排雷红灯']}** ｜ {r['赔率赌注']}")
    lines.append("")

    # Section 4: Full Tables
    lines.append(f"## 四、全池 {n_all} 股全景体检明细表")
    lines.append("")
    lines.append("### 表 A：PCA 同源 β + 5 年位置 + 20D 独立声呐 + 去极值筹码出清")
    lines.append("")
    lines.append("| 梯队 | 名称 (风险桶) | 原价 | 5Y分位 / 距1Y顶 | PCA同源β集群 | 20D超额500(相关) & 独立声呐 | 年线 / vs成本60 / 套牢 | 250D量分位 / 中位比 / 日均额 & 出清 | 筹码诊断 |")
    lines.append("| :--- | :--- | :---: | :---: | :--- | :--- | :---: | :---: | :--- |")
    for _, r in df.iterrows():
        ex_s = f"{r['20D超额500%']:+.1f}%" if pd.notna(r["20D超额500%"]) else "NA"
        cr_s = f"{r['20D相关500']:.2f}" if pd.notna(r["20D相关500"]) else "NA"
        lines.append(
            f"| {r['梯队']} | **{r['名称']}** `{r['风险归因桶'][:2]}` | {r['原价']} | "
            f"`{r['5Y分位%']:.0f}%` / `{r['距1Y顶%']:+.0f}%` | {r['PCA同源β集群']} | "
            f"`{ex_s}`(`{cr_s}`) {r['独立定价声呐']} | "
            f"{r['年线']} / `{r['vs成本60%']:+.1f}%` / `{r['60D套牢%']:.0f}%` | "
            f"`{r['250D量分位%']:.0f}%` / `{r['量/中位']:.2f}x` / `{r['5日均额(亿)']:.1f}亿` {r['出清进度']} | {r['筹码诊断']} |"
        )
    lines.append("")

    lines.append("### 表 B：Mauboussin 价格反推 + 物理排雷 + 毛利率轨迹 + CIO 战位（严格 PIT）")
    lines.append("")
    lines.append("| 梯队 | 名称 | 财报期 | 营收/扣非YoY | 毛利率4季轨迹 | 扣非PE / 终值PE → **隐含3Y增速** | **赔率赌注** | 应收% / 存货天 / 收现比 | 排雷红灯 | CIO 战位 |")
    lines.append("| :--- | :--- | :---: | :---: | :--- | :---: | :--- | :---: | :--- | :--- |")
    for _, r in df.iterrows():
        rev_s = f"{r['营收YoY%']:+.0f}%" if pd.notna(r["营收YoY%"]) else "NA"
        ded_s = f"{r['扣非YoY%']:+.0f}%" if pd.notna(r["扣非YoY%"]) else "NA"
        pe_s = f"{r['扣非PE']:.1f}x" if pd.notna(r["扣非PE"]) else "亏/NA"
        imp_s = f"**{r['隐含3Y增速%']:+.1f}%**" if pd.notna(r["隐含3Y增速%"]) else "—"
        ar_s = f"{r['应收/营收%']:.0f}%" if pd.notna(r["应收/营收%"]) else "—"
        inv_s = f"{r['存货天数']:.0f}天" if pd.notna(r["存货天数"]) else "—"
        ocf_s = f"{r['收现比']:.1f}" if pd.notna(r["收现比"]) else "—"
        lines.append(
            f"| {r['梯队']} | **{r['名称']}** | {r['财报期']} | {rev_s} / {ded_s} | `{r['毛利率4季轨迹']}` | "
            f"{pe_s} / {r['终值PE']:.0f}x → {imp_s} | {r['赔率赌注']} | {ar_s} / {inv_s} / {ocf_s} | {r['排雷红灯']} | {r['CIO战位']} |"
        )
    lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="核心个股池离线体检看板 v3.0（黑暗森林全维雷达）")
    parser.add_argument("--as-of", default="2026-12-29", help="严格PIT观察截止日期 (YYYY-MM-DD)")
    parser.add_argument("--refresh-fin", action="store_true", help="强制从东财刷新全池最新PIT季报与股本")
    parser.add_argument("--out", default="", help="可选：将完整Markdown报告写入指定路径")
    args = parser.parse_args()

    as_of = AsOf.parse(args.as_of)
    meta, df = build_health_board(as_of, refresh_fin=args.refresh_fin)

    print(f"\n=== 核心个股池离线体检看板 v3.0 ({meta['tradable_count']}核心 + {meta['count']-meta['tradable_count']}观察, as_of={meta['as_of']}, 信号日={meta['signal_date']}) ===")
    m = meta["macro"]
    pca = meta["pca"]
    if m.get("status") == "ok":
        nt = m.get("national_team") or {}
        print(f"大周期: {m.get('regime_cn')} | 两融: {m.get('margin_gate_cn')} | 平准基金: {nt.get('nt_phase_cn')}")
    print(f"PCA 风险集中度: PC1={pca.get('pc1_pct')}% | 前3因子合计={pca.get('pc3_cum_pct')}% | 同源集群数={len(pca.get('clusters', []))}")
    show_cols = [
        "梯队", "名称", "风险归因桶", "5Y分位%", "250D量分位%", "20D超额500%",
        "20D相关500", "独立定价声呐", "扣非PE", "隐含3Y增速%", "赔率赌注", "排雷红灯",
    ]
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.width", 240)
    pd.set_option("display.max_rows", 60)
    print(df[show_cols].to_string(index=False))

    md = render_markdown_report(meta, df)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(md, encoding="utf-8")
        print(f"\n[OK] Markdown 体检看板 v3.0 已写入: {out_p}")


if __name__ == "__main__":
    main()
