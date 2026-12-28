"""Canonical dataset contracts.

Every L1 dataset declares its primary key, columns, frequency and PIT columns
here. This module is the single source of truth for schema; ingestion and API
modules must not invent columns.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ColumnSpec:
    name: str
    dtype: str
    nullable: bool = True
    unit: str = ""


META_COLUMNS = (
    ColumnSpec("event_time", "DATE", nullable=False),
    ColumnSpec("knowledge_time", "TIMESTAMP", nullable=False),
    ColumnSpec("source", "VARCHAR", nullable=False),
    ColumnSpec("quality_flag", "VARCHAR", nullable=False),
    ColumnSpec("ingest_run_id", "VARCHAR", nullable=False),
    ColumnSpec("schema_version", "INTEGER", nullable=False),
)


@dataclass(frozen=True)
class DatasetSpec:
    name: str
    version: int
    pk: tuple[str, ...]
    columns: tuple[ColumnSpec, ...]
    freq: str = "1d"
    description: str = ""
    with_meta: bool = True
    event_time_col: Optional[str] = "event_time"
    knowledge_time_col: Optional[str] = "knowledge_time"

    @property
    def all_columns(self) -> tuple[ColumnSpec, ...]:
        if not self.with_meta:
            return self.columns
        return self.columns + META_COLUMNS

    @property
    def column_names(self) -> list[str]:
        return [column.name for column in self.all_columns]


def _c(name: str, dtype: str, nullable: bool = True, unit: str = "") -> ColumnSpec:
    return ColumnSpec(name, dtype, nullable, unit)


# ── L1 datasets ─────────────────────────────────────────────────────


DATASETS: dict[str, DatasetSpec] = {
    "security_master": DatasetSpec(
        name="security_master",
        version=1,
        pk=("ts_code",),
        freq="static",
        description="A-share security master",
        columns=(
            _c("ts_code", "VARCHAR", False),
            _c("symbol", "VARCHAR", False),
            _c("name", "VARCHAR", False),
            _c("exchange", "VARCHAR", False),
            _c("board", "VARCHAR"),
            _c("list_date", "DATE"),
            _c("delist_date", "DATE"),
            _c("industry_l1", "VARCHAR"),
            _c("industry_l2", "VARCHAR"),
            _c("status", "VARCHAR"),
        ),
    ),
    "trading_calendar": DatasetSpec(
        name="trading_calendar",
        version=1,
        pk=("exchange", "cal_date"),
        freq="1d",
        description="Trading calendar derived from observed index dates",
        columns=(
            _c("exchange", "VARCHAR", False),
            _c("cal_date", "DATE", False),
            _c("is_open", "BOOLEAN", False),
            _c("prev_trade_date", "DATE"),
            _c("next_trade_date", "DATE"),
        ),
    ),
    "equity_bar": DatasetSpec(
        name="equity_bar",
        version=1,
        pk=("ts_code", "trade_date", "freq"),
        freq="1d",
        description="Stock OHLCV; freq=1d or 1w",
        columns=(
            _c("ts_code", "VARCHAR", False),
            _c("trade_date", "DATE", False),
            _c("freq", "VARCHAR", False),
            _c("open", "DOUBLE", unit="CNY"),
            _c("high", "DOUBLE", unit="CNY"),
            _c("low", "DOUBLE", unit="CNY"),
            _c("close", "DOUBLE", unit="CNY"),
            _c("pre_close", "DOUBLE", unit="CNY"),
            _c("volume", "DOUBLE", unit="shares"),
            _c("amount", "DOUBLE", unit="CNY"),
        ),
    ),
    "adj_factor": DatasetSpec(
        name="adj_factor",
        version=1,
        pk=("ts_code", "trade_date"),
        freq="1d",
        description="Cumulative adjustment factor",
        columns=(
            _c("ts_code", "VARCHAR", False),
            _c("trade_date", "DATE", False),
            _c("adj_factor", "DOUBLE", False),
        ),
    ),
    "corporate_action": DatasetSpec(
        name="corporate_action",
        version=1,
        pk=("ts_code", "ex_date", "action_type"),
        freq="event",
        description="Dividends and splits",
        columns=(
            _c("ts_code", "VARCHAR", False),
            _c("ex_date", "DATE", False),
            _c("action_type", "VARCHAR", False),
            _c("cash_div", "DOUBLE"),
            _c("split_ratio", "DOUBLE"),
            _c("record_date", "DATE"),
        ),
    ),
    "income_q": DatasetSpec(
        name="income_q",
        version=1,
        pk=("ts_code", "report_period", "rev"),
        freq="1q",
        description="Quarterly income statement, PIT via ann_date",
        columns=(
            _c("ts_code", "VARCHAR", False),
            _c("report_period", "DATE", False),
            _c("rev", "INTEGER", False),
            _c("ann_date", "DATE"),
            _c("revenue", "DOUBLE", unit="CNY"),
            _c("net_profit", "DOUBLE", unit="CNY"),
            _c("eps", "DOUBLE", unit="CNY/share"),
            _c("yoy", "DOUBLE", unit="ratio"),
        ),
    ),
    "balance_q": DatasetSpec(
        name="balance_q",
        version=1,
        pk=("ts_code", "report_period", "rev"),
        freq="1q",
        description="Quarterly balance sheet, PIT via ann_date",
        columns=(
            _c("ts_code", "VARCHAR", False),
            _c("report_period", "DATE", False),
            _c("rev", "INTEGER", False),
            _c("ann_date", "DATE"),
            _c("total_assets", "DOUBLE", unit="CNY"),
            _c("total_equity", "DOUBLE", unit="CNY"),
            _c("net_debt", "DOUBLE", unit="CNY"),
        ),
    ),
    "cashflow_q": DatasetSpec(
        name="cashflow_q",
        version=1,
        pk=("ts_code", "report_period", "rev"),
        freq="1q",
        description="Quarterly cash flow, PIT via ann_date",
        columns=(
            _c("ts_code", "VARCHAR", False),
            _c("report_period", "DATE", False),
            _c("rev", "INTEGER", False),
            _c("ann_date", "DATE"),
            _c("ocf", "DOUBLE", unit="CNY"),
            _c("capex", "DOUBLE", unit="CNY"),
            _c("fcf", "DOUBLE", unit="CNY"),
        ),
    ),
    "industry_price_daily": DatasetSpec(
        name="industry_price_daily",
        version=1,
        pk=("sector_code", "trade_date"),
        freq="1d",
        description="SW industry index OHLCV",
        columns=(
            _c("sector_code", "VARCHAR", False),
            _c("sector_name", "VARCHAR", False),
            _c("trade_date", "DATE", False),
            _c("open", "DOUBLE"),
            _c("high", "DOUBLE"),
            _c("low", "DOUBLE"),
            _c("close", "DOUBLE", False),
            _c("volume", "DOUBLE"),
            _c("amount", "DOUBLE", unit="CNY"),
            _c("sw_code", "VARCHAR"),
        ),
    ),
    "industry_valuation_daily": DatasetSpec(
        name="industry_valuation_daily",
        version=1,
        pk=("index_code", "trade_date"),
        freq="1d",
        description="Industry index valuation",
        columns=(
            _c("index_code", "VARCHAR", False),
            _c("sector_name", "VARCHAR"),
            _c("trade_date", "DATE", False),
            _c("pe_ttm", "DOUBLE"),
            _c("pb", "DOUBLE"),
            _c("dividend_yield", "DOUBLE"),
            _c("float_mv", "DOUBLE", unit="CNY"),
            _c("total_mv", "DOUBLE", unit="CNY"),
        ),
    ),
    "index_daily_bar": DatasetSpec(
        name="index_daily_bar",
        version=1,
        pk=("index_code", "trade_date"),
        freq="1d",
        description="Benchmark index OHLCV",
        columns=(
            _c("index_code", "VARCHAR", False),
            _c("index_name", "VARCHAR"),
            _c("trade_date", "DATE", False),
            _c("open", "DOUBLE"),
            _c("high", "DOUBLE"),
            _c("low", "DOUBLE"),
            _c("close", "DOUBLE", False),
            _c("pre_close", "DOUBLE"),
            _c("volume", "DOUBLE"),
            _c("amount", "DOUBLE", unit="CNY"),
        ),
    ),
    "etf_bar": DatasetSpec(
        name="etf_bar",
        version=1,
        pk=("ts_code", "trade_date"),
        freq="1d",
        description="ETF daily OHLCV with total-return dividend/split adjustment factor",
        columns=(
            _c("ts_code", "VARCHAR", False),
            _c("name", "VARCHAR"),
            _c("trade_date", "DATE", False),
            _c("open", "DOUBLE", unit="CNY"),
            _c("high", "DOUBLE", unit="CNY"),
            _c("low", "DOUBLE", unit="CNY"),
            _c("close", "DOUBLE", False, unit="CNY"),
            _c("adj_factor", "DOUBLE", False),
            _c("adj_close", "DOUBLE", False, unit="CNY"),
            _c("volume", "DOUBLE", unit="shares"),
            _c("amount", "DOUBLE", unit="CNY"),
        ),
    ),
    "etf_share_daily": DatasetSpec(
        name="etf_share_daily",
        version=1,
        pk=("ts_code", "trade_date"),
        freq="1d",
        description="Official SSE/SZSE daily broad ETF shares, split-adjusted net flow, and turnover for National Team tracking (PIT T+1 08:30)",
        columns=(
            _c("ts_code", "VARCHAR", False),
            _c("name", "VARCHAR"),
            _c("etf_group", "VARCHAR"),
            _c("trade_date", "DATE", False),
            _c("shares", "DOUBLE", False, unit="shares"),
            _c("close", "DOUBLE", unit="CNY"),
            _c("volume", "DOUBLE", unit="shares"),
            _c("amount", "DOUBLE", unit="CNY"),
            _c("net_flow_cny", "DOUBLE", unit="CNY"),
            _c("aum_cny", "DOUBLE", unit="CNY"),
        ),
    ),
    "margin_daily": DatasetSpec(
        name="margin_daily",
        version=1,
        pk=("exchange", "trade_date"),
        freq="1d",
        description="Exchange-level margin financing & securities lending daily balance (PIT T+1 08:30)",
        columns=(
            _c("exchange", "VARCHAR", False),
            _c("trade_date", "DATE", False),
            _c("margin_balance", "DOUBLE", unit="CNY"),
            _c("margin_buy", "DOUBLE", unit="CNY"),
            _c("short_balance", "DOUBLE", unit="CNY"),
            _c("short_sell_vol", "DOUBLE", unit="shares"),
            _c("total_balance", "DOUBLE", unit="CNY"),
        ),
    ),
    "macro_rate_daily": DatasetSpec(
        name="macro_rate_daily",
        version=1,
        pk=("trade_date",),
        freq="1d",
        description="China & US sovereign bond yields for ERP and macro liquidity context",
        columns=(
            _c("trade_date", "DATE", False),
            _c("cn_2y", "DOUBLE", unit="pct"),
            _c("cn_5y", "DOUBLE", unit="pct"),
            _c("cn_10y", "DOUBLE", unit="pct"),
            _c("cn_30y", "DOUBLE", unit="pct"),
            _c("cn_10y_2y", "DOUBLE", unit="pct"),
            _c("us_10y", "DOUBLE", unit="pct"),
        ),
    ),
    "market_valuation_daily": DatasetSpec(
        name="market_valuation_daily",
        version=1,
        pk=("index_code", "trade_date"),
        freq="1d",
        description="Market-wide and core-index historical PE anchors (ALL_A, 000300.SH, 399006.SZ) for PIT ERP & odds",
        columns=(
            _c("index_code", "VARCHAR", False),
            _c("index_name", "VARCHAR"),
            _c("trade_date", "DATE", False),
            _c("pe_ttm", "DOUBLE"),
            _c("pe_median", "DOUBLE"),
            _c("pe_static", "DOUBLE"),
        ),
    ),
    "equity_valuation_daily": DatasetSpec(
        name="equity_valuation_daily",
        version=1,
        pk=("ts_code", "trade_date"),
        freq="1d",
        description="Stock-level valuation and turnover",
        columns=(
            _c("ts_code", "VARCHAR", False),
            _c("trade_date", "DATE", False),
            _c("close", "DOUBLE"),
            _c("turnover_rate", "DOUBLE"),
            _c("turnover_rate_f", "DOUBLE"),
            _c("volume_ratio", "DOUBLE"),
            _c("pe", "DOUBLE"),
            _c("pe_ttm", "DOUBLE"),
            _c("pb", "DOUBLE"),
            _c("ps", "DOUBLE"),
            _c("ps_ttm", "DOUBLE"),
            _c("dv_ratio", "DOUBLE"),
            _c("dv_ttm", "DOUBLE"),
            _c("total_mv", "DOUBLE", unit="CNY"),
            _c("circ_mv", "DOUBLE", unit="CNY"),
        ),
    ),
    "consensus_snapshot": DatasetSpec(
        name="consensus_snapshot",
        version=1,
        pk=("ts_code", "snapshot_date", "fiscal_year"),
        freq="1w",
        description="Analyst consensus snapshot, forward-accumulated",
        columns=(
            _c("ts_code", "VARCHAR", False),
            _c("snapshot_date", "DATE", False),
            _c("fiscal_year", "INTEGER", False),
            _c("eps_mean", "DOUBLE"),
            _c("eps_min", "DOUBLE"),
            _c("eps_max", "DOUBLE"),
            _c("n_analysts", "INTEGER"),
            _c("dispersion", "DOUBLE"),
        ),
    ),
    "chain_graph": DatasetSpec(
        name="chain_graph",
        version=1,
        pk=("chain_id", "node_id", "effective_from"),
        freq="static",
        description="Curated supply-chain graph",
        columns=(
            _c("chain_id", "VARCHAR", False),
            _c("node_id", "VARCHAR", False),
            _c("parent_node_id", "VARCHAR"),
            _c("layer", "INTEGER"),
            _c("relation", "VARCHAR"),
            _c("weight", "DOUBLE"),
            _c("effective_from", "DATE", False),
            _c("effective_to", "DATE"),
            _c("curated_by", "VARCHAR"),
        ),
    ),
    "evidence": DatasetSpec(
        name="evidence",
        version=1,
        pk=("evidence_id",),
        freq="event",
        description="Sourced, verifiable research evidence",
        columns=(
            _c("evidence_id", "VARCHAR", False),
            _c("desk", "VARCHAR"),
            _c("chain_id", "VARCHAR"),
            _c("node_id", "VARCHAR"),
            _c("ts_code", "VARCHAR"),
            _c("evidence_type", "VARCHAR"),
            _c("period", "VARCHAR"),
            _c("value", "DOUBLE"),
            _c("unit", "VARCHAR"),
            _c("direction", "VARCHAR"),
            _c("confidence", "DOUBLE"),
            _c("source_url", "VARCHAR"),
            _c("document_ref", "VARCHAR"),
            _c("curator", "VARCHAR"),
            _c("statement", "VARCHAR"),
        ),
    ),
}


# ── Kernel ledger tables ────────────────────────────────────────────


KERNEL_DATASETS: dict[str, DatasetSpec] = {
    "dataset_catalog": DatasetSpec(
        name="dataset_catalog",
        version=1,
        pk=("dataset", "version"),
        with_meta=False,
        freq="static",
        columns=(
            _c("dataset", "VARCHAR", False),
            _c("version", "INTEGER", False),
            _c("spec_hash", "VARCHAR", False),
            _c("row_count", "BIGINT"),
            _c("max_knowledge_time", "TIMESTAMP"),
            _c("created_at", "TIMESTAMP"),
            _c("status", "VARCHAR"),
        ),
    ),
    "experiment": DatasetSpec(
        name="experiment",
        version=1,
        pk=("experiment_id",),
        with_meta=False,
        freq="event",
        columns=(
            _c("experiment_id", "VARCHAR", False),
            _c("batch_id", "VARCHAR"),
            _c("desk", "VARCHAR", False),
            _c("artifact_id", "VARCHAR", False),
            _c("artifact_hash", "VARCHAR"),
            _c("dataset_version", "INTEGER"),
            _c("start_date", "DATE"),
            _c("end_date", "DATE"),
            _c("status", "VARCHAR"),
            _c("metrics_json", "VARCHAR"),
            _c("created_at", "TIMESTAMP"),
        ),
    ),
    "experiment_fold": DatasetSpec(
        name="experiment_fold",
        version=1,
        pk=("experiment_id", "fold_name"),
        with_meta=False,
        freq="event",
        columns=(
            _c("experiment_id", "VARCHAR", False),
            _c("fold_name", "VARCHAR", False),
            _c("start_date", "DATE"),
            _c("end_date", "DATE"),
            _c("metrics_json", "VARCHAR"),
        ),
    ),
    "promotion_decision": DatasetSpec(
        name="promotion_decision",
        version=1,
        pk=("decision_id",),
        with_meta=False,
        freq="event",
        columns=(
            _c("decision_id", "VARCHAR", False),
            _c("desk", "VARCHAR", False),
            _c("experiment_id", "VARCHAR", False),
            _c("champion_before", "VARCHAR"),
            _c("candidate_artifact", "VARCHAR"),
            _c("gate_json", "VARCHAR"),
            _c("approved", "BOOLEAN"),
            _c("approver", "VARCHAR"),
            _c("created_at", "TIMESTAMP"),
        ),
    ),
    "job_run": DatasetSpec(
        name="job_run",
        version=1,
        pk=("job_name", "run_date"),
        with_meta=False,
        freq="event",
        columns=(
            _c("job_name", "VARCHAR", False),
            _c("run_date", "DATE", False),
            _c("status", "VARCHAR"),
            _c("started_at", "TIMESTAMP"),
            _c("finished_at", "TIMESTAMP"),
            _c("detail", "VARCHAR"),
        ),
    ),
    "memo": DatasetSpec(
        name="memo",
        version=1,
        pk=("memo_id",),
        with_meta=False,
        freq="event",
        columns=(
            _c("memo_id", "VARCHAR", False),
            _c("desk", "VARCHAR"),
            _c("role", "VARCHAR", False),
            _c("as_of", "DATE"),
            _c("created_at", "TIMESTAMP"),
            _c("payload_json", "VARCHAR"),
        ),
    ),
    "methodology_registry": DatasetSpec(
        name="methodology_registry",
        version=1,
        pk=("desk", "artifact_id"),
        with_meta=False,
        freq="event",
        columns=(
            _c("desk", "VARCHAR", False),
            _c("artifact_id", "VARCHAR", False),
            _c("artifact_hash", "VARCHAR"),
            _c("status", "VARCHAR"),
            _c("params_json", "VARCHAR"),
            _c("rules_hash", "VARCHAR"),
            _c("prompts_hash", "VARCHAR"),
            _c("activated_at", "TIMESTAMP"),
        ),
    ),
}
