"""Market regime handler tests."""

from __future__ import annotations

from datetime import date

from tg.agents.desks.trend.market_regime import classify_regime, run
from tg.kernel.asof import AsOf


def test_classify_risk_on_trend():
    regime, confidence = classify_regime(
        above200=0.75, above50=0.75, slope_pos=0.75, breadth=0.70, vol_pct=0.40
    )
    assert regime == "risk_on_trend"
    assert confidence == "high"


def test_classify_risk_off_takes_priority_over_high_vol():
    regime, _ = classify_regime(
        above200=0.0, above50=0.0, slope_pos=0.0, breadth=0.22, vol_pct=0.90
    )
    assert regime == "risk_off"


def test_classify_high_vol():
    regime, _ = classify_regime(
        above200=0.6, above50=0.6, slope_pos=0.5, breadth=0.5, vol_pct=0.90
    )
    assert regime == "high_vol"


def test_classify_transition():
    regime, confidence = classify_regime(
        above200=0.45, above50=0.45, slope_pos=0.4, breadth=0.45, vol_pct=0.5
    )
    assert regime == "transition"
    assert confidence == "low"


def test_run_returns_data_gap_on_empty_store(store):
    payload = run(store, AsOf(date(2026, 12, 10)))
    assert payload["status"] == "data_gap"
    assert payload["regime"] == "transition"
