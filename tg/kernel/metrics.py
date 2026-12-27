"""Performance metrics for weekly strategies."""

from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_WEEKS = 52


def annualized_return(returns: pd.Series, periods: int = TRADING_WEEKS) -> float:
    clean = returns.dropna()
    if clean.empty:
        return 0.0
    growth = float((1.0 + clean).prod())
    return growth ** (periods / len(clean)) - 1.0


def annualized_volatility(returns: pd.Series, periods: int = TRADING_WEEKS) -> float:
    clean = returns.dropna()
    if len(clean) < 2:
        return 0.0
    return float(clean.std(ddof=1) * np.sqrt(periods))


def sharpe_ratio(returns: pd.Series, periods: int = TRADING_WEEKS) -> float:
    vol = annualized_volatility(returns, periods)
    if vol <= 0:
        return 0.0
    return float(annualized_return(returns, periods) / vol)


def max_drawdown(returns: pd.Series) -> float:
    clean = returns.dropna()
    if clean.empty:
        return 0.0
    nav = (1.0 + clean).cumprod()
    peak = nav.cummax()
    drawdown = nav / peak - 1.0
    return float(drawdown.min())


def hit_rate(returns: pd.Series) -> float:
    clean = returns.dropna()
    if clean.empty:
        return 0.0
    return float((clean > 0).mean())


def annualized_turnover(turnover: pd.Series, periods: int = TRADING_WEEKS) -> float:
    clean = turnover.dropna()
    if clean.empty:
        return 0.0
    return float(clean.mean() * periods)


def mean_rank_ic(scores: pd.DataFrame, forward_returns: pd.DataFrame) -> float:
    """Average cross-sectional Spearman IC between scores and next-week returns."""
    common_dates = scores.index.intersection(forward_returns.index)
    values: list[float] = []
    for dt in common_dates:
        left = scores.loc[dt].dropna()
        right = forward_returns.loc[dt].dropna()
        common = left.index.intersection(right.index)
        if len(common) < 3:
            continue
        corr = left.loc[common].corr(right.loc[common], method="spearman")
        if pd.notna(corr):
            values.append(float(corr))
    return float(np.mean(values)) if values else 0.0


def summarize(
    returns: pd.Series,
    benchmark: pd.Series,
    turnover: pd.Series,
    ic: float = 0.0,
) -> dict:
    clean = returns.dropna()
    bench = benchmark.reindex(clean.index).dropna()
    excess = clean - bench
    return {
        "weeks": int(len(clean)),
        "total_return": float((1.0 + clean).prod() - 1.0) if len(clean) else 0.0,
        "annualized_return": annualized_return(clean),
        "annualized_volatility": annualized_volatility(clean),
        "sharpe": sharpe_ratio(clean),
        "max_drawdown": max_drawdown(clean),
        "hit_rate": hit_rate(clean),
        "annualized_turnover": annualized_turnover(turnover),
        "annualized_excess": annualized_return(excess),
        "rank_ic": float(ic),
    }


def regime_buckets(
    strategy_returns: pd.Series,
    benchmark_returns: pd.Series,
) -> dict[str, dict]:
    """Split weeks into bull/bear and high/low volatility buckets."""
    common = strategy_returns.index.intersection(benchmark_returns.index)
    strategy = strategy_returns.loc[common]
    benchmark = benchmark_returns.loc[common]
    trailing = (1.0 + benchmark).rolling(12).apply(np.prod, raw=True) - 1.0
    vol = benchmark.rolling(12).std()
    vol_cut = vol.median()

    masks = {
        "bull": trailing > 0,
        "bear": trailing <= 0,
        "high_vol": vol > vol_cut,
        "low_vol": vol <= vol_cut,
    }
    result: dict[str, dict] = {}
    for name, mask in masks.items():
        sample = strategy[mask.fillna(False)]
        result[name] = {
            "weeks": int(len(sample)),
            "annualized_return": annualized_return(sample),
            "sharpe": sharpe_ratio(sample),
        }
    return result
