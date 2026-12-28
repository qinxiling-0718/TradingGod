"""Daily T+1 PIT multi-asset portfolio backtester with realistic A-share constraints.

Execution model:
  - Target weights decided after day t close (using only PIT data <= t).
  - Executed on day t+1 at ``next_open`` (default, matching 09:00 AM morning push
    and 09:15-09:30 manual open execution) or ``next_close``.
  - Share-based exact accounting:
      1. Existing positions earn overnight gap (close[t] -> open[t+1]).
      2. Trades execute at open[t+1] (sells first, then buys within cash),
         enforcing suspension blocks, limit-up buy blocks, and limit-down sell blocks.
      3. New positions earn intraday return (open[t+1] -> close[t+1]).
      4. Differentiated costs: ETF (0 stamp duty) vs Stock (commission + stamp duty).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal, Optional

import numpy as np
import pandas as pd

TRADING_DAYS = 252
CHINEXT_20PCT_START = pd.Timestamp("2020-08-24")


@dataclass(frozen=True)
class BacktestCosts:
    etf_buy_bps: float = 5.0
    etf_sell_bps: float = 5.0
    stock_buy_bps: float = 8.0
    stock_sell_bps: float = 18.0  # commission + slippage + stamp duty
    cash_annual_rate: float = 0.018
    min_trade_weight: float = 0.005  # skip tiny rebalance dust (<0.5% NAV)


@dataclass
class DailyBacktestResult:
    nav: pd.Series
    daily_returns: pd.Series
    benchmark_returns: pd.Series
    weights_held: pd.DataFrame
    daily_turnover: pd.Series
    trades: pd.DataFrame
    total_cost: float
    blocked_trades: int
    summary: dict = field(default_factory=dict)
    yearly_folds: list[dict] = field(default_factory=list)
    regime_folds: dict[str, dict] = field(default_factory=dict)


def price_limit_pct(ts_code: str, dt: pd.Timestamp, kind: Literal["etf", "stock"]) -> float:
    """Return A-share daily price limit ratio for limit-up/limit-down guards."""
    code = ts_code.split(".")[0]
    if kind == "etf":
        if code in {"159915", "588000"} and dt >= CHINEXT_20PCT_START:
            return 0.20
        return 0.10
    if code.startswith("688"):
        return 0.20
    if code.startswith("300") or code.startswith("301"):
        return 0.20 if dt >= CHINEXT_20PCT_START else 0.10
    if code.startswith("8") or code.startswith("4") or code.startswith("92"):
        return 0.30
    return 0.10


def summarize_daily_returns(
    returns: pd.Series,
    benchmark: pd.Series,
    turnover: pd.Series,
    weights_held: pd.DataFrame,
    *,
    cash_annual_rate: float = 0.018,
) -> dict:
    clean = returns.dropna()
    if clean.empty:
        return {
            "days": 0,
            "total_return": 0.0,
            "annualized_return": 0.0,
            "annualized_volatility": 0.0,
            "sharpe": 0.0,
            "excess_sharpe": 0.0,
            "max_drawdown": 0.0,
            "max_dd_days": 0,
            "calmar": 0.0,
            "hit_rate": 0.0,
            "annualized_turnover": 0.0,
            "annualized_excess": 0.0,
            "avg_exposure": 0.0,
        }
    n = len(clean)
    total_ret = float((1.0 + clean).prod() - 1.0)
    ann_ret = float((1.0 + total_ret) ** (TRADING_DAYS / n) - 1.0)
    ann_vol = float(clean.std(ddof=1) * np.sqrt(TRADING_DAYS)) if n > 1 else 0.0
    sharpe = float(ann_ret / ann_vol) if ann_vol > 0 else 0.0
    ex_sharpe = float((ann_ret - cash_annual_rate) / ann_vol) if ann_vol > 0 else 0.0

    nav = (1.0 + clean).cumprod()
    peak = nav.cummax()
    dd = nav / peak - 1.0
    max_dd = float(dd.min())
    calmar = float(ann_ret / abs(max_dd)) if max_dd < 0 else 0.0

    max_dur = 0
    cur_dur = 0
    for val in dd:
        if val < 0:
            cur_dur += 1
            if cur_dur > max_dur:
                max_dur = cur_dur
        else:
            cur_dur = 0

    bench = benchmark.reindex(clean.index).fillna(0.0)
    excess = clean - bench
    ann_excess = float((1.0 + excess).prod() ** (TRADING_DAYS / n) - 1.0)
    to = turnover.reindex(clean.index).fillna(0.0)
    ann_to = float(to.sum() / (n / TRADING_DAYS))
    w_sub = weights_held.reindex(clean.index).fillna(0.0)
    avg_exp = float(w_sub.sum(axis=1).mean())

    return {
        "days": int(n),
        "total_return": round(total_ret, 6),
        "annualized_return": round(ann_ret, 6),
        "annualized_volatility": round(ann_vol, 6),
        "sharpe": round(sharpe, 4),
        "excess_sharpe": round(ex_sharpe, 4),
        "max_drawdown": round(max_dd, 6),
        "max_dd_days": int(max_dur),
        "calmar": round(calmar, 4),
        "hit_rate": round(float((clean > 0).mean()), 4),
        "annualized_turnover": round(ann_to, 4),
        "annualized_excess": round(ann_excess, 6),
        "avg_exposure": round(avg_exp, 4),
    }


def run_daily_backtest(
    target_weights: pd.DataFrame,
    adj_open: pd.DataFrame,
    adj_close: pd.DataFrame,
    volume: pd.DataFrame,
    asset_kinds: dict[str, Literal["etf", "stock"]],
    *,
    start: date,
    end: date,
    oos_start: date = date(2022, 1, 1),
    benchmark_close: Optional[pd.Series] = None,
    regime_states: Optional[pd.Series] = None,
    execution: Literal["next_open", "next_close"] = "next_open",
    costs: BacktestCosts = BacktestCosts(),
    initial_capital: float = 1_000_000.0,
) -> DailyBacktestResult:
    """Simulate exact share-based T+1 execution with A-share frictions."""
    cols = list(target_weights.columns)
    all_dates = adj_close.index.sort_values()
    mask = (all_dates >= pd.Timestamp(start)) & (all_dates <= pd.Timestamp(end))
    sim_dates = all_dates[mask]
    if len(sim_dates) < 2:
        raise ValueError("Insufficient trading days in [start, end] for backtest")

    # Align panels and extract NumPy arrays for fast daily simulation
    tw_arr = target_weights.reindex(all_dates).fillna(0.0)[cols].to_numpy(dtype=float)
    op_arr = adj_open.reindex(all_dates)[cols].to_numpy(dtype=float)
    cl_arr = adj_close.reindex(all_dates)[cols].to_numpy(dtype=float)
    vol_arr = volume.reindex(all_dates).fillna(0.0)[cols].to_numpy(dtype=float)
    prev_cl_arr = adj_close.reindex(all_dates).shift(1)[cols].to_numpy(dtype=float)

    n_cols = len(cols)
    is_etf = np.array([asset_kinds[c] == "etf" for c in cols], dtype=bool)
    buy_rate = np.where(is_etf, costs.etf_buy_bps, costs.stock_buy_bps) / 10000.0
    sell_rate = np.where(is_etf, costs.etf_sell_bps, costs.stock_sell_bps) / 10000.0

    shares = np.zeros(n_cols, dtype=float)
    last_known_px = np.full(n_cols, np.nan, dtype=float)
    cash = float(initial_capital)
    total_cost = 0.0
    blocked_trades = 0

    sim_indices = np.where(mask)[0]
    n_sim = len(sim_indices)
    nav_arr = np.empty(n_sim, dtype=float)
    to_arr = np.empty(n_sim, dtype=float)
    held_w_arr = np.zeros((n_sim, n_cols), dtype=float)
    trade_logs: list[dict] = []

    use_next_open = execution == "next_open"
    zero_sig = np.zeros(n_cols, dtype=float)

    for out_i, pos_i in enumerate(sim_indices):
        dt = all_dates[pos_i]
        sig_w = tw_arr[pos_i - 1] if pos_i > 0 else zero_sig

        cp_row = cl_arr[pos_i]
        op_row = op_arr[pos_i]
        pc_row = prev_cl_arr[pos_i]
        vv_row = vol_arr[pos_i]

        valid_cp = np.isfinite(cp_row) & (cp_row > 0)
        last_known_px = np.where(valid_cp, cp_row, last_known_px)
        close_px = last_known_px.copy()

        raw_exec = np.where(use_next_open & np.isfinite(op_row) & (op_row > 0), op_row, cp_row)
        tradeable = valid_cp & np.isfinite(raw_exec) & (raw_exec > 0) & (vv_row > 0)
        exec_px = np.where(tradeable, raw_exec, last_known_px)

        # Compute price limits & limit-up/down flags vectorized per day
        can_buy = tradeable.copy()
        can_sell = tradeable.copy()
        has_pc = tradeable & np.isfinite(pc_row) & (pc_row > 0)
        if np.any(has_pc):
            for j in np.where(has_pc)[0]:
                lim = price_limit_pct(cols[j], dt, asset_kinds[cols[j]])
                open_ret = exec_px[j] / pc_row[j] - 1.0
                if open_ret >= lim - 0.002:
                    can_buy[j] = False
                if open_ret <= -(lim - 0.002):
                    can_sell[j] = False

        # 1. Mark-to-market at execution time
        valid_exec = (shares > 0) & np.isfinite(exec_px)
        pv_exec = cash + float(np.sum(shares[valid_exec] * exec_px[valid_exec]))

        # 2. Identify sells and buys
        sells: list[tuple[int, float, float, float]] = []
        buys: list[tuple[int, float, float, float]] = []
        if pv_exec > 0:
            for j in range(n_cols):
                px = exec_px[j]
                if not np.isfinite(px) or px <= 0:
                    continue
                cur_w = (shares[j] * px) / pv_exec
                tgt_w = float(sig_w[j])
                diff_w = tgt_w - cur_w
                if abs(diff_w) < costs.min_trade_weight and not (tgt_w == 0.0 and shares[j] > 0):
                    continue
                delta_val = diff_w * pv_exec
                if delta_val < 0:
                    sells.append((j, -delta_val, cur_w, tgt_w))
                elif delta_val > 0:
                    buys.append((j, delta_val, cur_w, tgt_w))

        day_traded_val = 0.0

        # Execute sells first
        for j, sell_val, cur_w, tgt_w in sells:
            c = cols[j]
            px = float(exec_px[j])
            if not can_sell[j]:
                blocked_trades += 1
                trade_logs.append(
                    {
                        "date": dt.date(),
                        "ts_code": c,
                        "side": "SELL",
                        "prev_w": round(cur_w, 4),
                        "target_w": round(tgt_w, 4),
                        "filled_val": 0.0,
                        "exec_price": round(px, 4),
                        "cost": 0.0,
                        "status": "blocked_limit_or_suspended",
                    }
                )
                continue
            qty = shares[j] if tgt_w == 0.0 else min(shares[j], sell_val / px)
            actual_val = qty * px
            fee = actual_val * sell_rate[j]
            shares[j] = max(0.0, shares[j] - qty)
            cash += actual_val - fee
            total_cost += fee
            day_traded_val += actual_val
            trade_logs.append(
                {
                    "date": dt.date(),
                    "ts_code": c,
                    "side": "SELL",
                    "prev_w": round(cur_w, 4),
                    "target_w": round(tgt_w, 4),
                    "filled_val": round(actual_val, 2),
                    "exec_price": round(px, 4),
                    "cost": round(fee, 2),
                    "status": "filled",
                }
            )

        # Execute buys within available cash
        for j, buy_val, cur_w, tgt_w in buys:
            c = cols[j]
            px = float(exec_px[j])
            if not can_buy[j]:
                blocked_trades += 1
                trade_logs.append(
                    {
                        "date": dt.date(),
                        "ts_code": c,
                        "side": "BUY",
                        "prev_w": round(cur_w, 4),
                        "target_w": round(tgt_w, 4),
                        "filled_val": 0.0,
                        "exec_price": round(px, 4),
                        "cost": 0.0,
                        "status": "blocked_limit_or_suspended",
                    }
                )
                continue
            rate = buy_rate[j]
            max_val = max(0.0, cash / (1.0 + rate))
            actual_val = min(buy_val, max_val)
            if actual_val <= 1.0:
                continue
            fee = actual_val * rate
            shares[j] += actual_val / px
            cash -= actual_val + fee
            total_cost += fee
            day_traded_val += actual_val
            trade_logs.append(
                {
                    "date": dt.date(),
                    "ts_code": c,
                    "side": "BUY",
                    "prev_w": round(cur_w, 4),
                    "target_w": round(tgt_w, 4),
                    "filled_val": round(actual_val, 2),
                    "exec_price": round(px, 4),
                    "cost": round(fee, 2),
                    "status": "filled",
                }
            )

        # 3. Daily cash yield + mark-to-market at close[t]
        cash += max(0.0, cash) * (costs.cash_annual_rate / TRADING_DAYS)
        valid_cl = (shares > 0) & np.isfinite(close_px)
        pos_vals = np.where(valid_cl, shares * close_px, 0.0)
        pv_close = cash + float(np.sum(pos_vals))

        nav_arr[out_i] = pv_close
        to_arr[out_i] = (day_traded_val / 2.0) / max(pv_exec, 1.0)
        if pv_close > 0:
            held_w_arr[out_i] = pos_vals / pv_close

    nav_s = pd.Series(nav_arr, index=sim_dates, name="nav")
    daily_rets = nav_s.pct_change().fillna(0.0)
    weights_held = pd.DataFrame(held_w_arr, index=sim_dates, columns=cols)
    daily_to = pd.Series(to_arr, index=sim_dates, name="turnover")
    trades_df = pd.DataFrame(trade_logs)

    if benchmark_close is not None and not benchmark_close.empty:
        bench_ret = benchmark_close.reindex(all_dates).ffill().pct_change().reindex(nav_s.index).fillna(0.0)
    else:
        bench_ret = pd.Series(0.0, index=nav_s.index)

    # Full / IS / OOS summaries
    split_ts = pd.Timestamp(oos_start)
    is_mask = daily_rets.index < split_ts
    oos_mask = daily_rets.index >= split_ts

    summary = {
        "full": summarize_daily_returns(
            daily_rets, bench_ret, daily_to, weights_held, cash_annual_rate=costs.cash_annual_rate
        ),
        "is": summarize_daily_returns(
            daily_rets[is_mask],
            bench_ret[is_mask],
            daily_to[is_mask],
            weights_held[is_mask],
            cash_annual_rate=costs.cash_annual_rate,
        ),
        "oos": summarize_daily_returns(
            daily_rets[oos_mask],
            bench_ret[oos_mask],
            daily_to[oos_mask],
            weights_held[oos_mask],
            cash_annual_rate=costs.cash_annual_rate,
        ),
        "total_cost": round(total_cost, 2),
        "blocked_trades": int(blocked_trades),
        "execution": execution,
    }

    yearly_folds: list[dict] = []
    for yr, grp in daily_rets.groupby(daily_rets.index.year):
        yearly_folds.append(
            {
                "fold_name": f"year:{yr}",
                "start_date": str(grp.index.min().date()),
                "end_date": str(grp.index.max().date()),
                "metrics": summarize_daily_returns(
                    grp,
                    bench_ret.reindex(grp.index),
                    daily_to.reindex(grp.index),
                    weights_held.reindex(grp.index),
                    cash_annual_rate=costs.cash_annual_rate,
                ),
            }
        )

    regime_folds: dict[str, dict] = {}
    if regime_states is not None and not regime_states.empty:
        # Lag regime state by 1 trading day so each bucket reflects strictly
        # actionable forward returns AFTER day t-1's regime signal was known.
        aligned = regime_states.shift(1).reindex(daily_rets.index).fillna("normal")
        for st_name in ("ignition", "normal", "crowded", "defense"):
            sub = daily_rets[aligned == st_name]
            if not sub.empty:
                regime_folds[st_name] = summarize_daily_returns(
                    sub,
                    bench_ret.reindex(sub.index),
                    daily_to.reindex(sub.index),
                    weights_held.reindex(sub.index),
                    cash_annual_rate=costs.cash_annual_rate,
                )

    return DailyBacktestResult(
        nav=nav_s,
        daily_returns=daily_rets,
        benchmark_returns=bench_ret,
        weights_held=weights_held,
        daily_turnover=daily_to,
        trades=trades_df,
        total_cost=total_cost,
        blocked_trades=blocked_trades,
        summary=summary,
        yearly_folds=yearly_folds,
        regime_folds=regime_folds,
    )
