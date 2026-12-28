# Core Desk v2 — Constitution v2.0 Zero-Bias 4-Factor Dual-Core Base

1. **Zero-Selection-Bias Architecture**: Operates strictly on 6 liquid dividend/split-adjusted broad/global ETFs + CASH (A-share 4: `510300.SH`, `159915.SZ`, `588000.SH`, `510880.SH`; Global 2: `518880.SH`, `513100.SH`). HK Tech (`513180.SH`) & KWEB (`513050.SH`) are excluded from independent base slots.
2. **4-Factor Continuous Smooth Big-Cycle Engine**:
   - `S_trend`: Multi-horizon slow trend `{60, 120, 180, 250}` (smoothly incorporating the 250-day annual line) + 31-SW industry breadth (`B50`, `B200`).
   - `S_odds`: PIT All-A & ChiNext expanding PE percentiles + HS300 ERP (`1/PE - CN10Y`) + full-market & TMT turnover clearing + 1-year drawdown depth.
   - `S_brake`: Climax top heat (volume near 1-year peak × TMT relative crowding or valuation heat) × breadth divergence.
   - `S_style`: Multi-horizon ChiNext / Dividend relative trend (`{60, 120, 180, 250}`).
3. **Constitutional Principal Cap & Unleveraged Base**:
   - A-share principal weight is hard-capped at `70%` (`a_share_principal_cap = 0.70`).
   - Idle cash is dynamically absorbed by uptrending Gold (`518880.SH`) & Nasdaq (`513100.SH`) up to `75%` combined (`single_global_max = 45%`), returning to CASH when trends fade.
   - Zero margin on the broad ETF base (`max_leverage = 1.0`). Tactical margin is restricted exclusively to the high-conviction individual-stock alpha satellite layer when `margin_gate == ALLOWED_STOCK_ALPHA`.
4. **Low-Turnover Execution**: `6%` portfolio drift deadband (with instant bypass on climax-brake de-risking) keeps annualized turnover around `2.5x–3.0x/yr` on strict T+1 `next_open` execution.
