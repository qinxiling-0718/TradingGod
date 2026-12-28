"""Weekly walk-forward evaluation harness."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd

from tg.api.industry import get_industry_prices
from tg.api.market import get_equity_bars_adjusted, get_etf_bars, get_index_bars
from tg.kernel import metrics
from tg.kernel.asof import AsOf
from tg.kernel.backtest import BacktestCosts, run_daily_backtest
from tg.kernel.regime import (
    DUAL_CORE_A_ETFS,
    DUAL_CORE_GLOBAL_ETFS,
    FourFactorParams,
    load_four_factor_history,
    load_regime_history,
)
from tg.kernel.store import DuckDBStore
from tg.kernel.strategies.dual_core import DualCoreParams, generate_dual_core_signals
from tg.kernel.strategies.role_rotation import (
    RoleRotationParams,
    generate_role_rotation_signals,
)
from tg.kernel.strategies.trend_momentum import (
    TrendMomentumParams,
    compute_momentum,
    compute_turnover,
    compute_weights,
)
from tg.kernel.universe import load_universe


@dataclass
class EvaluationResult:
    desk: str
    artifact_id: str
    artifact_hash: str
    dataset_version: int
    start: date
    end: date
    params: dict
    metrics: dict
    folds: list[dict] = field(default_factory=list)
    weekly: Optional[pd.DataFrame] = field(default=None, repr=False)

    def metrics_json(self) -> str:
        return json.dumps(self.metrics, ensure_ascii=False, sort_keys=True)

    def folds_json(self) -> list[dict]:
        return self.folds


def resolve_artifact(desk: str, artifact: str) -> tuple[str, Path, dict]:
    """Resolve an artifact id or path to (id, params_path, params)."""
    candidate = Path(artifact)
    if candidate.suffix == ".json" and candidate.exists():
        params_path = candidate
        artifact_id = (
            candidate.parent.name if candidate.name == "params.json" else candidate.stem
        )
    else:
        artifact_id = artifact
        params_path = (
            Path("methodology") / "desks" / desk / artifact / "params.json"
        )
    if not params_path.exists():
        raise FileNotFoundError(f"Artifact params not found: {params_path}")
    params = json.loads(params_path.read_text(encoding="utf-8"))
    return artifact_id, params_path, params


def artifact_hash(params_path: Path, params: dict) -> str:
    payload = json.dumps(params, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    rules = params_path.parent / "rules.md"
    if rules.exists():
        digest = hashlib.sha256(
            (digest + rules.read_text(encoding="utf-8")).encode("utf-8")
        ).hexdigest()
    prompts = params_path.parent / "prompts"
    if prompts.exists():
        for path in sorted(prompts.glob("*.md")):
            digest = hashlib.sha256(
                (digest + path.read_text(encoding="utf-8")).encode("utf-8")
            ).hexdigest()
    return digest[:16]


def dataset_version(store: DuckDBStore, dataset: str) -> int:
    if not store.table_exists("dataset_catalog"):
        return 1
    df = store.query(
        "SELECT version FROM dataset_catalog WHERE dataset = ? "
        "ORDER BY version DESC LIMIT 1",
        [dataset],
    )
    return int(df.iloc[0]["version"]) if not df.empty else 1


def _weekly_close(prices: pd.DataFrame) -> pd.DataFrame:
    frame = prices.copy()
    frame["trade_date"] = pd.to_datetime(frame["trade_date"])
    frame = frame.dropna(subset=["close"])
    weekly = (
        frame.set_index("trade_date")
        .groupby("sector_code")["close"]
        .resample("W-FRI")
        .last()
        .unstack(0)
    )
    return weekly.sort_index()


def _run_windows(
    weekly_close: pd.DataFrame,
    params: TrendMomentumParams,
    start: date,
    end: date,
) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series, pd.DataFrame]:
    momentum = compute_momentum(weekly_close, params)
    weights = compute_weights(momentum, params)
    returns = weekly_close.pct_change()
    turnover = compute_turnover(weights)

    # Signal at week t -> hold during week t+1. This removes look-ahead.
    gross = (weights.shift(1) * returns).sum(axis=1)
    cost = turnover.shift(1) * (params.cost_bps / 10000.0)
    net = gross - cost
    benchmark = returns.mean(axis=1)

    mask = (net.index >= pd.Timestamp(start)) & (net.index <= pd.Timestamp(end))
    net = net[mask].dropna()
    gross = gross.reindex(net.index)
    benchmark = benchmark.reindex(net.index)
    turnover = turnover.reindex(net.index)
    return net, gross, benchmark, turnover, weights


def evaluate_trend(
    store: DuckDBStore,
    *,
    as_of: AsOf,
    artifact: str,
    start: date,
    end: date,
    oos_start: Optional[date] = None,
) -> EvaluationResult:
    artifact_id, params_path, params_dict = resolve_artifact("trend", artifact)
    params = TrendMomentumParams.from_mapping(params_dict)

    prices = get_industry_prices(
        as_of,
        store,
        start=str(start - timedelta(days=400)),
        end=str(end),
    )
    if prices.empty:
        raise RuntimeError(
            "No industry prices. Run `tg data init` then "
            "`tg data migrate --source-table sw_index_daily`."
        )
    weekly_close = _weekly_close(prices)
    net, gross, benchmark, turnover, _ = _run_windows(
        weekly_close, params, start, end
    )

    ic = metrics.mean_rank_ic(
        compute_momentum(weekly_close, params).reindex(net.index),
        weekly_close.pct_change().shift(-1).reindex(net.index),
    )

    full = metrics.summarize(net, benchmark, turnover, ic)
    split = oos_start or date(2023, 1, 1)
    is_mask = net.index < pd.Timestamp(split)
    oos_mask = net.index >= pd.Timestamp(split)
    is_metrics = metrics.summarize(
        net[is_mask], benchmark[is_mask], turnover[is_mask], ic
    )
    oos_metrics = metrics.summarize(
        net[oos_mask], benchmark[oos_mask], turnover[oos_mask], ic
    )

    folds: list[dict] = []
    for year, sample in net.groupby(net.index.year):
        folds.append(
            {
                "fold_name": f"year:{year}",
                "start_date": str(sample.index.min().date()),
                "end_date": str(sample.index.max().date()),
                "metrics": metrics.summarize(
                    sample,
                    benchmark.reindex(sample.index),
                    turnover.reindex(sample.index),
                    ic,
                ),
            }
        )

    regimes = metrics.regime_buckets(net, benchmark)
    for name, values in regimes.items():
        folds.append(
            {
                "fold_name": f"regime:{name}",
                "start_date": str(start),
                "end_date": str(end),
                "metrics": values,
            }
        )

    summary = {
        "full": full,
        "is": is_metrics,
        "oos": oos_metrics,
        "regimes": regimes,
        "params": params_dict,
        "artifact_hash": artifact_hash(params_path, params_dict),
        "data_end": str(prices["trade_date"].max()),
        "sectors": int(prices["sector_code"].nunique()),
    }

    return EvaluationResult(
        desk="trend",
        artifact_id=artifact_id,
        artifact_hash=summary["artifact_hash"],
        dataset_version=dataset_version(store, "industry_price_daily"),
        start=start,
        end=end,
        params=params_dict,
        metrics=summary,
        folds=folds,
        weekly=pd.DataFrame(
            {
                "net": net,
                "gross": gross,
                "benchmark": benchmark,
                "turnover": turnover,
            }
        ),
    )


def evaluate_core(
    store: DuckDBStore,
    *,
    as_of: AsOf,
    artifact: str = "v2",
    start: date = date(2016, 1, 1),
    end: date = date(2026, 12, 25),
    oos_start: Optional[date] = None,
    universe_path: Optional[Path | str] = None,
    etf_only: bool = False,
) -> EvaluationResult:
    """Evaluate constitutional core desk (v2 4-factor dual-core OR v1 role-rotation)."""
    artifact_id, params_path, params_dict = resolve_artifact("core", artifact)
    universe = load_universe(universe_path)

    if str(params_dict.get("strategy", "role_rotation")) == "dual_core":
        return _evaluate_core_dual_core(
            store,
            as_of=as_of,
            artifact_id=artifact_id,
            params_path=params_path,
            params_dict=params_dict,
            universe=universe,
            start=start,
            end=end,
            oos_start=oos_start,
        )

    params = RoleRotationParams.from_mapping(params_dict)
    if etf_only:
        universe = universe.model_copy(update={"stocks": []})
        params = RoleRotationParams.from_mapping(
            {**params_dict, "top_k": min(params.top_k, 3), "max_stocks_held": 0}
        )

    fetch_start = str(start - timedelta(days=450))
    fetch_end = str(min(end, as_of.value))

    etf_codes = universe.etf_codes(tradable_only=True)
    stk_codes = universe.stock_codes(tradable_only=True)

    idx_df = get_index_bars(
        as_of,
        store,
        index_codes=["000300.SH", "399006.SZ"],
        start=fetch_start,
        end=fetch_end,
    )
    if idx_df.empty:
        raise RuntimeError(
            "No index_daily_bar data. Run `tg data ingest --dataset index_daily_bar`."
        )
    idx_df = idx_df.copy()
    idx_df["trade_date"] = pd.to_datetime(idx_df["trade_date"])
    hs300_close = (
        idx_df[idx_df["index_code"] == "000300.SH"]
        .drop_duplicates("trade_date", keep="last")
        .set_index("trade_date")["close"]
        .sort_index()
    )
    cal = hs300_close.index

    parts: list[pd.DataFrame] = []
    if etf_codes:
        etf_df = get_etf_bars(
            as_of, store, ts_codes=etf_codes, start=fetch_start, end=fetch_end
        )
        if not etf_df.empty:
            etf_df = etf_df.copy()
            etf_df["trade_date"] = pd.to_datetime(etf_df["trade_date"])
            etf_df["adj_open"] = etf_df["open"] * etf_df["adj_factor"]
            etf_df["adj_high"] = etf_df["high"] * etf_df["adj_factor"]
            etf_df["adj_low"] = etf_df["low"] * etf_df["adj_factor"]
            parts.append(
                etf_df[
                    ["ts_code", "trade_date", "adj_open", "adj_high", "adj_low", "adj_close", "volume"]
                ]
            )
    if stk_codes:
        stk_df = get_equity_bars_adjusted(
            as_of, store, ts_codes=stk_codes, start=fetch_start, end=fetch_end
        )
        if not stk_df.empty:
            stk_df = stk_df.copy()
            stk_df["trade_date"] = pd.to_datetime(stk_df["trade_date"])
            parts.append(
                stk_df[
                    ["ts_code", "trade_date", "adj_open", "adj_high", "adj_low", "adj_close", "volume"]
                ]
            )
    if not parts:
        raise RuntimeError(
            "No ETF or equity bars found. Run `tg data ingest --dataset etf_bar` and `equity_bar`."
        )

    combined = pd.concat(parts, ignore_index=True)
    panels = {
        col: combined.pivot_table(
            index="trade_date", columns="ts_code", values=col, aggfunc="last"
        ).reindex(cal)
        for col in ("adj_open", "adj_high", "adj_low", "adj_close", "volume")
    }
    available_codes = [c for c in universe.all_codes(tradable_only=True) if c in panels["adj_close"].columns]
    kinds = {c: universe.asset_kind(c) for c in available_codes}

    regime = load_regime_history(
        store, as_of, start=start - timedelta(days=365), end=end
    )
    signals = generate_role_rotation_signals(
        panels["adj_close"][available_codes],
        regime,
        universe,
        params,
        adj_high=panels["adj_high"][available_codes],
        adj_low=panels["adj_low"][available_codes],
    )

    execution = str(params_dict.get("execution", "next_open"))
    costs = BacktestCosts(
        min_trade_weight=float(params_dict.get("min_trade_weight", 0.02)),
        cash_annual_rate=float(params_dict.get("cash_annual_rate", 0.018)),
    )
    split = oos_start or date(2022, 1, 1)
    bt = run_daily_backtest(
        signals.target_weights,
        panels["adj_open"][available_codes],
        panels["adj_close"][available_codes],
        panels["volume"][available_codes],
        kinds,
        start=start,
        end=end,
        oos_start=split,
        benchmark_close=hs300_close,
        regime_states=regime["state"] if not regime.empty else None,
        execution="next_close" if execution == "next_close" else "next_open",
        costs=costs,
    )

    folds = list(bt.yearly_folds)
    for rname, rvals in bt.regime_folds.items():
        folds.append(
            {
                "fold_name": f"regime:{rname}",
                "start_date": str(start),
                "end_date": str(end),
                "metrics": rvals,
            }
        )

    last_dt = signals.target_weights.index[-1]
    lw = signals.target_weights.loc[last_dt]
    amap = universe.asset_map()
    latest_alloc = [
        {
            "ts_code": code,
            "name": amap[code].name,
            "bucket": amap[code].bucket,
            "weight": round(float(w), 4),
            "reason": signals.reasons.get(last_dt, {}).get(code, "HOLD"),
        }
        for code, w in lw[lw > 0].sort_values(ascending=False).items()
    ]

    summary = {
        **bt.summary,
        "regimes": bt.regime_folds,
        "params": params_dict,
        "artifact_hash": artifact_hash(params_path, params_dict),
        "data_end": str(last_dt.date()),
        "assets": len(available_codes),
        "etf_only": bool(etf_only),
        "latest_state": str(regime.loc[last_dt, "state"]) if last_dt in regime.index else "normal",
        "latest_allocation": latest_alloc,
        "latest_cash": round(max(0.0, 1.0 - float(lw.sum())), 4),
    }

    return EvaluationResult(
        desk="core",
        artifact_id=f"{artifact_id}_etf" if etf_only else artifact_id,
        artifact_hash=summary["artifact_hash"],
        dataset_version=dataset_version(store, "etf_bar"),
        start=start,
        end=end,
        params=params_dict,
        metrics=summary,
        folds=folds,
        weekly=pd.DataFrame(
            {
                "net": bt.daily_returns,
                "benchmark": bt.benchmark_returns,
                "turnover": bt.daily_turnover,
                "nav": bt.nav,
            }
        ),
    )


def _evaluate_core_dual_core(
    store: DuckDBStore,
    *,
    as_of: AsOf,
    artifact_id: str,
    params_path: Path,
    params_dict: dict,
    universe,
    start: date,
    end: date,
    oos_start: Optional[date],
) -> EvaluationResult:
    """Evaluate Constitution v2.0 zero-bias 4-Factor Dual-Core ETF engine."""
    ff_params = FourFactorParams.from_mapping(params_dict)
    dc_params = DualCoreParams.from_mapping(params_dict)

    fetch_start = str(start - timedelta(days=450))
    fetch_end = str(min(end, as_of.value))
    etf_codes = list(DUAL_CORE_A_ETFS + DUAL_CORE_GLOBAL_ETFS)

    idx_df = get_index_bars(
        as_of, store, index_codes=["000300.SH"], start=fetch_start, end=fetch_end
    )
    if idx_df.empty:
        raise RuntimeError(
            "No index_daily_bar data. Run `tg data ingest --dataset index_daily_bar`."
        )
    idx_df = idx_df.copy()
    idx_df["trade_date"] = pd.to_datetime(idx_df["trade_date"])
    hs300_close = (
        idx_df.drop_duplicates("trade_date", keep="last")
        .set_index("trade_date")["close"]
        .sort_index()
    )
    cal = hs300_close.index

    etf_df = get_etf_bars(
        as_of, store, ts_codes=etf_codes, start=fetch_start, end=fetch_end
    )
    if etf_df.empty:
        raise RuntimeError("No etf_bar data. Run `tg data ingest --dataset etf_bar`.")
    etf_df = etf_df.copy()
    etf_df["trade_date"] = pd.to_datetime(etf_df["trade_date"])
    etf_df["adj_open"] = etf_df["open"] * etf_df["adj_factor"]

    piv_c = etf_df.pivot_table(
        index="trade_date", columns="ts_code", values="adj_close", aggfunc="last"
    ).reindex(cal)
    piv_o = etf_df.pivot_table(
        index="trade_date", columns="ts_code", values="adj_open", aggfunc="last"
    ).reindex(cal)
    piv_v = (
        etf_df.pivot_table(
            index="trade_date", columns="ts_code", values="volume", aggfunc="last"
        )
        .reindex(cal)
        .fillna(0.0)
    )

    ff = load_four_factor_history(
        store, as_of, start=start - timedelta(days=365), end=end, params=ff_params
    )
    signals = generate_dual_core_signals(piv_c, ff, dc_params)

    available = [c for c in etf_codes if c in piv_c.columns]
    kinds = {c: "etf" for c in available}
    execution = str(params_dict.get("execution", "next_open"))
    costs = BacktestCosts(
        min_trade_weight=float(params_dict.get("min_trade_weight", 0.02)),
        cash_annual_rate=float(params_dict.get("cash_annual_rate", 0.018)),
    )
    split = oos_start or date(2022, 1, 1)

    # Map v2 regime labels into compact regime fold tags for backtest attribution
    label_map = {
        "BULL_EXPANSION": "ignition",
        "SELECTIVE": "normal",
        "CLIMAX_BRAKE": "crowded",
        "HIGH_ODDS_BOTTOM": "defense",
        "BEAR_DEFENSE": "defense",
    }
    mapped_states = ff["regime_label"].map(label_map).fillna("normal")

    bt = run_daily_backtest(
        signals.target_weights[available],
        piv_o[available],
        piv_c[available],
        piv_v[available],
        kinds,
        start=start,
        end=end,
        oos_start=split,
        benchmark_close=hs300_close,
        regime_states=mapped_states,
        execution="next_close" if execution == "next_close" else "next_open",
        costs=costs,
    )

    folds = list(bt.yearly_folds)
    for rname, rvals in bt.regime_folds.items():
        folds.append(
            {
                "fold_name": f"regime:{rname}",
                "start_date": str(start),
                "end_date": str(end),
                "metrics": rvals,
            }
        )

    last_dt = signals.target_weights.index[-1]
    lw = signals.target_weights.loc[last_dt]
    amap = universe.asset_map()
    latest_alloc = [
        {
            "ts_code": code,
            "name": amap[code].name if code in amap else code,
            "bucket": amap[code].bucket if code in amap else "",
            "weight": round(float(w), 4),
            "reason": signals.reasons.get(last_dt, {}).get(code, "HOLD"),
        }
        for code, w in lw[lw > 0.005].sort_values(ascending=False).items()
    ]
    row = ff.loc[last_dt]

    summary = {
        **bt.summary,
        "regimes": bt.regime_folds,
        "params": params_dict,
        "artifact_hash": artifact_hash(params_path, params_dict),
        "data_end": str(last_dt.date()),
        "assets": len(available),
        "etf_only": True,
        "latest_state": str(row["regime_label"]),
        "latest_margin_gate": str(row["margin_gate"]),
        "latest_factors": {
            "S_trend": round(float(row["S_trend"]), 4),
            "S_odds": round(float(row["S_odds"]), 4),
            "S_brake": round(float(row["S_brake"]), 4),
            "S_style": round(float(row["S_style"]), 4),
            "S_gold": round(float(row["S_gold"]), 4),
            "S_ndx": round(float(row["S_ndx"]), 4),
        },
        "latest_allocation": latest_alloc,
        "latest_cash": round(max(0.0, 1.0 - float(lw.sum())), 4),
    }

    return EvaluationResult(
        desk="core",
        artifact_id=artifact_id,
        artifact_hash=summary["artifact_hash"],
        dataset_version=dataset_version(store, "market_valuation_daily"),
        start=start,
        end=end,
        params=params_dict,
        metrics=summary,
        folds=folds,
        weekly=pd.DataFrame(
            {
                "net": bt.daily_returns,
                "benchmark": bt.benchmark_returns,
                "turnover": bt.daily_turnover,
                "nav": bt.nav,
            }
        ),
    )
