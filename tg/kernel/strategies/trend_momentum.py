"""Parameterized 12-1 cross-sectional momentum template.

This is the only baseline strategy code in the kernel. Evolution may change
the parameters in ``params.json`` but not this file.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import pandas as pd


@dataclass(frozen=True)
class TrendMomentumParams:
    lookback_weeks: int = 12
    skip_weeks: int = 1
    top_n: int = 5
    cost_bps: float = 15.0

    @classmethod
    def from_mapping(cls, params: Mapping[str, object]) -> "TrendMomentumParams":
        return cls(
            lookback_weeks=int(params.get("lookback_weeks", 12)),
            skip_weeks=int(params.get("skip_weeks", 1)),
            top_n=int(params.get("top_n", 5)),
            cost_bps=float(params.get("cost_bps", 15.0)),
        )


def compute_momentum(
    weekly_close: pd.DataFrame,
    params: TrendMomentumParams,
) -> pd.DataFrame:
    """12-1 style momentum: skip the most recent N weeks."""
    return (
        weekly_close.shift(params.skip_weeks)
        / weekly_close.shift(params.lookback_weeks)
        - 1.0
    )


def compute_weights(
    momentum: pd.DataFrame,
    params: TrendMomentumParams,
) -> pd.DataFrame:
    """Equal-weight the top N sectors each week; cash if none qualify."""
    weights = pd.DataFrame(0.0, index=momentum.index, columns=momentum.columns)
    for dt, row in momentum.iterrows():
        valid = row.dropna()
        if valid.empty:
            continue
        selected = valid.nlargest(params.top_n).index
        if len(selected) == 0:
            continue
        weights.loc[dt, selected] = 1.0 / len(selected)
    return weights


def compute_turnover(weights: pd.DataFrame) -> pd.Series:
    """One-way turnover; first week is treated as a full entry."""
    delta = weights.fillna(0.0) - weights.shift(1).fillna(0.0)
    turnover = delta.abs().sum(axis=1) / 2.0
    if not turnover.empty:
        turnover.iloc[0] = weights.iloc[0].abs().sum()
    return turnover
