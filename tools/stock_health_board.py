"""33 只核心个股池离线体检看板工具 v2：《PCA同源β集群 + 5年位置拥挤度 + 筹码出清进度 + 营收/毛利率》.

定位：纯只读离线洞察工具（不改动策略/仓位代码、不触发下单、严格遵守 PIT as_of）。
用法：
    uv run python tools/stock_health_board.py
    uv run python tools/stock_health_board.py --as-of 2026-12-27 --out report.md
    uv run python tools/stock_health_board.py --as-of 2026-12-27 --refresh-fin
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
FIN_CACHE_PATH = PROJECT_ROOT / "data" / "cache" / "core33_financials_pit.csv"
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

# Clean Chinese bucket names (matching config/universe.yaml)
BUCKET_CN: dict[str, str] = {
    "tech_offense": "大科技进攻",
    "defensive_dividend": "避险红利资源",
    "energy_export": "能源电力出海",
    "commercial_space": "商业航天",
    "innovative_pharma": "创新药与AI医药",
    "consumer_growth": "国内消费成长",
    "consumer_elec_export": "消费电子出海",
}


def _fetch_one_fin(ts_code: str) -> Optional[pd.DataFrame]:
    sym = ts_code.split(".")[0]
    params = {
        "reportName": "RPT_LICO_FN_CPD",
        "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,REPORTDATE,NOTICE_DATE,TOTAL_OPERATE_INCOME,YSTZ,YSHZ,PARENT_NETPROFIT,SJLTZ,SJLHZ,XSMLL,WEIGHTAVG_ROE,PUBLISHNAME",
        "filter": f'(SECURITY_CODE="{sym}")',
        "pageNumber": 1,
        "pageSize": 40,
        "sortColumns": "REPORTDATE",
        "sortTypes": -1,
        "source": "WEB",
        "client": "WEB",
    }
    for attempt in range(3):
        try:
            r = requests.get(EM_URL, params=params, timeout=12).json()
            res = r.get("result")
            if res and res.get("data"):
                df = pd.DataFrame(res["data"])
                df["ts_code"] = ts_code
                return df
            return None
        except Exception:
            time.sleep(0.3 * (attempt + 1))
    return None


def load_core_financials(ts_codes: list[str], refresh: bool = False) -> pd.DataFrame:
    """Load or fetch PIT quarterly financials (with exact NOTICE_DATE & gross margin XSMLL)."""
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
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(_fetch_one_fin, missing):
            if res is not None:
                frames.append(res)
    if not frames:
        return pd.DataFrame()

    out = pd.concat(frames, ignore_index=True)
    if "REPORTDATE" in out.columns:
        out["report_dt"] = pd.to_datetime(out["REPORTDATE"], errors="coerce").dt.normalize()
    else:
        out["report_dt"] = pd.to_datetime(out["report_dt"], errors="coerce").dt.normalize()
    if "NOTICE_DATE" in out.columns:
        out["notice_dt"] = pd.to_datetime(out["NOTICE_DATE"], errors="coerce").dt.normalize()
    else:
        out["notice_dt"] = pd.to_datetime(out["notice_dt"], errors="coerce").dt.normalize()

    for col in ("YSTZ", "YSHZ", "SJLTZ", "SJLHZ", "XSMLL", "WEIGHTAVG_ROE"):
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

    keep_cols = [
        "ts_code", "report_dt", "notice_dt", "PUBLISHNAME",
        "YSTZ", "d_ystz", "SJLTZ", "d_sjltz", "XSMLL", "d_gm_qoq", "d_gm_yoy", "WEIGHTAVG_ROE",
    ]
    out = out[[c for c in keep_cols if c in out.columns]]
    FIN_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(FIN_CACHE_PATH, index=False, encoding="utf-8-sig")
    return out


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


def compute_pca_beta_clusters(
    ret_df: pd.DataFrame,
    name_map: dict[str, str],
    *,
    window: int = 60,
    corr_threshold: float = 0.68,
) -> tuple[dict, dict[str, dict]]:
    """Compute trailing 60D PCA variance structure & greedy average-link latent β clusters.

    Replaces misleading one-way "stock A follows stock B" framing with symmetric
    common-factor exposure clusters (showing which stocks are effectively the SAME bet).
    """
    sub = ret_df.tail(window).dropna(axis=1, thresh=max(30, int(window * 0.7))).fillna(0.0)
    if sub.shape[1] < 3:
        return {"pc1_pct": None, "pc3_cum_pct": None, "clusters": []}, {}

    corr = sub.corr().fillna(0.0)
    eigvals, _ = np.linalg.eigh(corr.to_numpy(dtype=float))
    eigvals = np.clip(eigvals[::-1], 0.0, None)
    evr = eigvals / max(1e-9, eigvals.sum()) * 100.0
    pc1_pct = round(float(evr[0]), 1)
    pc3_cum_pct = round(float(evr[:3].sum()), 1)

    # Greedy average-linkage clustering (seed by highest degree >= corr_threshold)
    codes = list(corr.columns)
    unassigned = set(codes)
    clusters: list[dict] = []
    stock_cluster: dict[str, dict] = {}

    while unassigned:
        # Pick seed with most unassigned neighbors >= corr_threshold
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
        # Iteratively add members whose average correlation to current cluster >= corr_threshold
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

    # Sort clusters largest first and assign readable Chinese cluster IDs
    clusters.sort(key=lambda x: (-x["size"], -x["avg_corr"]))
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    cluster_summaries = []
    for idx, cl in enumerate(clusters):
        cid = f"β集群{letters[idx]}" if idx < len(letters) else f"β集群{idx+1}"
        m_names = [name_map.get(c, c) for c in cl["members"]]
        cl["id"] = cid
        cl["names"] = m_names
        # Build intuitive short label from first 2 representative stocks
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
        # Check highest single peer correlation among all stocks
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

    info = {
        "report_period": last["report_dt"].strftime("%Y-%m"),
        "notice_date": last["notice_dt"].strftime("%Y-%m-%d"),
        "rev_yoy": None if pd.isna(ys) else round(float(ys), 1),
        "d_rev_yoy": None if pd.isna(dys) else round(float(dys), 1),
        "np_yoy": None if pd.isna(jl) else round(float(jl), 1),
        "d_np_yoy": None if pd.isna(djl) else round(float(djl), 1),
        "gm": None if pd.isna(gm) else round(float(gm), 1),
        "d_gm_yoy": None if pd.isna(dgm_yoy) else round(float(dgm_yoy), 1),
        "gm_trend": gm_trend_str,
    }

    # Explicit theme/non-operating trap filter: revenue contracting deeply while net profit surges (e.g. 九安医疗)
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
    """Compute the v2 33-stock Health Board (PCA β Clusters + 5Y Crowding + Washout + Demand/Margin)."""
    store = DuckDBStore()
    try:
        universe = load_universe()
        core_assets = [
            a for c, a in universe.asset_map().items() if not c.startswith(("5", "15", "16"))
        ]
        core_codes = [a.ts_code for a in core_assets]
        name_map = {a.ts_code: a.name for a in core_assets}
        bucket_map = {a.ts_code: BUCKET_CN.get(a.bucket, a.bucket) for a in core_assets}

        macro_dash = latest_four_factor_dashboard(store, as_of)

        end_d = as_of.value
        # Load 5.2 years of adjusted bars so 5-year position percentile is exact!
        start_d = end_d - timedelta(days=1900)

        bars = get_equity_bars_adjusted(
            as_of, store, ts_codes=core_codes, start=str(start_d), end=str(end_d)
        )
        bars["trade_date"] = pd.to_datetime(bars["trade_date"])
        close = bars.pivot_table(index="trade_date", columns="ts_code", values="adj_close", aggfunc="last").sort_index()
        raw_close = bars.pivot_table(index="trade_date", columns="ts_code", values="close", aggfunc="last").sort_index()
        vol = bars.pivot_table(index="trade_date", columns="ts_code", values="volume", aggfunc="last").sort_index()

        # 31 canonical SW L1 sectors (last 2 years sufficient for MA60 & 60D/180D correlations)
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

        hs_df = get_index_bars(as_of, store, index_codes=["000300.SH"], start=str(sw_start), end=str(end_d))
        hs_df["trade_date"] = pd.to_datetime(hs_df["trade_date"])
        hs300 = hs_df.drop_duplicates("trade_date", keep="last").set_index("trade_date")["close"].sort_index().reindex(close.index).ffill()
    finally:
        store.close()

    fin_all = load_core_financials(core_codes, refresh=refresh_fin)
    as_of_ts = pd.Timestamp(as_of.value)
    fin_pit = fin_all[fin_all["notice_dt"] <= as_of_ts].copy() if not fin_all.empty else pd.DataFrame()

    ret = close.pct_change(fill_method=None)
    sig_dt = close.index[-1]
    sw_cols = set(sw_close.columns)

    # Upgrade 1: PCA & symmetric latent β clusters
    pca_meta, stock_clusters = compute_pca_beta_clusters(ret, name_map, window=60, corr_threshold=0.68)

    rows = []
    for tc in core_codes:
        if tc not in close.columns:
            continue
        s_c = close[tc].dropna()
        if len(s_c) < 65:
            continue
        s_raw = raw_close[tc].reindex(s_c.index)
        s_v = vol[tc].reindex(s_c.index).fillna(0.0)
        s_r = ret[tc].reindex(s_c.index)
        cur_c = float(s_c.iloc[-1])
        cur_raw = float(s_raw.iloc[-1]) if pd.notna(s_raw.iloc[-1]) else np.nan

        # ── Upgrade 2: 5-Year Position Percentile & 1-Year High/Low Location ──
        s_5y = s_c.tail(1250)
        pct_5y = float((s_5y <= cur_c).mean() * 100.0)
        s_1y = s_c.tail(250)
        hi_1y = float(s_1y.max())
        lo_1y = float(s_1y.min())
        gain_from_1y_lo = (cur_c / lo_1y - 1.0) * 100.0 if lo_1y > 0 else np.nan
        dd_from_1y_hi = (cur_c / hi_1y - 1.0) * 100.0 if hi_1y > 0 else np.nan

        # ── Chip & Cost Physics ──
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
        amt_5d_yi = float((s_raw.tail(5) * s_v.tail(5)).mean() / 1e8) if s_raw.tail(5).notna().all() else np.nan
        vr_5v60 = float(v5_mean / max(1e-9, s_v.tail(60).mean()))

        # Upgrade 4 (v2.1 outlier-proof): 250D volume percentile & median ratio (immune to single-day thematic spikes!)
        if pd.isna(vol_pct_250) or pd.isna(vol_vs_med250):
            washout_stage = "数据不足"
        elif vol_pct_250 < 15.0 and vol_vs_med250 < 0.60:
            washout_stage = "✅真缩干(<15%分位)"
        elif vol_pct_250 < 35.0 and vol_vs_med250 < 0.90:
            washout_stage = "⏳缩量中(15-35%)"
        else:
            washout_stage = "❌仍活跃(>=35%分位)"

        # Death zones & Crowding / Dullness Flags (using outlier-proof vol_pct_250!)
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
        hs_sub = hs300.reindex(s_c.index).ffill()
        hs_ret60 = (float(hs_sub.iloc[-1]) / float(hs_sub.iloc[-60]) - 1.0) * 100.0

        # ── Static & Dynamic SW L1 Sector Exposure ──
        sub_fin = fin_pit[fin_pit["ts_code"] == tc].sort_values("report_dt") if not fin_pit.empty else pd.DataFrame()
        pub_name = str(sub_fin["PUBLISHNAME"].iloc[-1]) if (not sub_fin.empty and "PUBLISHNAME" in sub_fin.columns) else ""
        static_sw = map_static_sw(pub_name, sw_cols)
        static_sw_up = None
        static_sw_mom60 = np.nan
        if static_sw in sw_close.columns:
            sc_now = sw_close[static_sw].iloc[-1]
            sm_now = sw_ma60[static_sw].iloc[-1]
            if pd.notna(sc_now) and pd.notna(sm_now):
                static_sw_up = bool(sc_now > sm_now)
            static_sw_mom60 = float(sw_mom60[static_sw].iloc[-1] * 100.0) if pd.notna(sw_mom60[static_sw].iloc[-1]) else np.nan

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

        # ── PIT Demand & Gross Margin Health ──
        fund_label, fund_desc, fund_info = classify_fundamental(sub_fin)
        rev_yoy = fund_info.get("rev_yoy")

        # ── Overall 5-Tier Action Grade (with Upgrade 2 & Upgrade 3 guards!) ──
        has_death = any(
            ("禁区" in fl or "派发" in fl or "防追高" in fl or "防拥挤" in fl)
            for fl in chip_flags
        )
        # Upgrade 3: Theme/non-operating stocks with sharply negative revenue (e.g. 九安医疗 -24.7%) cannot enter Tier 1!
        is_theme_rev_drop = (fund_label == "主营下滑/非经常驱动") or (rev_yoy is not None and rev_yoy < -5.0)
        strong_fund = fund_label in ("真需求爆发", "业绩反转加速", "稳健高成长")
        weak_fund = fund_label in ("毛利压缩警戒", "高增但二阶失速", "基本面承压")

        if (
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
                action = "筹码干净且位置未透支，磨底期可重点跟踪"
        elif above_ma250 and vs_avwap60 > 0 and is_theme_rev_drop:
            tier = "3_题材/偏热/高位钝化观察"
            tier_icon = "🟠 三梯队"
            action = "主营营收下滑属题材/非经常驱动，仅作博弈观察不作核心底仓"
        elif above_ma250 and vs_avwap60 > 0:
            tier = "3_题材/偏热/高位钝化观察"
            tier_icon = "🟠 三梯队"
            if "已大涨高位钝化" in chip_flags:
                action = "已发酵大涨处高位钝化区(见利好不涨)，耐心等新催化剂或回踩"
            elif beta_grade == "高危β压崩" and trap60 < 30 and (not has_death):
                action = "逆行业β抗跌且筹码干净，待大周期与板块β翻多优先关注"
            else:
                action = "站上成本线但偏热拥挤或受β压制，勿盲目追高"
        elif strong_fund and (not above_ma250 or vs_avwap60 <= 0) and beta_grade in ("高危β压崩", "中度β逆风"):
            tier = "2_真需求被β错杀(右侧反攻首选)"
            tier_icon = "🟡 二梯队"
            if pd.notna(vol_pct_250) and vol_pct_250 < 15.0 and pd.notna(vol_vs_med250) and vol_vs_med250 < 0.60:
                action = "已真缩干浮筹(250D分位<15%)！等五维温度计交接棒一响重点盯盘"
            else:
                action = "严禁左侧接飞刀！浮筹仍在活跃换手，先等真缩量+大周期翻多"
        elif weak_fund and (not above_ma250):
            tier = "5_基本面失速/毛利压缩+破位"
            tier_icon = "⚫ 五梯队"
            action = "基本面与趋势双弱，坚决回避"
        else:
            tier = "4_深水套牢/β泥潭回避"
            tier_icon = "🔴 四梯队"
            action = "重套牢/成本线下，暂不介入"

        rows.append({
            "tier_sort": int(tier[0]),
            "梯队": tier_icon,
            "梯队说明": tier[2:],
            "代码": tc,
            "名称": name_map[tc],
            "宏观桶": bucket_map[tc],
            "原价": round(cur_raw, 2) if pd.notna(cur_raw) else np.nan,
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
            "筹码诊断": "/".join(chip_flags),
            "财报期": fund_info.get("report_period", "无"),
            "营收YoY%": fund_info.get("rev_yoy"),
            "营收二阶Δ": fund_info.get("d_rev_yoy"),
            "净利YoY%": fund_info.get("np_yoy"),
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
        "hs300_ret60": round(hs_ret60, 1) if len(rows) else None,
        "count": len(df_out),
    }
    return meta, df_out


def render_markdown_report(meta: dict, df: pd.DataFrame) -> str:
    m = meta["macro"]
    nt = m.get("national_team") or {}
    pca = meta.get("pca") or {}
    lines: list[str] = []
    lines.append("# 33 只核心个股池深度体检看板 v2（PCA同源β集群 + 5年位置 + 出清进度 + 营收/毛利率）")
    lines.append("")
    lines.append(
        f"> **体检截面**：`as_of = {meta['as_of']}`（最新行情日 `{meta['signal_date']}`，财报严格 PIT `公告日 <= {meta['as_of']}`，零未来函数）"
    )
    if m.get("status") == "ok":
        lines.append(
            f"> **五维大周期背景**：**{m.get('regime_cn')}** ｜ 两融门禁：**{m.get('margin_gate_cn')}** ｜ 第五维平准基金：**{nt.get('nt_phase_cn', '无')}**（60D 宽基净申赎 `{nt.get('flows_yi', {}).get('broad_60d')} 亿`，上交所 5D 两融 `{nt.get('second_baton_margin_yi', {}).get('sse_margin_5d')} 亿`）"
        )
    lines.append(
        f"> **离线复用命令**：`uv run python tools/stock_health_board.py --as-of {meta['as_of']}`（加 `--refresh-fin` 刷新最新公告季报）"
    )
    lines.append("")

    # Section 1: 5-Tier Summary
    lines.append("## 一、全池 33 只标的五梯队总览")
    lines.append("")
    lines.append("| 体检梯队 | 数量 | 核心含义与完整名单 |")
    lines.append("| :--- | :---: | :--- |")
    for _, grp in df.groupby("tier_sort"):
        r0 = grp.iloc[0]
        names_str = "、".join(grp["名称"].tolist())
        lines.append(f"| **{r0['梯队']}：{r0['梯队说明']}** | **{len(grp)}** | {names_str} |")
    lines.append("")

    # Section 2: PCA Latent Factor Concentration Map (Upgrade 1)
    lines.append("## 二、PCA 隐含同源 β 集群透视（33 只票背后其实是几笔押注？）")
    lines.append("")
    lines.append(
        f"近 60 日主成分分析显示：**第一主成分 `PC1` 单独解释全池方差的 `{pca.get('pc1_pct')}%`，前 3 因子合计解释 `{pca.get('pc3_cum_pct')}%`**。以下同源集群在风险预算上必须合并视作同一笔共同 β 暴露："
    )
    lines.append("")
    lines.append("| 同源 β 集群 | 股数 | 内部均相关 | 集群成员名单 |")
    lines.append("| :--- | :---: | :---: | :--- |")
    for cl in pca.get("clusters", []):
        lines.append(f"| **{cl['id']}** | {cl['size']} | `{cl['avg_corr']:.2f}` | {'、'.join(cl['names'])} |")
    indep = df[df["集群ID"] == "独立"]["名称"].tolist()
    lines.append(f"| **独立低相关因子** | {len(indep)} | `<0.68` | {'、'.join(indep)} |")
    lines.append("")

    # Section 3: Key Radar Highlights (Upgrades 2, 3, 4)
    high_crowd = df[df["5Y分位%"] >= 95.0]
    t2_dry = df[(df["tier_sort"] == 2) & (df["出清进度"].str.startswith("✅"))]
    t2_wait = df[(df["tier_sort"] == 2) & (~df["出清进度"].str.startswith("✅"))]
    gm_warn = df[df["需求与毛利评级"].isin(["毛利压缩警戒", "高增但二阶失速", "基本面承压", "主营下滑/非经常驱动"])]

    lines.append("## 三、三大实战雷达（拥挤高位预警 / 去极值二梯队出清进度 / 基本面排雷）")
    lines.append("")
    lines.append(f"1. **🚨 5 年极限高位防补跌预警（`5Y分位 >= 95%`，共 {len(high_crowd)} 只）**：筹码虽干净但拥挤度已达 5 年天花板，**切忌此刻追高单只避险股**，防守优先用分散 `红利ETF + 现金`——")
    for _, r in high_crowd.iterrows():
        lines.append(
            f"   - **{r['名称']}**（{r['梯队']}）：近5年分位 **`{r['5Y分位%']:.1f}%`**，距1年高点 `{r['距1Y顶%']:+.1f}%`，60D套牢 `{r['60D套牢%']:.0f}%`"
        )
    lines.append("")

    lines.append(f"2. **🎯 二梯队（真需求被 β 错杀）去极值出清进度（免疫单日妖股尖峰污染，共 {len(t2_dry) + len(t2_wait)} 只）**：")
    if len(t2_dry):
        lines.append("   - **✅ 已真缩干（`250D量分位 < 15%` 且 `量/中位数 < 0.60x`，一旦五维温度计交接棒优先盯盘）**：")
        for _, r in t2_dry.iterrows():
            lines.append(
                f"     - **{r['名称']}**：250D量分位 **`{r['250D量分位%']:.1f}%`** (`{r['量/中位']:.2f}x` 中位, 日均 `{r['5日均额(亿)']:.1f}亿`) ｜ 年线=`{r['年线']}`，vs成本 `{r['vs成本60%']:+.1f}%` ｜ {r['需求与毛利评级']}"
            )
    if len(t2_wait):
        lines.append("   - **⏳/❌ 浮筹仍在活跃博弈（严禁左侧接飞刀！）**：")
        for _, r in t2_wait.iterrows():
            lines.append(
                f"     - **{r['名称']}**：{r['出清进度']} (`分位{r['250D量分位%']:.1f}%` / `{r['量/中位']:.2f}x` 中位 / 日均 `{r['5日均额(亿)']:.1f}亿`) ｜ 套牢 `{r['60D套牢%']:.0f}%`，同源集群=`{r['集群ID']}` ｜ {r['需求与毛利评级']}"
            )
    lines.append("")

    lines.append(f"3. **⚠️ 排雷清单（毛利压缩 / 二阶失速 / 主营下滑题材驱动，共 {len(gm_warn)} 只）**：")
    for _, r in gm_warn.iterrows():
        lines.append(
            f"   - **{r['名称']} ({r['梯队']})**：**{r['需求与毛利评级']}** ｜ 营收 `{r['营收YoY%']}%`（净利 `{r['净利YoY%']}%`），毛利率 `{r['毛利率4季轨迹']}`"
        )
    lines.append("")

    # Section 4: Full 33-Stock Tables
    lines.append("## 四、全池 33 股全景体检明细表")
    lines.append("")
    lines.append("### 表 A：PCA 同源 β 集群 + 5 年位置分位 + 筹码出清体检")
    lines.append("")
    lines.append("| 梯队 | 名称 (代码) | 原价 | 5Y分位 / 距1Y底 / 距1Y顶 | 静态行业 → 60D真实归因(相关) | PCA同源β集群 | β评级 | 年线 / vs成本60 / 60D套牢 | 250D量分位 / 量中位 / 日均额 & 出清 | 筹码与位置诊断 |")
    lines.append("| :--- | :--- | :---: | :---: | :--- | :--- | :--- | :---: | :---: | :--- |")
    for _, r in df.iterrows():
        lines.append(
            f"| {r['梯队']} | **{r['名称']}** `{r['代码'][:6]}` | {r['原价']} | "
            f"`{r['5Y分位%']:.0f}%` / `{r['距1Y底+%']:+.0f}%` / `{r['距1Y顶%']:+.0f}%` | "
            f"{r['静态行业']} → {r['动态60D归因板块']}(`{r['板块相关']}`) | {r['PCA同源β集群']} | **{r['β传染评级']}** | "
            f"{r['年线']} / `{r['vs成本60%']:+.1f}%` / `{r['60D套牢%']:.0f}%` | "
            f"`{r['250D量分位%']:.0f}%` / `{r['量/中位']:.2f}x` / `{r['5日均额(亿)']:.0f}亿` {r['出清进度']} | {r['筹码诊断']} |"
        )
    lines.append("")

    lines.append("### 表 B：营收爆发力 + 近 4 季毛利率轨迹 + 实战操作定位（严格 PIT）")
    lines.append("")
    lines.append("| 梯队 | 名称 | 财报期 | 营收YoY% (二阶Δ) | 净利YoY% | 近 4 季毛利率轨迹 | 毛利同比Δ | 需求与毛利评级 | 操作定位 |")
    lines.append("| :--- | :--- | :---: | :---: | :---: | :--- | :---: | :--- | :--- |")
    for _, r in df.iterrows():
        rev_s = f"{r['营收YoY%']:+.1f}%" if pd.notna(r["营收YoY%"]) else "NA"
        drev_s = f"{r['营收二阶Δ']:+.1f}" if pd.notna(r["营收二阶Δ"]) else "NA"
        np_s = f"{r['净利YoY%']:+.1f}%" if pd.notna(r["净利YoY%"]) else "NA"
        dgm_s = f"{r['毛利同比Δ']:+.1f}pct" if pd.notna(r["毛利同比Δ"]) else "NA"
        lines.append(
            f"| {r['梯队']} | **{r['名称']}** | {r['财报期']} | {rev_s} ({drev_s}) | {np_s} | `{r['毛利率4季轨迹']}` | {dgm_s} | **{r['需求与毛利评级']}** | {r['操作定位']} |"
        )
    lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="33只核心个股池离线体检看板 v2（PCA同源β集群+5年位置+出清进度+毛利率）")
    parser.add_argument("--as-of", default="2026-12-27", help="严格PIT观察截止日期 (YYYY-MM-DD)")
    parser.add_argument("--refresh-fin", action="store_true", help="强制从东财刷新33股最新PIT季报")
    parser.add_argument("--out", default="", help="可选：将完整Markdown报告写入指定路径")
    args = parser.parse_args()

    as_of = AsOf.parse(args.as_of)
    meta, df = build_health_board(as_of, refresh_fin=args.refresh_fin)

    print(f"\n=== 33 只核心个股池离线体检看板 v2 (as_of={meta['as_of']}, 信号日={meta['signal_date']}) ===")
    m = meta["macro"]
    pca = meta["pca"]
    if m.get("status") == "ok":
        nt = m.get("national_team") or {}
        print(f"大周期: {m.get('regime_cn')} | 两融: {m.get('margin_gate_cn')} | 平准基金: {nt.get('nt_phase_cn')}")
    print(f"PCA 风险集中度: PC1={pca.get('pc1_pct')}% | 前3因子合计={pca.get('pc3_cum_pct')}% | 同源集群数={len(pca.get('clusters', []))}")
    show_cols = [
        "梯队", "名称", "5Y分位%", "距1Y顶%", "集群ID",
        "β传染评级", "年线", "vs成本60%", "60D套牢%", "250D量分位%", "量/中位", "5日均额(亿)", "出清进度", "需求与毛利评级",
    ]
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.width", 220)
    pd.set_option("display.max_rows", 50)
    print(df[show_cols].to_string(index=False))

    md = render_markdown_report(meta, df)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(md, encoding="utf-8")
        print(f"\n[OK] Markdown 体检看板 v2 已写入: {out_p}")


if __name__ == "__main__":
    main()
