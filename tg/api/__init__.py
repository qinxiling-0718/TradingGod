"""Public typed data API."""

from tg.api.consensus import get_consensus
from tg.api.evidence import get_evidence
from tg.api.fundamentals import get_fundamentals
from tg.api.industry import get_industry_prices, get_industry_valuation
from tg.api.market import (
    get_adj_factors,
    get_equity_bars,
    get_equity_bars_adjusted,
    get_equity_valuation,
    get_etf_bars,
    get_etf_share_daily,
    get_index_bars,
    get_macro_rates,
    get_margin_daily,
    get_market_valuation,
    get_trading_calendar,
)

__all__ = [
    "get_adj_factors",
    "get_consensus",
    "get_equity_bars",
    "get_equity_bars_adjusted",
    "get_equity_valuation",
    "get_etf_bars",
    "get_etf_share_daily",
    "get_evidence",
    "get_fundamentals",
    "get_index_bars",
    "get_industry_prices",
    "get_industry_valuation",
    "get_macro_rates",
    "get_margin_daily",
    "get_market_valuation",
    "get_trading_calendar",
]
