"""Reusable China macro indicator fetcher (decoupled from methodology).

Cleanly extracted from legacy AKShareAdapter so macro liquidity series
(M1/M2, social financing, PMI, CPI, PPI) remain available as generic data
infrastructure without importing legacy/.
"""

from __future__ import annotations

from typing import Iterable

import pandas as pd

MACRO_INDICATORS: dict[str, str] = {
    "pmi_manufacturing": "macro_china_pmi",
    "pmi_non_manufacturing": "macro_china_non_man_pmi",
    "cpi": "macro_china_cpi_monthly",
    "ppi": "macro_china_ppi",
    "social_financing": "macro_china_shrzgm",
    "money_supply_m2": "macro_china_money_supply",
    "industrial_value_added": "macro_china_industrial_production",
    "fixed_asset_investment": "macro_china_fixed_asset_investment",
    "total_retail_sales": "macro_china_consumer_goods_retail",
    "industrial_profit": "macro_china_industrial_profit",
}


def fetch_macro_indicator(name: str) -> pd.DataFrame:
    """Fetch a single China macro indicator DataFrame via AKShare."""
    import akshare as ak

    if name not in MACRO_INDICATORS:
        raise ValueError(
            f"Unknown macro indicator '{name}'. Available: {', '.join(sorted(MACRO_INDICATORS))}"
        )
    func = getattr(ak, MACRO_INDICATORS[name])
    df = func()
    return df if isinstance(df, pd.DataFrame) else pd.DataFrame()


def fetch_macro_bundle(
    indicators: Iterable[str] | None = None,
) -> dict[str, pd.DataFrame]:
    """Fetch multiple macro indicators, isolating individual network failures."""
    selected = list(indicators) if indicators is not None else list(MACRO_INDICATORS)
    results: dict[str, pd.DataFrame] = {}
    for name in selected:
        try:
            results[name] = fetch_macro_indicator(name)
        except Exception as exc:  # noqa: BLE001
            print(f"  [macro] {name} failed: {str(exc)[:100]}")
            results[name] = pd.DataFrame()
    return results
