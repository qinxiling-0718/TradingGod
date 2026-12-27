"""No-lookahead tests for the momentum template."""

from __future__ import annotations

import numpy as np
import pandas as pd

from tg.kernel.strategies.trend_momentum import (
    TrendMomentumParams,
    compute_momentum,
    compute_weights,
)


def test_future_prices_do_not_change_past_weights():
    dates = pd.date_range("2024-01-05", periods=40, freq="W-FRI")
    close = pd.DataFrame(
        {
            "A": np.linspace(100.0, 200.0, len(dates)),
            "B": np.linspace(120.0, 180.0, len(dates)),
            "C": np.linspace(90.0, 210.0, len(dates)),
        },
        index=dates,
    )
    params = TrendMomentumParams(lookback_weeks=8, skip_weeks=1, top_n=2)

    first_momentum = compute_momentum(close, params)
    first_weights = compute_weights(first_momentum, params)

    mutated = close.copy()
    cut = dates[30]
    mutated.loc[mutated.index > cut, "A"] *= 5.0
    mutated.loc[mutated.index > cut, "C"] *= 3.0

    second_weights = compute_weights(compute_momentum(mutated, params), params)

    pd.testing.assert_frame_equal(
        first_weights.loc[:cut], second_weights.loc[:cut]
    )


def test_signal_is_lagged_one_week():
    dates = pd.date_range("2024-01-05", periods=20, freq="W-FRI")
    close = pd.DataFrame(
        {"A": np.arange(100.0, 120.0), "B": np.arange(110.0, 130.0)},
        index=dates,
    )
    params = TrendMomentumParams(lookback_weeks=4, skip_weeks=1, top_n=1)
    weights = compute_weights(compute_momentum(close, params), params)

    # The first valid weight cannot earn the same week's return.
    first_valid = weights.ne(0).any(axis=1).idxmax()
    assert weights.shift(1).loc[first_valid].fillna(0).abs().sum() == 0
    assert weights.loc[first_valid].abs().sum() > 0
