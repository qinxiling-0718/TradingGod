"""4-Pillar Institutional A-Share Liquidity & Market State Engine.

Strictly point-in-time (PIT) and deterministic. Uses smoothed 31-SW-L1 industry
breadth with wide hysteresis to eliminate single-day whipsaws (~6-8 transitions/yr):
  - ``ignition``: liquidity + breadth20 thrust (early bull-wave capture window)
  - ``normal``:   healthy or selective market
  - ``defense``:  smoothed breadth + dual-index (HS300 & CYB) breakdown
Plus continuous diagnostic pillars: ``crowded_warning`` (top breadth divergence),
``style_ema`` (ChiNext / Dividend relative trend), ``margin_imp20/60`` (PIT SSE margin),
``vol_pct``, and HS300 ``rsrs``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Mapping, Optional

import numpy as np
import pandas as pd

from tg.api.industry import get_industry_prices
from tg.api.market import (
    get_etf_bars,
    get_index_bars,
    get_macro_rates,
    get_margin_daily,
    get_market_valuation,
)
from tg.ingest.sources.akshare_source import SW_L1_SECTOR_CODES
from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore

CORE_TREND_INDICES: tuple[str, ...] = (
    "000300.SH",  # 沪深300
    "399006.SZ",  # 创业板指
    "000905.SH",  # 中证500
    "000852.SH",  # 中证1000
    "000688.SH",  # 科创50
)
TURNOVER_INDICES: tuple[str, ...] = ("000001.SH", "399001.SZ")
STYLE_DIVIDEND_INDEX = "000015.SH"


@dataclass(frozen=True)
class RegimeParams:
    breadth_ema_span: int = 10
    ignition_liq_fast: float = 1.25
    ignition_breadth20: float = 0.65
    ignition_breadth20_chg10: float = 0.25
    ignition_window_days: int = 25

    defense_enter_breadth_ema: float = 0.32
    defense_panic_breadth_ema: float = 0.18
    defense_exit_breadth_ema: float = 0.42

    crowded_above60: float = 0.50
    crowded_breadth_drop20: float = 0.25
    crowded_breadth50_max: float = 0.45


def compute_rsrs(
    high: pd.Series, low: pd.Series, window: int = 18, z_window: int = 600
) -> pd.Series:
    """Right-skewed R^2-weighted RSRS z-score (diagnostic indicator)."""
    cov = low.rolling(window).cov(high)
    var = low.rolling(window).var().replace(0.0, np.nan)
    beta = cov / var
    r2 = low.rolling(window).corr(high) ** 2
    mean = beta.rolling(z_window, min_periods=120).mean()
    std = beta.rolling(z_window, min_periods=120).std().replace(0.0, np.nan)
    return ((beta - mean) / std) * r2


def compute_regime_frame(
    index_close: pd.DataFrame,
    index_volume: pd.DataFrame,
    industry_close: pd.DataFrame,
    *,
    index_high: Optional[pd.DataFrame] = None,
    index_low: Optional[pd.DataFrame] = None,
    margin_balance: Optional[pd.Series] = None,
    params: RegimeParams = RegimeParams(),
) -> pd.DataFrame:
    """Pure, no-lookahead 4-pillar smoothed institutional regime classification."""
    if index_close.empty:
        return pd.DataFrame()

    cal = index_close.index.sort_values()
    idx_c = index_close.reindex(cal)

    # ── Pillar 1: Core index trend structure ──
    trend_cols = [c for c in CORE_TREND_INDICES if c in idx_c.columns]
    if not trend_cols:
        trend_cols = list(idx_c.columns)
    tc = idx_c[trend_cols]

    def _frac_above(window: int) -> pd.Series:
        ma = tc.rolling(window, min_periods=window).mean()
        valid = tc.notna() & ma.notna()
        return ((tc > ma) & valid).sum(axis=1) / valid.sum(axis=1).replace(0, np.nan)

    above20 = _frac_above(20)
    above60 = _frac_above(60)
    above120 = _frac_above(120)
    above200 = _frac_above(200)

    hs_c = idx_c["000300.SH"] if "000300.SH" in idx_c.columns else tc.iloc[:, 0]
    cyb_c = idx_c["399006.SZ"] if "399006.SZ" in idx_c.columns else tc.iloc[:, -1]
    hs_below60 = hs_c < hs_c.rolling(60, min_periods=60).mean()
    cyb_below60 = cyb_c < cyb_c.rolling(60, min_periods=60).mean()

    # Growth vs Dividend style risk-appetite ratio (ChiNext / SSE Dividend)
    if STYLE_DIVIDEND_INDEX in idx_c.columns and "399006.SZ" in idx_c.columns:
        div_c = idx_c[STYLE_DIVIDEND_INDEX].replace(0.0, np.nan)
        style_ratio = cyb_c / div_c
        style_trend = style_ratio / style_ratio.rolling(60, min_periods=30).mean() - 1.0
        style_ema = style_trend.ewm(span=params.breadth_ema_span, adjust=False).mean()
    else:
        style_ema = pd.Series(0.0, index=cal)

    if (
        index_high is not None
        and index_low is not None
        and "000300.SH" in index_high.columns
        and "000300.SH" in index_low.columns
    ):
        rsrs = compute_rsrs(
            index_high["000300.SH"].reindex(cal),
            index_low["000300.SH"].reindex(cal),
        )
    else:
        rsrs = pd.Series(np.nan, index=cal)

    # ── Pillar 2: Unbiased 31-SW-L1 internal breadth + smoothed EMA ──
    if not industry_close.empty:
        ind = industry_close.reindex(cal).ffill()

        def _b(window: int, min_p: Optional[int] = None) -> pd.Series:
            ma = ind.rolling(window, min_periods=min_p or window).mean()
            valid = ind.notna() & ma.notna()
            return ((ind > ma) & valid).sum(axis=1) / valid.sum(axis=1).replace(0, np.nan)

        breadth20 = _b(20)
        breadth50 = _b(50)
        breadth200 = _b(200, min_p=120)
    else:
        breadth20 = above20.copy()
        breadth50 = above60.copy()
        breadth200 = above200.copy()

    breadth50_ema = breadth50.ewm(span=params.breadth_ema_span, adjust=False).mean()
    breadth20_chg10 = breadth20 - breadth20.shift(10)
    breadth50_drop20 = breadth50.rolling(20, min_periods=5).max() - breadth50

    # ── Pillar 3: Structural liquidity (SH+SZ turnover ratios + PIT margin) ──
    vol_ratios_fast = []
    vol_ratios_med = []
    for code in TURNOVER_INDICES:
        if code in index_volume.columns:
            v = pd.to_numeric(index_volume[code].reindex(cal), errors="coerce").ffill()
            vol_ratios_fast.append(
                v.rolling(5, min_periods=3).mean() / v.rolling(60, min_periods=20).mean()
            )
            vol_ratios_med.append(
                v.rolling(20, min_periods=10).mean() / v.rolling(120, min_periods=40).mean()
            )
    if vol_ratios_fast:
        liq_fast = pd.concat(vol_ratios_fast, axis=1).mean(axis=1)
        liq_med = pd.concat(vol_ratios_med, axis=1).mean(axis=1)
    else:
        liq_fast = pd.Series(1.0, index=cal)
        liq_med = pd.Series(1.0, index=cal)

    if margin_balance is not None and not margin_balance.empty:
        m = margin_balance.reindex(cal).ffill()
        margin_imp20 = m / m.rolling(20, min_periods=10).mean() - 1.0
        margin_imp60 = m / m.rolling(60, min_periods=20).mean() - 1.0
    else:
        margin_imp20 = pd.Series(np.nan, index=cal)
        margin_imp60 = pd.Series(np.nan, index=cal)

    # ── Pillar 4: Volatility stress ──
    vol_parts = []
    for code in ("000300.SH", "399006.SZ"):
        if code in idx_c.columns:
            v20 = idx_c[code].pct_change().rolling(20, min_periods=15).std() * np.sqrt(252.0)
            vol_parts.append(v20.rolling(252, min_periods=60).rank(pct=True))
    vol_pct = (
        pd.concat(vol_parts, axis=1).mean(axis=1)
        if vol_parts
        else pd.Series(0.5, index=cal)
    )

    # ── Smoothed Hysteresis State Machine ──
    states: list[str] = []
    triggers: list[str] = []
    crowded_flags: list[bool] = []
    ign_left: list[int] = []

    cur = "normal"
    days_in_state = 0

    for dt in cal:
        b_ema = breadth50_ema.loc[dt]
        b20 = breadth20.loc[dt]
        b50 = breadth50.loc[dt]
        b20_c = breadth20_chg10.loc[dt]
        b50_d = breadth50_drop20.loc[dt]
        a60 = above60.loc[dt]
        lf = liq_fast.loc[dt]
        hs_dn = bool(hs_below60.loc[dt]) if pd.notna(hs_below60.loc[dt]) else False
        cyb_dn = bool(cyb_below60.loc[dt]) if pd.notna(cyb_below60.loc[dt]) else False

        if pd.isna(b_ema) or pd.isna(a60):
            states.append("normal")
            triggers.append("warmup")
            crowded_flags.append(False)
            ign_left.append(0)
            continue

        is_crowded = bool(
            a60 >= params.crowded_above60
            and pd.notna(b50_d)
            and b50_d >= params.crowded_breadth_drop20
            and b50 < params.crowded_breadth50_max
        )
        is_ignition = bool(
            pd.notna(lf)
            and lf >= params.ignition_liq_fast
            and pd.notna(b20)
            and b20 >= params.ignition_breadth20
            and pd.notna(b20_c)
            and b20_c >= params.ignition_breadth20_chg10
        )
        enter_defense = bool(
            (b_ema < params.defense_enter_breadth_ema and hs_dn and cyb_dn)
            or (b_ema < params.defense_panic_breadth_ema)
        )
        exit_defense = bool(b_ema > params.defense_exit_breadth_ema or is_ignition)

        trig = cur
        if is_ignition:
            cur = "ignition"
            days_in_state = 0
            trig = "ignition_trigger"
        elif cur == "defense":
            if exit_defense:
                cur = "normal"
                days_in_state = 0
                trig = "defense_exit"
            else:
                trig = "defense_hold"
        elif cur == "ignition":
            if enter_defense:
                cur = "defense"
                days_in_state = 0
                trig = "defense_trigger"
            elif days_in_state >= params.ignition_window_days:
                cur = "normal"
                days_in_state = 0
                trig = "ignition_complete"
            else:
                trig = "ignition_window"
        else:  # normal
            if enter_defense:
                cur = "defense"
                days_in_state = 0
                trig = "defense_trigger"
            else:
                trig = "crowded_warning" if is_crowded else "normal"

        days_in_state += 1
        states.append(cur)
        triggers.append(trig)
        crowded_flags.append(is_crowded)
        ign_left.append(
            max(0, params.ignition_window_days - days_in_state) if cur == "ignition" else 0
        )

    return pd.DataFrame(
        {
            "state": states,
            "trigger": triggers,
            "crowded_warning": crowded_flags,
            "ignition_days_left": ign_left,
            "above20": above20,
            "above60": above60,
            "above120": above120,
            "above200": above200,
            "breadth20": breadth20,
            "breadth50": breadth50,
            "breadth50_ema": breadth50_ema,
            "breadth200": breadth200,
            "breadth20_chg10": breadth20_chg10,
            "breadth50_drop20": breadth50_drop20,
            "liq_fast": liq_fast,
            "liq_med": liq_med,
            "margin_imp20": margin_imp20,
            "margin_imp60": margin_imp60,
            "style_ema": style_ema,
            "vol_pct": vol_pct,
            "rsrs": rsrs,
        },
        index=cal,
    )


def load_regime_history(
    store: DuckDBStore,
    as_of: AsOf,
    *,
    start: date,
    end: date,
    params: RegimeParams = RegimeParams(),
) -> pd.DataFrame:
    """Load PIT data from DuckDB and compute daily regime history over [start, end]."""
    fetch_start = str(start - timedelta(days=450))
    fetch_end = str(min(end, as_of.value))

    all_idx = list(
        dict.fromkeys((*CORE_TREND_INDICES, *TURNOVER_INDICES, STYLE_DIVIDEND_INDEX))
    )
    idx_df = get_index_bars(
        as_of, store, index_codes=all_idx, start=fetch_start, end=fetch_end
    )
    if idx_df.empty:
        return pd.DataFrame()
    idx_df = idx_df.copy()
    idx_df["trade_date"] = pd.to_datetime(idx_df["trade_date"])

    idx_close = idx_df.pivot_table(
        index="trade_date", columns="index_code", values="close", aggfunc="last"
    ).sort_index()
    idx_high = idx_df.pivot_table(
        index="trade_date", columns="index_code", values="high", aggfunc="last"
    ).sort_index()
    idx_low = idx_df.pivot_table(
        index="trade_date", columns="index_code", values="low", aggfunc="last"
    ).sort_index()
    idx_vol = idx_df.pivot_table(
        index="trade_date", columns="index_code", values="volume", aggfunc="last"
    ).sort_index()

    ind_df = get_industry_prices(
        as_of, store, sectors=list(SW_L1_SECTOR_CODES), start=fetch_start, end=fetch_end
    )
    if ind_df.empty:
        ind_df = get_industry_prices(as_of, store, start=fetch_start, end=fetch_end)
    if not ind_df.empty:
        ind_df = ind_df.copy()
        ind_df["trade_date"] = pd.to_datetime(ind_df["trade_date"])
        ind_close = ind_df.pivot_table(
            index="trade_date", columns="sector_code", values="close", aggfunc="last"
        ).sort_index()
    else:
        ind_close = pd.DataFrame()

    margin_series: Optional[pd.Series] = None
    if store.table_exists("margin_daily"):
        m_df = get_margin_daily(
            as_of, store, exchange="SSE", start=fetch_start, end=fetch_end
        )
        if not m_df.empty:
            m_df = m_df.copy()
            m_df["trade_date"] = pd.to_datetime(m_df["trade_date"])
            m_raw = (
                m_df.drop_duplicates("trade_date", keep="last")
                .sort_values("trade_date")
                .set_index("trade_date")["margin_balance"]
            )
            margin_series = m_raw.reindex(idx_close.index).ffill().shift(1)

    full = compute_regime_frame(
        idx_close,
        idx_vol,
        ind_close,
        index_high=idx_high,
        index_low=idx_low,
        margin_balance=margin_series,
        params=params,
    )
    return full.loc[pd.Timestamp(start) : pd.Timestamp(end)]


def latest_regime_snapshot(
    store: DuckDBStore,
    as_of: AsOf,
    *,
    params: RegimeParams = RegimeParams(),
) -> dict:
    """Return a structured single-day regime & liquidity report as of ``as_of``."""
    history = load_regime_history(
        store,
        as_of,
        start=as_of.value - timedelta(days=45),
        end=as_of.value,
        params=params,
    )
    if history.empty:
        return {
            "as_of": str(as_of),
            "status": "data_gap",
            "state": "normal",
            "pillars": {},
        }
    dt = history.index[-1]
    row = history.iloc[-1]

    def _f(val) -> Optional[float]:
        return None if pd.isna(val) else round(float(val), 4)

    return {
        "as_of": str(as_of),
        "signal_date": str(dt.date()),
        "status": "ok",
        "state": str(row["state"]),
        "trigger": str(row["trigger"]),
        "crowded_warning": bool(row["crowded_warning"]),
        "ignition_days_left": int(row["ignition_days_left"]),
        "pillars": {
            "trend": {
                "above20": _f(row["above20"]),
                "above60": _f(row["above60"]),
                "above120": _f(row["above120"]),
                "above200": _f(row["above200"]),
                "style_cyb_vs_div_ema": _f(row["style_ema"]),
                "rsrs": _f(row["rsrs"]),
            },
            "breadth_31sw": {
                "breadth20": _f(row["breadth20"]),
                "breadth50": _f(row["breadth50"]),
                "breadth50_ema10": _f(row["breadth50_ema"]),
                "breadth200": _f(row["breadth200"]),
                "breadth20_chg10": _f(row["breadth20_chg10"]),
                "breadth50_drop20": _f(row["breadth50_drop20"]),
            },
            "liquidity": {
                "liq_fast_5v60": _f(row["liq_fast"]),
                "liq_med_20v120": _f(row["liq_med"]),
                "margin_imp20": _f(row["margin_imp20"]),
                "margin_imp60": _f(row["margin_imp60"]),
            },
            "volatility": {
                "vol_pct_252d": _f(row["vol_pct"]),
            },
        },
    }


# ── v2.0: 4-Factor Continuous Smooth Big-Cycle Dashboard Engine ─────────────

TMT_L1_SECTORS: tuple[str, ...] = (
    "sw_electronics",
    "sw_telecom_l1",
    "sw_computer_l1",
    "sw_media",
)
DUAL_CORE_A_ETFS: tuple[str, ...] = (
    "510300.SH",
    "159915.SZ",
    "588000.SH",
    "510880.SH",
)
DUAL_CORE_GLOBAL_ETFS: tuple[str, ...] = ("518880.SH", "513100.SH")


@dataclass(frozen=True)
class FourFactorParams:
    trend_windows: tuple[int, ...] = (60, 120, 180, 250)
    style_windows: tuple[int, ...] = (60, 120, 180, 250)
    global_windows: tuple[int, ...] = (40, 80, 120, 200)
    ma_ramp_band: float = 0.04
    smooth_span: int = 8
    style_span: int = 10
    brake_span: int = 5
    odds_scale: float = 0.85
    brake_power: float = 1.35

    @classmethod
    def from_mapping(cls, mapping: Mapping[str, object]) -> "FourFactorParams":
        kwargs = {}
        for field_name in cls.__dataclass_fields__:
            if field_name not in mapping:
                continue
            val = mapping[field_name]
            default = getattr(cls, field_name)
            if isinstance(default, tuple):
                kwargs[field_name] = tuple(int(x) for x in val)  # type: ignore[union-attr]
            elif isinstance(default, int):
                kwargs[field_name] = int(val)
            else:
                kwargs[field_name] = float(val)
        return cls(**kwargs)


def _multi_ma_score(
    series: pd.Series,
    windows: tuple[int, ...],
    ramp_band: float = 0.04,
) -> pd.Series:
    """Smooth continuous [0, 1] consensus across multiple slow MA horizons."""
    parts = []
    band = max(ramp_band, 1e-4)
    for w in windows:
        ma = series.rolling(w, min_periods=min(w, 60)).mean()
        dist = (series / ma - 1.0).clip(-band, band) / (2.0 * band) + 0.5
        parts.append(dist)
    return pd.concat(parts, axis=1).mean(axis=1)


def _expanding_pct_rank(raw_series: pd.Series, target_cal: pd.DatetimeIndex, min_periods: int = 24) -> pd.Series:
    """Strictly causal expanding percentile rank evaluated at observation dates then ffilled."""
    clean = pd.to_numeric(raw_series, errors="coerce").dropna().sort_index()
    if clean.empty:
        return pd.Series(np.nan, index=target_cal)
    vals = clean.to_numpy(dtype=float)
    ranks = np.full(len(vals), np.nan, dtype=float)
    for i in range(len(vals)):
        if i + 1 < min_periods:
            continue
        window = vals[: i + 1]
        ranks[i] = float(np.mean(window <= vals[i]))
    rank_s = pd.Series(ranks, index=clean.index)
    return rank_s.reindex(target_cal.union(rank_s.index)).sort_index().ffill().reindex(target_cal)


def compute_four_factor_frame(
    index_close: pd.DataFrame,
    industry_close: pd.DataFrame,
    industry_amount: pd.DataFrame,
    *,
    etf_adj_close: Optional[pd.DataFrame] = None,
    alla_pe_median: Optional[pd.Series] = None,
    cyb_pe: Optional[pd.Series] = None,
    hs300_pe: Optional[pd.Series] = None,
    cn10y: Optional[pd.Series] = None,
    params: FourFactorParams = FourFactorParams(),
) -> pd.DataFrame:
    """Pure, strictly PIT 4-Factor Continuous Smooth Big-Cycle Engine (Constitution v2.0)."""
    if index_close.empty:
        return pd.DataFrame()

    cal = index_close.index.sort_values()
    idx_c = index_close.reindex(cal)
    hs = idx_c["000300.SH"] if "000300.SH" in idx_c.columns else idx_c.iloc[:, 0]
    cyb = idx_c["399006.SZ"] if "399006.SZ" in idx_c.columns else idx_c.iloc[:, -1]

    # ── 1. Multi-Horizon Slow Trend & Breadth Consensus (S_trend) ──
    s_hs_trend = _multi_ma_score(hs, params.trend_windows, params.ma_ramp_band)
    s_cyb_trend = _multi_ma_score(cyb, params.trend_windows, params.ma_ramp_band)

    if not industry_close.empty:
        ind_c = industry_close.reindex(cal).ffill()
        ma50 = ind_c.rolling(50, min_periods=50).mean()
        ma200 = ind_c.rolling(200, min_periods=120).mean()
        b50 = ((ind_c > ma50) & ind_c.notna() & ma50.notna()).sum(axis=1) / (
            ind_c.notna() & ma50.notna()
        ).sum(axis=1).replace(0, np.nan)
        b200 = ((ind_c > ma200) & ind_c.notna() & ma200.notna()).sum(axis=1) / (
            ind_c.notna() & ma200.notna()
        ).sum(axis=1).replace(0, np.nan)
    else:
        b50 = (s_hs_trend + s_cyb_trend) * 0.5
        b200 = b50.copy()

    b50_ema = b50.ewm(span=10, adjust=False).mean()
    b200_ema = b200.ewm(span=10, adjust=False).mean()
    s_breadth = (0.55 * b50_ema + 0.45 * b200_ema).clip(0.0, 1.0)
    s_trend = (
        0.35 * s_hs_trend + 0.30 * s_cyb_trend + 0.35 * s_breadth
    ).ewm(span=params.smooth_span, adjust=False).mean().clip(0.0, 1.0)

    # ── 2. Left-Side Valuation & Chip-Clearing Odds (S_odds) ──
    alla_pct = (
        _expanding_pct_rank(alla_pe_median, cal, min_periods=24)
        if alla_pe_median is not None and not alla_pe_median.empty
        else pd.Series(0.5, index=cal)
    )
    cyb_pct = (
        _expanding_pct_rank(cyb_pe, cal, min_periods=24)
        if cyb_pe is not None and not cyb_pe.empty
        else pd.Series(0.5, index=cal)
    )
    if (
        hs300_pe is not None
        and not hs300_pe.empty
        and cn10y is not None
        and not cn10y.empty
    ):
        hs_pe_clean = pd.to_numeric(hs300_pe, errors="coerce").dropna().sort_index()
        hs_pe_al = hs_pe_clean.reindex(cal.union(hs_pe_clean.index)).sort_index().ffill().reindex(cal)
        rate_al = pd.to_numeric(cn10y, errors="coerce").dropna().sort_index().reindex(cal.union(cn10y.index)).sort_index().ffill().reindex(cal)
        hs300_erp = (100.0 / hs_pe_al.replace(0.0, np.nan)) - rate_al
        erp_pct = _expanding_pct_rank(hs300_erp, cal, min_periods=120)
    else:
        hs300_erp = pd.Series(np.nan, index=cal)
        erp_pct = pd.Series(0.5, index=cal)

    val_cheap = (
        0.40 * (1.0 - alla_pct.fillna(0.5))
        + 0.35 * (1.0 - cyb_pct.fillna(0.5))
        + 0.25 * erp_pct.fillna(0.5)
    ).clip(0.0, 1.0)

    if not industry_amount.empty:
        ind_a = industry_amount.reindex(cal)
        ind_a = ind_a.where(ind_a > 0).ffill().fillna(0.0)
        tot_amt = ind_a.sum(axis=1)
        tot_amt_5d = tot_amt.rolling(5, min_periods=3).mean()
        amt_vs_peak = tot_amt_5d / tot_amt_5d.rolling(252, min_periods=60).max().replace(0.0, np.nan)

        tmt_cols = [c for c in TMT_L1_SECTORS if c in ind_a.columns]
        if tmt_cols:
            tmt_amt = ind_a[tmt_cols].sum(axis=1)
            tmt_amt_5d = tmt_amt.rolling(5, min_periods=3).mean()
            tmt_vs_peak = tmt_amt_5d / tmt_amt_5d.rolling(252, min_periods=60).max().replace(0.0, np.nan)
            tmt_share = (tmt_amt / tot_amt.replace(0.0, np.nan)).rolling(5, min_periods=3).mean()
            tmt_rel = tmt_share / tmt_share.rolling(504, min_periods=120).median().replace(0.0, np.nan)
        else:
            tmt_vs_peak = amt_vs_peak.copy()
            tmt_rel = pd.Series(1.0, index=cal)
    else:
        amt_vs_peak = pd.Series(0.6, index=cal)
        tmt_vs_peak = pd.Series(0.6, index=cal)
        tmt_rel = pd.Series(1.0, index=cal)

    vol_cleared = (
        0.55 * ((0.80 - amt_vs_peak.fillna(0.6).clip(0.30, 0.80)) / 0.50)
        + 0.45 * ((0.80 - tmt_vs_peak.fillna(0.6).clip(0.30, 0.80)) / 0.50)
    ).clip(0.0, 1.0)
    cyb_dd252 = cyb / cyb.rolling(252, min_periods=60).max() - 1.0
    deep_dd = ((-cyb_dd252.fillna(0.0).clip(-0.45, -0.05) - 0.05) / 0.40).clip(0.0, 1.0)
    s_odds = (
        0.40 * val_cheap + 0.40 * vol_cleared + 0.20 * deep_dd
    ).ewm(span=params.smooth_span, adjust=False).mean().clip(0.0, 1.0)

    # ── 3. Climax Top Crowding & Divergence Brake (S_brake) ──
    hot_vol = ((amt_vs_peak.fillna(0.5).clip(0.65, 0.95) - 0.65) / 0.30).clip(0.0, 1.0)
    hot_crowd = ((tmt_rel.fillna(1.0).clip(1.10, 1.50) - 1.10) / 0.40).clip(0.0, 1.0)
    hot_val = ((alla_pct.fillna(0.5).clip(0.55, 0.90) - 0.55) / 0.35).clip(0.0, 1.0)
    heat = np.maximum(hot_vol * np.maximum(hot_crowd, hot_val), hot_val ** 2)
    weak_b = ((0.55 - b50_ema.fillna(0.5).clip(0.15, 0.55)) / 0.40).clip(0.0, 1.0)
    s_brake = (
        heat * (0.45 + 0.55 * weak_b)
    ).ewm(span=params.brake_span, adjust=False).mean().clip(0.0, 1.0)

    # ── 4. Multi-Horizon Growth vs Dividend Style Score (S_style) ──
    if (
        etf_adj_close is not None
        and "159915.SZ" in etf_adj_close.columns
        and "510880.SH" in etf_adj_close.columns
    ):
        sty_ratio = etf_adj_close["159915.SZ"].reindex(cal) / etf_adj_close["510880.SH"].reindex(cal).replace(0.0, np.nan)
    elif STYLE_DIVIDEND_INDEX in idx_c.columns:
        sty_ratio = cyb / idx_c[STYLE_DIVIDEND_INDEX].replace(0.0, np.nan)
    else:
        sty_ratio = pd.Series(1.0, index=cal)
    s_style = _multi_ma_score(sty_ratio, params.style_windows, params.ma_ramp_band).ewm(
        span=params.style_span, adjust=False
    ).mean().clip(0.0, 1.0)

    # ── 5. Smooth Global Anchor Scores (Gold & Nasdaq) ──
    if etf_adj_close is not None and "518880.SH" in etf_adj_close.columns:
        s_gold = _multi_ma_score(
            etf_adj_close["518880.SH"].reindex(cal), params.global_windows, params.ma_ramp_band
        ).ewm(span=params.smooth_span, adjust=False).mean().clip(0.0, 1.0)
    else:
        s_gold = pd.Series(0.0, index=cal)

    if etf_adj_close is not None and "513100.SH" in etf_adj_close.columns:
        s_ndx = _multi_ma_score(
            etf_adj_close["513100.SH"].reindex(cal), params.global_windows, params.ma_ramp_band
        ).ewm(span=params.smooth_span, adjust=False).mean().clip(0.0, 1.0)
    else:
        s_ndx = pd.Series(0.0, index=cal)

    # ── 6. Composite Continuous A-Share Exposure & Human-Readable Regime Label ──
    e_trend = ((s_trend - 0.25) / 0.55).clip(0.0, 1.0) * 0.85 + 0.15
    e_odds = ((s_odds - 0.58) / 0.30).clip(0.0, 1.0) * params.odds_scale
    a_exp = (np.maximum(e_trend, e_odds) * (1.0 - (s_brake * params.brake_power).clip(0.0, 1.0))).clip(0.0, 1.0)

    labels: list[str] = []
    margin_gates: list[str] = []
    for dt in cal:
        tr = float(s_trend.loc[dt]) if pd.notna(s_trend.loc[dt]) else 0.5
        od = float(s_odds.loc[dt]) if pd.notna(s_odds.loc[dt]) else 0.5
        br = float(s_brake.loc[dt]) if pd.notna(s_brake.loc[dt]) else 0.0
        st = float(s_style.loc[dt]) if pd.notna(s_style.loc[dt]) else 0.5

        if br >= 0.30:
            labels.append("CLIMAX_BRAKE")
        elif tr >= 0.65:
            labels.append("BULL_EXPANSION")
        elif od >= 0.72 and tr < 0.35:
            labels.append("HIGH_ODDS_BOTTOM")
        elif tr < 0.30:
            labels.append("BEAR_DEFENSE")
        else:
            labels.append("SELECTIVE")

        # Constitution v2.0 Margin Gate: ONLY allowed on high-conviction stock alpha
        # inside confirmed non-climax growth/trend window!
        if br < 0.05 and tr >= 0.45 and od >= 0.40 and st >= 0.50:
            margin_gates.append("ALLOWED_STOCK_ALPHA")
        else:
            margin_gates.append("FORBIDDEN")

    return pd.DataFrame(
        {
            "regime_label": labels,
            "margin_gate": margin_gates,
            "S_trend": s_trend,
            "s_hs_trend": s_hs_trend,
            "s_cyb_trend": s_cyb_trend,
            "s_breadth": s_breadth,
            "S_odds": s_odds,
            "val_cheap": val_cheap,
            "vol_cleared": vol_cleared,
            "deep_dd": deep_dd,
            "S_brake": s_brake,
            "S_style": s_style,
            "S_gold": s_gold,
            "S_ndx": s_ndx,
            "a_share_exposure": a_exp,
            "b50_ema": b50_ema,
            "b200_ema": b200_ema,
            "alla_pe_pct": alla_pct,
            "cyb_pe_pct": cyb_pct,
            "hs300_erp": hs300_erp,
            "amt_vs_peak": amt_vs_peak,
            "tmt_vs_peak": tmt_vs_peak,
            "tmt_rel": tmt_rel,
            "cyb_dd252": cyb_dd252,
        },
        index=cal,
    )


def load_four_factor_history(
    store: DuckDBStore,
    as_of: AsOf,
    *,
    start: date,
    end: date,
    params: FourFactorParams = FourFactorParams(),
) -> pd.DataFrame:
    """Load strictly PIT DuckDB tables and compute the 4-Factor Big-Cycle history."""
    fetch_start = str(start - timedelta(days=560))
    fetch_end = str(min(end, as_of.value))

    idx_df = get_index_bars(
        as_of,
        store,
        index_codes=["000300.SH", "399006.SZ", STYLE_DIVIDEND_INDEX],
        start=fetch_start,
        end=fetch_end,
    )
    if idx_df.empty:
        return pd.DataFrame()
    idx_df = idx_df.copy()
    idx_df["trade_date"] = pd.to_datetime(idx_df["trade_date"])
    idx_close = idx_df.pivot_table(
        index="trade_date", columns="index_code", values="close", aggfunc="last"
    ).sort_index()

    ind_df = get_industry_prices(
        as_of, store, sectors=list(SW_L1_SECTOR_CODES), start=fetch_start, end=fetch_end
    )
    if not ind_df.empty:
        ind_df = ind_df.copy()
        ind_df["trade_date"] = pd.to_datetime(ind_df["trade_date"])
        ind_close = ind_df.pivot_table(
            index="trade_date", columns="sector_code", values="close", aggfunc="last"
        ).sort_index()
        ind_amt = ind_df.pivot_table(
            index="trade_date", columns="sector_code", values="amount", aggfunc="last"
        ).sort_index()
    else:
        ind_close = pd.DataFrame()
        ind_amt = pd.DataFrame()

    etf_close: Optional[pd.DataFrame] = None
    if store.table_exists("etf_bar"):
        etf_df = get_etf_bars(
            as_of,
            store,
            ts_codes=list(DUAL_CORE_A_ETFS + DUAL_CORE_GLOBAL_ETFS),
            start=fetch_start,
            end=fetch_end,
        )
        if not etf_df.empty:
            etf_df = etf_df.copy()
            etf_df["trade_date"] = pd.to_datetime(etf_df["trade_date"])
            etf_close = etf_df.pivot_table(
                index="trade_date", columns="ts_code", values="adj_close", aggfunc="last"
            ).sort_index()

    # Load full available valuation history <= as_of so expanding percentile ranks are accurate!
    alla_pe = cyb_pe = hs300_pe = None
    if store.table_exists("market_valuation_daily"):
        mv_df = get_market_valuation(
            as_of, store, index_codes=["ALL_A", "000300.SH", "399006.SZ"], end=fetch_end
        )
        if not mv_df.empty:
            mv_df = mv_df.copy()
            mv_df["trade_date"] = pd.to_datetime(mv_df["trade_date"])
            sub_a = mv_df[mv_df["index_code"] == "ALL_A"].drop_duplicates("trade_date", keep="last").set_index("trade_date")
            if not sub_a.empty:
                alla_pe = sub_a["pe_median"].where(sub_a["pe_median"].notna(), sub_a["pe_ttm"])
            sub_h = mv_df[mv_df["index_code"] == "000300.SH"].drop_duplicates("trade_date", keep="last").set_index("trade_date")
            if not sub_h.empty:
                hs300_pe = sub_h["pe_ttm"].where(sub_h["pe_ttm"].notna(), sub_h["pe_static"])
            sub_c = mv_df[mv_df["index_code"] == "399006.SZ"].drop_duplicates("trade_date", keep="last").set_index("trade_date")
            if not sub_c.empty:
                cyb_pe = sub_c["pe_ttm"]

    cn10y_s: Optional[pd.Series] = None
    if store.table_exists("macro_rate_daily"):
        r_df = get_macro_rates(as_of, store, end=fetch_end)
        if not r_df.empty:
            r_df = r_df.copy()
            r_df["trade_date"] = pd.to_datetime(r_df["trade_date"])
            cn10y_s = r_df.drop_duplicates("trade_date", keep="last").set_index("trade_date")["cn_10y"]

    full = compute_four_factor_frame(
        idx_close,
        ind_close,
        ind_amt,
        etf_adj_close=etf_close,
        alla_pe_median=alla_pe,
        cyb_pe=cyb_pe,
        hs300_pe=hs300_pe,
        cn10y=cn10y_s,
        params=params,
    )
    return full.loc[pd.Timestamp(start) : pd.Timestamp(end)]


def latest_four_factor_dashboard(
    store: DuckDBStore,
    as_of: AsOf,
    *,
    ff_params: FourFactorParams = FourFactorParams(),
) -> dict:
    """Produce the #1 daily morning dashboard: 4-Factor Big-Cycle + Dual-Core Base weights."""
    from tg.kernel.strategies.dual_core import DualCoreParams, generate_dual_core_signals
    from tg.kernel.universe import load_universe

    universe = load_universe()
    end_d = as_of.value
    hist_start = date(2016, 1, 1) if end_d >= date(2016, 1, 1) else date(end_d.year - 1, 1, 1)
    ff = load_four_factor_history(store, as_of, start=hist_start, end=end_d, params=ff_params)
    if ff.empty:
        return {"as_of": str(as_of), "status": "data_gap"}

    etf_codes = list(DUAL_CORE_A_ETFS + DUAL_CORE_GLOBAL_ETFS)
    etf_df = get_etf_bars(
        as_of, store, ts_codes=etf_codes, start=str(hist_start - timedelta(days=365)), end=str(end_d)
    )
    etf_close = pd.DataFrame(index=ff.index)
    if not etf_df.empty:
        etf_df = etf_df.copy()
        etf_df["trade_date"] = pd.to_datetime(etf_df["trade_date"])
        etf_close = etf_df.pivot_table(
            index="trade_date", columns="ts_code", values="adj_close", aggfunc="last"
        ).reindex(ff.index)

    dc_params = DualCoreParams(
        a_share_principal_cap=universe.dual_core_policy.a_share_principal_cap,
        global_anchor_cap=universe.dual_core_policy.global_anchor_cap,
        rebalance_deadband=universe.dual_core_policy.rebalance_deadband,
    )
    sig = generate_dual_core_signals(etf_close, ff, dc_params)

    dt = ff.index[-1]
    row = ff.iloc[-1]
    lw = sig.target_weights.loc[dt] if dt in sig.target_weights.index else pd.Series(dtype=float)
    amap = universe.asset_map()

    def _f(val, digits: int = 4) -> Optional[float]:
        return None if pd.isna(val) else round(float(val), digits)

    a_alloc = []
    g_alloc = []
    for code, w in lw[lw > 0.005].sort_values(ascending=False).items():
        entry = amap.get(code)
        item = {
            "ts_code": code,
            "name": entry.name if entry else code,
            "bucket": entry.bucket if entry else "",
            "weight": round(float(w), 4),
        }
        if code in DUAL_CORE_GLOBAL_ETFS:
            g_alloc.append(item)
        else:
            a_alloc.append(item)

    a_total = round(sum(x["weight"] for x in a_alloc), 4)
    g_total = round(sum(x["weight"] for x in g_alloc), 4)
    cash_total = round(max(0.0, 1.0 - a_total - g_total), 4)

    return {
        "as_of": str(as_of),
        "signal_date": str(dt.date()),
        "status": "ok",
        "regime_label": str(row["regime_label"]),
        "margin_gate": str(row["margin_gate"]),
        "factors": {
            "S_trend": _f(row["S_trend"]),
            "s_hs_trend": _f(row["s_hs_trend"]),
            "s_cyb_trend": _f(row["s_cyb_trend"]),
            "s_breadth": _f(row["s_breadth"]),
            "S_odds": _f(row["S_odds"]),
            "val_cheap": _f(row["val_cheap"]),
            "vol_cleared": _f(row["vol_cleared"]),
            "deep_dd": _f(row["deep_dd"]),
            "S_brake": _f(row["S_brake"]),
            "S_style": _f(row["S_style"]),
            "S_gold": _f(row["S_gold"]),
            "S_ndx": _f(row["S_ndx"]),
        },
        "diagnostics": {
            "b50_ema": _f(row["b50_ema"]),
            "b200_ema": _f(row["b200_ema"]),
            "alla_pe_pct": _f(row["alla_pe_pct"]),
            "cyb_pe_pct": _f(row["cyb_pe_pct"]),
            "hs300_erp_pct": _f(row["hs300_erp"], 2),
            "amt_vs_peak": _f(row["amt_vs_peak"]),
            "tmt_vs_peak": _f(row["tmt_vs_peak"]),
            "tmt_rel_crowding": _f(row["tmt_rel"], 2),
            "cyb_dd252": _f(row["cyb_dd252"]),
        },
        "policy": {
            "a_share_principal_cap": dc_params.a_share_principal_cap,
            "global_anchor_cap": dc_params.global_anchor_cap,
            "rebalance_deadband": dc_params.rebalance_deadband,
            "broad_etf_margin": False,
        },
        "dual_core_allocation": {
            "a_share_engine_exposure": _f(row["a_share_exposure"]),
            "a_share_total": a_total,
            "a_share_sleeves": a_alloc,
            "global_anchor_total": g_total,
            "global_anchor_sleeves": g_alloc,
            "cash": cash_total,
        },
    }
