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
from tg.kernel import metrics
from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore
from tg.kernel.strategies.trend_momentum import (
    TrendMomentumParams,
    compute_momentum,
    compute_turnover,
    compute_weights,
)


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
