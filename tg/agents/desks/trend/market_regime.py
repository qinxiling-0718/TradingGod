"""Trend desk market regime handler.

Computes a transparent regime vector from index trend, breadth, volatility and
volume. It advises position caps; it does not select stocks or place trades.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from tg.api.industry import get_industry_prices
from tg.api.market import get_equity_bars, get_index_bars
from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore

INDEX_CODES = ("000300.SH", "000905.SH", "000852.SH", "399006.SZ")

POSITION_CAPS = {
    "risk_on_trend": 1.0,
    "risk_on_range": 0.7,
    "transition": 0.5,
    "high_vol": 0.4,
    "risk_off": 0.2,
}


def _index_features(frame: pd.DataFrame) -> dict | None:
    frame = frame.sort_values("trade_date")
    close = pd.to_numeric(frame["close"], errors="coerce").dropna()
    if len(close) < 200:
        return None
    ma50 = close.rolling(50).mean()
    ma200 = close.rolling(200).mean()
    returns = close.pct_change()
    vol20 = returns.rolling(20).std() * (252 ** 0.5)
    vol_window = vol20.tail(252).dropna()
    vol_pct = float(vol_window.rank(pct=True).iloc[-1]) if not vol_window.empty else None
    high252 = close.rolling(252, min_periods=120).max()
    drawdown = float(close.iloc[-1] / high252.iloc[-1] - 1.0) if high252.iloc[-1] else 0.0
    volume = pd.to_numeric(frame["volume"], errors="coerce")
    volume_ma = volume.rolling(20).mean()
    volume_ratio = (
        float(volume.iloc[-1] / volume_ma.iloc[-1])
        if volume_ma.iloc[-1] and not pd.isna(volume_ma.iloc[-1])
        else None
    )
    return {
        "close": float(close.iloc[-1]),
        "above50": bool(close.iloc[-1] > ma50.iloc[-1]),
        "above200": bool(close.iloc[-1] > ma200.iloc[-1]),
        "slope_up": bool(ma50.iloc[-1] > ma50.iloc[-6]),
        "vol_pct": vol_pct,
        "drawdown": drawdown,
        "volume_ratio": volume_ratio,
    }


def _breadth(frame: pd.DataFrame, code_column: str) -> float | None:
    if frame.empty:
        return None
    frame = frame.copy()
    frame["trade_date"] = pd.to_datetime(frame["trade_date"])
    pivot = frame.pivot_table(
        index="trade_date", columns=code_column, values="close", aggfunc="last"
    )
    if pivot.empty or len(pivot) < 50:
        return None
    above = (pivot > pivot.rolling(50).mean()).iloc[-1].dropna()
    return float(above.mean()) if not above.empty else None


def classify_regime(
    *,
    above200: float,
    above50: float,
    slope_pos: float,
    breadth: float,
    vol_pct: float | None,
) -> tuple[str, str]:
    """Return (regime, confidence). Pure function for testing."""
    if above200 <= 0.4 and breadth <= 0.3:
        return "risk_off", "high"
    if vol_pct is not None and vol_pct >= 0.8:
        return "high_vol", "high" if breadth < 0.5 else "medium"
    if above200 >= 0.6 and breadth >= 0.6 and slope_pos >= 0.5:
        return "risk_on_trend", "high"
    if above200 >= 0.5 and breadth >= 0.4:
        return "risk_on_range", "medium"
    return "transition", "low"


def _invalidation(regime: str) -> list[str]:
    if regime == "risk_off":
        return [
            "沪深300 重新站上 200 日均线",
            "广度回升至 50% 以上",
            "20 日波动率分位回落至 50% 以下",
        ]
    if regime == "high_vol":
        return [
            "20 日波动率分位回落至 50% 以下",
            "指数与广度重新同向",
        ]
    if regime == "risk_on_trend":
        return [
            "沪深300 收盘跌破 200 日均线",
            "全市场/行业广度跌破 30%",
            "20 日波动率分位升破 80%",
        ]
    if regime == "risk_on_range":
        return [
            "广度跌破 40%",
            "指数跌破 50 日均线",
        ]
    return [
        "趋势与广度重新同向",
        "波动率分位回到 20%-80% 区间",
    ]


def _versions(store: DuckDBStore, datasets: tuple[str, ...]) -> dict:
    if not store.table_exists("dataset_catalog"):
        return {}
    df = store.query("SELECT dataset, max(version) AS version FROM dataset_catalog GROUP BY 1")
    mapping = {str(row["dataset"]): int(row["version"]) for row in df.to_dict("records")}
    return {name: mapping[name] for name in datasets if name in mapping}


def run(store: DuckDBStore, as_of: AsOf) -> dict:
    start = as_of.value - timedelta(days=420)
    indexes = get_index_bars(
        as_of,
        store,
        index_codes=list(INDEX_CODES),
        start=str(start),
        end=str(as_of.value),
    )
    if indexes.empty:
        return {
            "as_of": str(as_of),
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "status": "data_gap",
            "regime": "transition",
            "confidence": "low",
            "horizon": "weeks",
            "pillars": {},
            "evidence": ["index_daily_bar is empty or missing"],
            "position_cap_suggestion": POSITION_CAPS["transition"],
            "invalidation": [],
            "data_versions": _versions(store, ("index_daily_bar", "industry_price_daily")),
            "notes": ["run `tg data ingest --dataset index_daily_bar` first"],
        }

    features: dict[str, dict] = {}
    for code in INDEX_CODES:
        subset = indexes[indexes["index_code"] == code]
        item = _index_features(subset)
        if item:
            features[code] = item
    if not features:
        return {
            "as_of": str(as_of),
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "status": "data_gap",
            "regime": "transition",
            "confidence": "low",
            "horizon": "weeks",
            "pillars": {},
            "evidence": ["insufficient index history (need 200 trading days)"],
            "position_cap_suggestion": POSITION_CAPS["transition"],
            "invalidation": [],
            "data_versions": _versions(store, ("index_daily_bar", "industry_price_daily")),
            "notes": ["extend index history before running regime analysis"],
        }

    above200 = sum(1 for item in features.values() if item["above200"]) / len(features)
    above50 = sum(1 for item in features.values() if item["above50"]) / len(features)
    slope_pos = sum(1 for item in features.values() if item["slope_up"]) / len(features)
    vol_values = [item["vol_pct"] for item in features.values() if item["vol_pct"] is not None]
    vol_pct = sum(vol_values) / len(vol_values) if vol_values else None
    drawdown = min(item["drawdown"] for item in features.values())
    volume_ratios = [
        item["volume_ratio"] for item in features.values() if item["volume_ratio"] is not None
    ]
    volume_ratio = sum(volume_ratios) / len(volume_ratios) if volume_ratios else None

    industries = get_industry_prices(
        as_of, store, start=str(start), end=str(as_of.value)
    )
    industry_breadth = _breadth(industries, "sector_code")

    stocks = get_equity_bars(
        as_of,
        store,
        freq="1d",
        start=str(start),
        end=str(as_of.value),
    )
    stock_breadth = _breadth(stocks, "ts_code")

    breadth_values = [value for value in (industry_breadth, stock_breadth) if value is not None]
    breadth = sum(breadth_values) / len(breadth_values) if breadth_values else above50

    regime, confidence = classify_regime(
        above200=above200,
        above50=above50,
        slope_pos=slope_pos,
        breadth=breadth,
        vol_pct=vol_pct,
    )

    evidence = [
        f"indices above 200DMA: {above200:.0%}",
        f"indices above 50DMA: {above50:.0%}",
        f"50DMA rising: {slope_pos:.0%}",
        f"breadth above 50DMA: {breadth:.0%}",
        f"worst drawdown from 252D high: {drawdown:.1%}",
    ]
    if vol_pct is not None:
        evidence.append(f"20D realized vol percentile: {vol_pct:.0%}")
    if volume_ratio is not None:
        evidence.append(f"volume vs 20D average: {volume_ratio:.2f}x")

    invalidation = _invalidation(regime)

    return {
        "as_of": str(as_of),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "status": "ok",
        "regime": regime,
        "confidence": confidence,
        "horizon": "weeks",
        "pillars": {
            "trend": {
                "above200": round(above200, 3),
                "above50": round(above50, 3),
                "slope_pos": round(slope_pos, 3),
            },
            "breadth": {
                "industry": None if industry_breadth is None else round(industry_breadth, 3),
                "stock": None if stock_breadth is None else round(stock_breadth, 3),
                "combined": round(breadth, 3),
            },
            "volatility": {
                "vol_percentile": None if vol_pct is None else round(vol_pct, 3),
                "worst_drawdown": round(drawdown, 3),
            },
            "liquidity": {
                "volume_ratio": None if volume_ratio is None else round(volume_ratio, 3)
            },
        },
        "evidence": evidence,
        "position_cap_suggestion": POSITION_CAPS[regime],
        "invalidation": invalidation,
        "data_versions": _versions(
            store, ("index_daily_bar", "industry_price_daily", "equity_bar")
        ),
        "notes": [
            "position_cap_suggestion is relative to the desk risk budget, not a target weight"
        ],
    }
