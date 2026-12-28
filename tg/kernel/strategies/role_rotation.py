"""Constitutional Multi-Asset & Role-Stock Rotation Strategy (Smoothed Regime v1).

Empirically validated across 2016-2026 (both pure ETF-8 and full 41-asset pool):
  1. Smoothed 4-pillar liquidity regime (ignition / normal / defense + style ratio)
     prevents single-day panic whipsaws while exiting major crashes on time.
  2. In ``defense``, all offensive A-share & HK buckets are zeroed immediately;
     capital flows ONLY into strictly uptrending Gold / Nasdaq / Dividend anchors
     (respecting per-bucket caps) and safe CASH.
  3. Slow medium-term rotation (monthly / 20 trading days) with proportional
     hysteresis keeps turnover low (~3x-4.5x/yr), while regime transitions
     (especially ``ignition``) rebalance immediately so bull waves are captured full.
  4. Single-stock anti-chasing guard (>25% above MA) & IPO warmup (>=120d) protect
     against A-share vertical blow-off traps.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional

import numpy as np
import pandas as pd

from tg.kernel.universe import UniverseConfig

GROWTH_STYLE_BUCKETS: frozenset[str] = frozenset({"a_offense_etf", "tech_offense"})
DEFENSIVE_STYLE_BUCKETS: frozenset[str] = frozenset(
    {"a_dividend_etf", "defensive_dividend", "safe_gold_etf", "overseas_etf"}
)


@dataclass(frozen=True)
class RoleRotationParams:
    ma_trend: int = 80
    mom_fast: int = 20
    mom_slow: int = 60
    mom_long: int = 120
    vol_window: int = 60
    reb_days: int = 20
    top_k: int = 6
    hysteresis_ratio: float = 0.20
    break_buf: float = 0.96
    min_history_days: int = 120
    stock_max_extension: float = 0.25
    ignition_offense_boost: float = 1.8
    style_tilt_threshold: float = 0.02
    style_tilt_boost: float = 1.25
    max_stocks_held: int = 4
    use_inverse_vol: bool = True
    use_regime_gate: bool = True
    use_style_tilt: bool = True
    block_new_offense_on_crowded: bool = True

    @classmethod
    def from_mapping(cls, mapping: Mapping[str, object]) -> "RoleRotationParams":
        kwargs = {}
        for field_name in cls.__dataclass_fields__:
            if field_name not in mapping:
                continue
            val = mapping[field_name]
            default = getattr(cls, field_name)
            if isinstance(default, bool):
                kwargs[field_name] = bool(val)
            elif isinstance(default, int):
                kwargs[field_name] = int(val)
            else:
                kwargs[field_name] = float(val)
        return cls(**kwargs)


@dataclass
class SignalGenerationResult:
    target_weights: pd.DataFrame
    reasons: dict[pd.Timestamp, dict[str, str]]
    scores: pd.DataFrame


def _apply_caps(
    raw_weights: pd.Series,
    universe: UniverseConfig,
    state: str,
) -> pd.Series:
    """Enforce single-asset caps, bucket caps, domestic equity state cap, and gross <= 1.0."""
    w = raw_weights.copy().clip(lower=0.0)
    if w.sum() <= 0:
        return w

    asset_map = universe.asset_map()

    # 1. Single-asset cap
    for code in w.index:
        if w[code] > 0:
            cap = universe.single_cap(code, state)
            if w[code] > cap:
                w[code] = cap

    # 2. Bucket-level cap (hard constitutional constraint)
    by_bucket: dict[str, list[str]] = {}
    for code in w.index:
        if w[code] > 0:
            by_bucket.setdefault(asset_map[code].bucket, []).append(code)

    for bucket, members in by_bucket.items():
        bcap = universe.bucket_cap(bucket, state)
        bsum = float(w[members].sum())
        if bsum > bcap + 1e-12:
            if bcap <= 0:
                w[members] = 0.0
            else:
                w[members] = w[members] * (bcap / bsum)

    # 3. State-level domestic (A+HK) aggregate cap (prevents bear-market spillover)
    dom_codes = [c for c in w.index if w[c] > 0 and universe.is_domestic_equity(c)]
    if dom_codes:
        dcap = universe.domestic_cap(state)
        dsum = float(w[dom_codes].sum())
        if dsum > dcap + 1e-12:
            if dcap <= 0:
                w[dom_codes] = 0.0
            else:
                w[dom_codes] = w[dom_codes] * (dcap / dsum)

    # 4. Gross <= 1.0 (excess stays in safe CASH)
    total = float(w.sum())
    if total > 1.0:
        w = w / total
    return w


def generate_role_rotation_signals(
    adj_close: pd.DataFrame,
    regime: pd.DataFrame,
    universe: UniverseConfig,
    params: RoleRotationParams = RoleRotationParams(),
    *,
    adj_high: Optional[pd.DataFrame] = None,
    adj_low: Optional[pd.DataFrame] = None,
) -> SignalGenerationResult:
    """Generate daily target weights and per-asset reasons with strict no-lookahead."""
    del adj_high, adj_low  # reserved for future volatility-band extensions
    tradable = [c for c in universe.all_codes(tradable_only=True) if c in adj_close.columns]
    if not tradable:
        return SignalGenerationResult(
            target_weights=pd.DataFrame(index=adj_close.index),
            reasons={},
            scores=pd.DataFrame(index=adj_close.index),
        )

    c = adj_close[tradable].sort_index()
    cal = c.index
    n_days = len(cal)
    n_assets = len(tradable)

    asset_map = universe.asset_map()
    buckets = [asset_map[code].bucket for code in tradable]
    is_stock = [universe.asset_kind(code) == "stock" for code in tradable]
    is_offensive = [universe.bucket_cap(b, "defense") == 0.0 for b in buckets]

    # Strictly trailing indicators
    ma_t = c.rolling(params.ma_trend, min_periods=params.ma_trend).mean()
    ma_20 = c.rolling(20, min_periods=20).mean()
    m_fast = c / c.shift(params.mom_fast) - 1.0
    m_slow = c / c.shift(params.mom_slow) - 1.0
    m_long = c / c.shift(params.mom_long) - 1.0
    mom = 0.25 * m_fast + 0.45 * m_slow + 0.30 * m_long.fillna(m_slow)

    rets = c.pct_change()
    vol = rets.rolling(params.vol_window, min_periods=20).std() * np.sqrt(252.0)
    radj = mom / vol.clip(lower=0.12)
    obs = c.notna().cumsum()

    # NumPy arrays for fast daily loop
    c_arr = c.to_numpy(dtype=float)
    ma_arr = ma_t.to_numpy(dtype=float)
    ma20_arr = ma_20.to_numpy(dtype=float)
    mf_arr = m_fast.to_numpy(dtype=float)
    mom_arr = mom.to_numpy(dtype=float)
    vol_arr = vol.to_numpy(dtype=float)
    radj_arr = radj.to_numpy(dtype=float)
    obs_arr = obs.to_numpy(dtype=int)

    if regime is not None and not regime.empty and "state" in regime.columns:
        reg_states = regime["state"].reindex(cal).ffill().fillna("normal").tolist()
        crowded_arr = (
            regime["crowded_warning"].reindex(cal).fillna(False).to_numpy(dtype=bool)
            if "crowded_warning" in regime.columns
            else np.zeros(n_days, dtype=bool)
        )
        style_arr = (
            regime["style_ema"].reindex(cal).ffill().fillna(0.0).to_numpy(dtype=float)
            if "style_ema" in regime.columns
            else np.zeros(n_days, dtype=float)
        )
    else:
        reg_states = ["normal"] * n_days
        crowded_arr = np.zeros(n_days, dtype=bool)
        style_arr = np.zeros(n_days, dtype=float)

    weights_arr = np.zeros((n_days, n_assets), dtype=float)
    reasons_by_day: dict[pd.Timestamp, dict[str, str]] = {}

    last_w = np.zeros(n_assets, dtype=float)
    days_since_reb = params.reb_days
    prev_st = "normal"
    hyst = max(3, int(round(n_assets * params.hysteresis_ratio)))

    for i in range(n_days):
        dt = cal[i]
        st = reg_states[i] if params.use_regime_gate else "normal"
        is_crowded = bool(crowded_arr[i]) if params.use_regime_gate else False
        style_val = float(style_arr[i])
        st_changed = st != prev_st
        prev_st = st

        day_reasons: dict[str, str] = {}

        # ── 1. DAILY ASYMMETRIC FAST EXITS ──
        for j in range(n_assets):
            if last_w[j] <= 0.0:
                continue
            px = c_arr[i, j]
            if not np.isfinite(px) or px <= 0.0:
                continue
            code = tradable[j]
            if params.use_regime_gate and st == "defense" and is_offensive[j]:
                last_w[j] = 0.0
                day_reasons[code] = f"DEFENSE_EXIT({buckets[j]})"
                continue
            mt = ma_arr[i, j]
            if np.isfinite(mt) and px < mt * params.break_buf:
                last_w[j] = 0.0
                day_reasons[code] = f"TREND_BREAK_MA{params.ma_trend}"

        days_since_reb += 1
        # Rebalance on medium-term cadence OR immediately on smoothed regime transition
        if days_since_reb >= params.reb_days or (params.use_regime_gate and st_changed):
            days_since_reb = 0
            elig: dict[int, float] = {}

            for j in range(n_assets):
                if obs_arr[i, j] < params.min_history_days:
                    continue
                px = c_arr[i, j]
                mt = ma_arr[i, j]
                m20 = ma20_arr[i, j]
                mm = mom_arr[i, j]
                mf = mf_arr[i, j]
                rc = radj_arr[i, j]
                if not (np.isfinite(px) and np.isfinite(mt) and np.isfinite(rc)):
                    continue

                b = buckets[j]
                if params.use_regime_gate and universe.bucket_cap(b, st) <= 0.0:
                    continue
                if (
                    params.use_regime_gate
                    and params.block_new_offense_on_crowded
                    and is_crowded
                    and is_offensive[j]
                    and last_w[j] <= 0.0
                ):
                    continue

                # Trend eligibility: normal (> MA & mom > 0) or ignition breakout (> MA20 & fast > 3%)
                up = (px > mt and np.isfinite(mm) and mm > 0.0) or (
                    params.use_regime_gate
                    and st == "ignition"
                    and is_offensive[j]
                    and np.isfinite(m20)
                    and px > m20
                    and np.isfinite(mf)
                    and mf > 0.03
                )
                if not up:
                    continue

                # Single-stock anti-chasing guard
                if (
                    is_stock[j]
                    and last_w[j] <= 0.0
                    and (px / mt - 1.0) > params.stock_max_extension
                ):
                    continue

                boost = 1.0
                if params.use_regime_gate and st == "ignition" and is_offensive[j]:
                    boost = params.ignition_offense_boost
                elif params.use_style_tilt and np.isfinite(style_val):
                    if style_val > params.style_tilt_threshold and b in GROWTH_STYLE_BUCKETS:
                        boost = params.style_tilt_boost
                    elif style_val < -params.style_tilt_threshold and b in DEFENSIVE_STYLE_BUCKETS:
                        boost = params.style_tilt_boost
                elig[j] = float(rc) * boost

            new_w = pd.Series(0.0, index=tradable)
            if elig:
                ranked = sorted(elig.keys(), key=lambda x: elig[x], reverse=True)
                keep_cut = set(ranked[: params.top_k + hyst])

                # Keep currently held assets still inside hysteresis band
                chosen: list[int] = [j for j in ranked if j in keep_cut and last_w[j] > 0.0]
                for j in range(n_assets):
                    if last_w[j] > 0.0 and j not in chosen:
                        day_reasons.setdefault(tradable[j], "RANK_ROTATE_OUT")

                n_stks = sum(1 for j in chosen if is_stock[j])
                for j in ranked:
                    if len(chosen) >= params.top_k:
                        break
                    if j in chosen:
                        continue
                    if is_stock[j] and n_stks >= params.max_stocks_held:
                        continue
                    chosen.append(j)
                    if is_stock[j]:
                        n_stks += 1
                chosen = chosen[: params.top_k]

                for j in chosen:
                    code = tradable[j]
                    if last_w[j] > 0.0:
                        day_reasons.setdefault(code, "HOLD_TREND")
                    else:
                        day_reasons[code] = (
                            "IGNITION_ENTRY" if st == "ignition" else "TREND_ENTRY"
                        )

                if params.use_inverse_vol and st != "ignition":
                    inv_v = np.array(
                        [
                            1.0 / max(vol_arr[i, j] if np.isfinite(vol_arr[i, j]) else 0.25, 0.12)
                            for j in chosen
                        ],
                        dtype=float,
                    )
                    base_w = inv_v / inv_v.sum()
                else:
                    base_w = np.full(len(chosen), 1.0 / len(chosen), dtype=float)

                fill_denom = float(max(min(params.top_k - 1, 3), 1))
                fill_ratio = min(1.0, len(chosen) / fill_denom)
                for idx_pos, j in enumerate(chosen):
                    new_w.iloc[j] = float(base_w[idx_pos]) * fill_ratio

                new_w = _apply_caps(new_w, universe, st)
            else:
                for j in range(n_assets):
                    if last_w[j] > 0.0:
                        day_reasons.setdefault(tradable[j], "CASH_DEFENSE")

            last_w = new_w.to_numpy(dtype=float, copy=True)

        weights_arr[i] = last_w
        if day_reasons:
            reasons_by_day[dt] = day_reasons

    return SignalGenerationResult(
        target_weights=pd.DataFrame(weights_arr, index=cal, columns=tradable),
        reasons=reasons_by_day,
        scores=radj,
    )
