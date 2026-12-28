# Core Desk v1 — Constitutional A-Share Multi-Asset & Role-Stock Rotation

1. **Universe**: Declarative asset-role registry in `config/universe.yaml` (8 tradable dividend-adjusted ETFs + 33 role-tagged core stocks + safe CASH).
2. **Gate #1 (Institutional Liquidity & Regime)**: Smoothed 31-SW-L1 industry breadth (`EMA10`) + HS300/ChiNext MA60 trend + SH/SZ turnover impulse + Growth/Dividend style ratio (`CYB / 上证红利`).
   - `defense`: Zero all offensive A-share & HK buckets immediately; hold only strictly uptrending Gold / Nasdaq / Dividend anchors (capped by `bucket_caps`) and CASH.
   - `ignition`: Rebalance immediately with equal-weight risk allocation and offensive boost so bull waves are captured full.
   - `crowded_warning`: Prohibit opening new offensive positions when index is high but internal breadth collapses.
3. **Medium-Term Cadence**: Monthly rotation (`reb_days=20`) with 20% proportional hysteresis band (`TO ~4.0x-4.6x/yr`), paired with daily fast trend-break exits (`close < MA80 * 0.96`) and immediate regime-transition exits.
4. **Hard Risk Limits**: Single-asset caps (`45%` ETF / `50%` ETF ignition / `15%` stock / `20%` defensive stock), constitutional bucket caps (`tech_offense <= 40% normal / 55% ignition / 0% defense`), state-level domestic (A+HK) aggregate caps (`100%` ignition / `85%` normal / `20%` defense), IPO warmup (`>=120d`), and stock anti-chasing guard (`<= 25%` above MA80).
5. **Execution Assumption**: Strict T-day close signal -> T+1 `next_open` (09:30) fill with limit-up/down, suspension, and differentiated ETF/stock fees (aligning with trading-day 09:00 AM Feishu order push).
