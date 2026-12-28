"""Constitution v2.0 Zero-Bias Dual-Core Compounding Base Strategy.

Drives two strictly separated sleeves using the 4-Factor Continuous Big-Cycle Dashboard:
  1. A-Share Big-Cycle Sleeve (capped at ``a_share_principal_cap = 0.70``):
       - Exposure driven smoothly by ``max(trend_ramp, odds_floor) * (1 - climax_brake)``
       - Style allocation smoothly blends Growth (ChiNext + STAR50 + HS300) vs
         Defensive Dividend (Dividend ETF + HS300) using ``S_style``
  2. Global Safe Anchor Sleeve (Gold 518880 + Nasdaq 513100, capped at ``global_anchor_cap = 0.75``):
       - Dynamically absorbs idle A-share cash when Gold / Nasdaq multi-horizon trends are positive
       - Automatically returns to CASH when trends weaken; never borrows margin
  3. HK Tech / KWEB (513180 / 513050) are explicitly excluded from independent Dual-Core slots.
  4. Portfolio-level turnover deadband (default 6% L1/2 drift) eliminates noise trading
     (~2.5-3.0x/yr) while immediately executing emergency climax-brake de-risking.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np
import pandas as pd

from tg.kernel.regime import DUAL_CORE_A_ETFS, DUAL_CORE_GLOBAL_ETFS
from tg.kernel.strategies.role_rotation import SignalGenerationResult

DUAL_CORE_COLS: tuple[str, ...] = DUAL_CORE_A_ETFS + DUAL_CORE_GLOBAL_ETFS


@dataclass(frozen=True)
class DualCoreParams:
    a_share_principal_cap: float = 0.70
    global_anchor_cap: float = 0.75
    rebalance_deadband: float = 0.06
    dividend_bear_threshold: float = 0.30
    global_conv_lo: float = 0.35
    global_conv_hi: float = 0.75
    single_global_max: float = 0.45
    vol_target: float = 0.0  # optional portfolio vol target (0.0 = off, e.g. 0.14 = 14%)

    @classmethod
    def from_mapping(cls, mapping: Mapping[str, object]) -> "DualCoreParams":
        kwargs = {}
        for field_name in cls.__dataclass_fields__:
            if field_name not in mapping:
                continue
            kwargs[field_name] = float(mapping[field_name])
        return cls(**kwargs)


def generate_dual_core_signals(
    etf_adj_close: pd.DataFrame,
    four_factor: pd.DataFrame,
    params: DualCoreParams = DualCoreParams(),
) -> SignalGenerationResult:
    """Generate daily strictly-PIT target weights for the zero-bias Dual-Core ETF base."""
    cal = four_factor.index.sort_values()
    if cal.empty:
        return SignalGenerationResult(
            target_weights=pd.DataFrame(columns=list(DUAL_CORE_COLS)),
            reasons={},
            scores=pd.DataFrame(),
        )

    ec = etf_adj_close.reindex(cal)
    for col in DUAL_CORE_COLS:
        if col not in ec.columns:
            ec[col] = np.nan

    n_days = len(cal)
    raw = np.zeros((n_days, len(DUAL_CORE_COLS)), dtype=float)
    idx = {code: k for k, code in enumerate(DUAL_CORE_COLS)}

    exp_arr = four_factor["a_share_exposure"].reindex(cal).fillna(0.0).to_numpy(dtype=float)
    sty_arr = four_factor["S_style"].reindex(cal).fillna(0.5).to_numpy(dtype=float)
    brk_arr = four_factor["S_brake"].reindex(cal).fillna(0.0).to_numpy(dtype=float)
    sg_arr = four_factor["S_gold"].reindex(cal).fillna(0.0).to_numpy(dtype=float)
    sn_arr = four_factor["S_ndx"].reindex(cal).fillna(0.0).to_numpy(dtype=float)
    lbl_list = four_factor["regime_label"].reindex(cal).fillna("SELECTIVE").tolist()

    has_kc50 = ec["588000.SH"].notna().to_numpy(dtype=bool)
    has_gold = ec["518880.SH"].notna().to_numpy(dtype=bool)
    has_ndx = ec["513100.SH"].notna().to_numpy(dtype=bool)

    conv_span = max(params.global_conv_hi - params.global_conv_lo, 0.05)

    for i in range(n_days):
        e = float(np.clip(exp_arr[i], 0.0, 1.0))
        e_a = e * params.a_share_principal_cap
        if e_a >= 0.02:
            st = float(np.clip(sty_arr[i], 0.0, 1.0))
            g_share = st * 0.25 if e < params.dividend_bear_threshold else st
            d_share = 1.0 - g_share
            if has_kc50[i]:
                raw[i, idx["159915.SZ"]] = e_a * g_share * 0.45
                raw[i, idx["588000.SH"]] = e_a * g_share * 0.35
                raw[i, idx["510300.SH"]] = e_a * (g_share * 0.20 + d_share * 0.30)
            else:
                raw[i, idx["159915.SZ"]] = e_a * g_share * 0.65
                raw[i, idx["510300.SH"]] = e_a * (g_share * 0.35 + d_share * 0.30)
            raw[i, idx["510880.SH"]] = e_a * d_share * 0.70

        used_a = float(raw[i, :4].sum())
        rem = max(0.0, 1.0 - used_a)
        avail_g = min(rem, params.global_anchor_cap)
        if avail_g >= 0.02:
            g_conv = (
                float(np.clip((sg_arr[i] - params.global_conv_lo) / conv_span, 0.0, 1.0))
                if has_gold[i]
                else 0.0
            )
            n_conv = (
                float(np.clip((sn_arr[i] - params.global_conv_lo) / conv_span, 0.0, 1.0))
                if has_ndx[i]
                else 0.0
            )
            rg = avail_g * 0.5 * g_conv
            rn = avail_g * 0.5 * n_conv
            if g_conv > 0.6 and n_conv < 0.2:
                rg = min(avail_g, params.single_global_max) * g_conv
            elif n_conv > 0.6 and g_conv < 0.2:
                rn = min(avail_g, params.single_global_max) * n_conv
            raw[i, idx["518880.SH"]] = rg
            raw[i, idx["513100.SH"]] = rn

        tot = float(raw[i].sum())
        if tot > 1.0:
            raw[i] /= tot

    # Portfolio-level turnover deadband (immediate bypass on climax-brake de-risking!)
    out = np.zeros_like(raw)
    cur = raw[0].copy()
    reasons: dict[pd.Timestamp, dict[str, str]] = {}
    for i in range(n_days):
        drift = float(np.sum(np.abs(raw[i] - cur)) / 2.0)
        emergency_brake = bool(brk_arr[i] >= 0.30 and cur[:4].sum() > raw[i, :4].sum() + 0.03)
        if i == 0 or emergency_brake or drift >= params.rebalance_deadband:
            cur = raw[i].copy()
            day_r = {}
            for k, code in enumerate(DUAL_CORE_COLS):
                if cur[k] > 0.005:
                    day_r[code] = (
                        f"GLOBAL_ANCHOR({lbl_list[i]})"
                        if code in DUAL_CORE_GLOBAL_ETFS
                        else f"A_CYCLE({lbl_list[i]})"
                    )
            if day_r:
                reasons[cal[i]] = day_r
        out[i] = cur

    if params.vol_target > 0:
        vols = ec[list(DUAL_CORE_COLS)].pct_change().rolling(60, min_periods=20).std() * np.sqrt(252.0)
        v_np = np.nan_to_num(vols.to_numpy(dtype=float), nan=0.20)
        port_v = np.sum(out * v_np, axis=1)
        scale = np.minimum(1.0, params.vol_target / np.maximum(port_v, params.vol_target))
        out = out * scale[:, None]

    weights_df = pd.DataFrame(out, index=cal, columns=list(DUAL_CORE_COLS))
    scores_df = four_factor[["S_trend", "S_odds", "S_brake", "S_style", "S_gold", "S_ndx"]].reindex(cal)
    return SignalGenerationResult(
        target_weights=weights_df,
        reasons=reasons,
        scores=scores_df,
    )
