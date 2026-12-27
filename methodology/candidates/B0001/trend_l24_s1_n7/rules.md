# Trend v0 rules

- Universe: SW industry indices available in `industry_price_daily`.
- Signal: trailing return from `t-lookback_weeks` to `t-skip_weeks`.
- Rank cross-sectionally each Friday close; hold top `top_n` equal weight.
- Execute next week (signal at t, return at t+1); no same-week execution.
- Cost: `cost_bps` per one-way turnover.
- If fewer than `top_n` valid sectors, hold cash for the remainder.
- No fundamentals, no discretionary overrides, no future data.
