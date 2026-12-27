# 自进化研究公司：架构重置与落地计划

## Context

现有 TradingGod 是一套一次性研究脚本：数据接口粗、无 PIT、无财报、无实验账本、无测试，因子/回测/知识库彼此耦合，且行情止于 2026-05。用户决定丢弃旧方法论与细节，只保留客观数据接口与 CLI，重建成两家“研究台”共享一个数据/评估/风控基座的公司：

- 趋势交易台：技术面、资金面、市场状态，周-月持有。
- 景气成长台：供需周期、先行证据，季度持有。
- Agent 在固定节奏下提出参数/规则/提示词变体，回测、评估、晋升或淘汰；人类只在“局部最优 vs 全局最优”类决策上介入。
- 两个台独立资金、独立持仓、独立 P&L/风控/评估，只共享数据、证据、风控服务和评估框架，禁止合成统一分数。

本次目标：搭出一个可运行的“行走骨架”，不是完整数据平台。

## 核心设计

### 1. 内核 / 方法论分离

- **内核（不可由 Agent 改写）**：数据契约、PIT 查询、存储、评估器、风控、晋升闸门、CLI、调度、实验账本。
- **方法论（可进化）**：`params.json`、`rules.md`、`prompts/*.md`。Agent 只能改这三类，且每次变更生成 hash；禁止改 `.py` 内核。
- **冠军/挑战者**：每个 desk 同时只有一个 `active` artifact；候选在独立目录/实验账本中评估，晋升需过闸门。

### 2. 数据契约 v0

统一元数据列（所有 L1 表）：`event_time`、`knowledge_time`、`source`、`quality_flag`、`ingest_run_id`、`schema_version`。

最小表集：

| 表 | 主键 | 关键字段 |
|---|---|---|
| `security_master` | ts_code | symbol, name, exchange, board, list_date, delist_date, industry_l1/l2 |
| `trading_calendar` | exchange, cal_date | is_open, prev_trade_date, next_trade_date |
| `equity_bar` | ts_code, trade_date, freq | open/high/low/close, volume, amount, freq(1d/1w) |
| `adj_factor` | ts_code, trade_date | adj_factor |
| `corporate_action` | ts_code, ex_date, action_type | cash_div, split_ratio, record_date |
| `income_q` | ts_code, report_period, rev | revenue, net_profit, eps, yoy；`knowledge_time=ann_date` |
| `balance_q` | ts_code, report_period, rev | total_assets, total_equity, net_debt |
| `cashflow_q` | ts_code, report_period, rev | ocf, capex, fcf |
| `industry_price_daily` | sector_code, trade_date | open/high/low/close, volume, amount |
| `industry_valuation_daily` | index_code, trade_date | pe_ttm, pb, dividend_yield, float_mv, total_mv |
| `consensus_snapshot` | ts_code, snapshot_date, fiscal_year | eps_mean/min/max, n_analysts, dispersion |
| `chain_graph` | chain_id, node_id, effective_from | parent_node_id, layer, relation, weight, effective_to |
| `evidence` | evidence_id | desk, chain_id, node_id, ts_code, evidence_type, period, value, unit, direction, confidence, source_url, document_ref, curator |

内核账本：`dataset_catalog`、`experiment`、`experiment_fold`、`promotion_decision`、`job_run`、`memo`。

契约实现：`DatasetSpec`（name/version/pk/columns/freq/PIT 列/allowed_gaps）是唯一 schema 来源；`as_of` 为必填查询参数，生成 `knowledge_time <= as_of AND event_time <= as_of` 过滤；缺 `as_of` 抛 `AsOfRequiredError`。

### 3. 评估器

- 频率：周频。
- 基线：17 个 SW 行业，12-1 动量，截面 top N 等权，周频调仓，t+1 执行，单边成本 15bp（可配置）。
- 切分：IS 2015-2022，OOS 2023-2026-05；同时输出年度 fold 与牛/熊/高波/低波 regime 分桶。
- 指标：年化收益、波动、Sharpe、MaxDD、年化换手、命中率、rank IC、相对等权基准超额。
- 每次实验固定 `dataset_version` 与 `artifact_hash`，写 `experiment` 行；禁止用未来数据。

### 4. 进化循环 v1（只调参数/规则/提示词）

状态：`proposed → evaluating → evaluated → selected → approved/rejected → active/retired`。

- `propose`：读取 `methodology/space/*.yaml` 声明的参数域，grid 或 seeded random 生成候选 artifact。
- `run`：逐个走评估器，写 `experiment`、`experiment_fold`。
- `promote`：过闸门 + 人工 `--approve`，写 `promotion_decision`，切换 champion。
- 晋升闸门（v1 占位阈值，集中在 `tg/evolution/gates.py`）：
  - OOS Sharpe 增量 ≥ 0.15；
  - OOS MaxDD 不劣于现任 3pp，且绝对值 ≤ 25%；
  - 年化单边换手 ≤ 6x，且 ≤ 现任 1.3x；
  - 参数稳定性：邻域样本 ≥60% 落在候选 Sharpe 0.5 内；
  - 多重检验：`deflated_sharpe = sharpe - sqrt(2*ln(N)/T)` > 0；
  - 数据/PIT：所用数据集 `quality_flag=ok` 且 as_of 重放一致；
  - 变更范围：artifact diff 仅 params/rules/prompts；
  - 人工闸门：v1 所有晋升默认 `--approve`；后续可由配置开启“常规参数自动晋升”。

### 5. Agent 公司与人工闸门

共享后台：数据管家、资料员、核查员、风控、绩效归因。
趋势台：市场状态、相对强度、资金/拥挤、入场执行、Trend PM。
景气台：链图谱、需求先行、供给扩产、价格/毛利、预期修正、Red Team、Growth PM。
前台：CIO/投委会（人），只做资金分配与冲突裁决。

四道人工闸门：证据入库、阶段变更、新开仓/加仓、方法论晋升。产物统一为 memo，带 `as_of`、数据版本、证据 ID、假设、失效条件。

### 6. CLI

统一入口 `tg`（`[project.scripts]`）：

```
uv run tg data init
uv run tg data audit [--dataset NAME]
uv run tg data migrate --source-table sw_index_daily --target industry_price_daily [--dry-run]
uv run tg eval run --desk trend --artifact v0 --start 2015-01-01 --end 2026-05-29
uv run tg evolve propose --desk trend --space trend_v0 --n 8
uv run tg evolve run --batch B0001
uv run tg evolve promote --experiment E0001 --approve
uv run tg agent list
uv run tg agent run --role data_steward --as-of 2026-12-09
uv run tg agent memo --desk trend --as-of 2026-12-09
uv run tg schedule due --date 2026-12-09 [--dry-run]
```

## 目标目录

```
tg/
  __init__.py
  __main__.py
  cli/main.py, cmd_data.py, cmd_eval.py, cmd_evolve.py, cmd_agent.py, cmd_schedule.py
  kernel/store.py, contracts.py, catalog.py, asof.py, calendar.py, metrics.py, evaluation.py, risk.py
  kernel/strategies/trend_momentum.py
  api/market.py, industry.py, fundamentals.py, valuation.py, consensus.py, evidence.py
  ingest/base.py, migrate_legacy.py, sources/tushare_source.py, sources/akshare_source.py
  methodology/artifact.py, registry.py
  methodology/space/trend_v0.yaml
  methodology/desks/trend/v0/{params.json,rules.md,prompts/pm.md}
  methodology/desks/growth/v0/{params.json,rules.md,prompts/pm.md}
  evolution/loop.py, search.py, gates.py, ledger.py
  agents/roles.yaml, schemas.py, runtime.py
  agents/backoffice/data_steward.py
  agents/desks/trend/pm.py
  scheduler/jobs.py, runner.py, state.py
  llm/client.py
legacy/                      # 旧方法论代码，只读参考，不被 tg 导入
config/settings.yaml         # 新配置（data/evaluation/evolution/schedule）
config/schedule.yaml         # 固定节奏任务
tests/
```

`tg/` 只能 import `tg.*` 与第三方库，禁止 import `legacy.*`；`api/` 之外禁止裸 SQL。

## 实施步骤

1. **归档旧代码**
   - 建 `legacy/`，移动 `factors/`、`analysis/`、`backtest/`、`knowledge/`、`cycle/`、`scripts/`、`notebooks/`、`reports/`、`data/sources/` 到 `legacy/`。
   - `data/store/duckdb_store.py` 复制为 `tg/kernel/store.py`；`data/` 仅保留 DuckDB 文件。
   - 写 `legacy/README.md` 说明只读、旧 import 可能失效。
   - 加 `tests/test_legacy_import_guard.py`：AST 扫描 `tg/**` 禁止 `legacy` 导入。

2. **打包与 CLI**
   - `pyproject.toml` 增加 `[build-system]`（hatchling）、`[tool.hatch.build.targets.wheel] packages=["tg"]`、`[project.scripts] tg="tg.cli.main:main"`、pytest 配置。
   - 实现 `tg/cli/main.py` 的 argparse 根：全局 `--db`、`--as-of`、`--json`，注册子命令。

3. **数据内核**
   - `tg/kernel/contracts.py`：`ColumnSpec`、`DatasetSpec`、`DATASETS` 注册表。
   - `tg/kernel/asof.py`：`AsOf`、`asof_filter()`、`AsOfRequiredError`。
   - `tg/kernel/store.py`：基于 DuckDB 的连接、`ensure_table(spec)`、`upsert`、`query_asof`。
   - `tg/kernel/catalog.py`：`dataset_catalog`、`ingest_run`、版本 pin。
   - `tg/api/*`：只读 typed API，所有公开函数首参 `as_of`。

4. **迁移现有数据**
   - `tg/ingest/migrate_legacy.py`：`sw_index_daily → industry_price_daily`、`sw_industry_pe_daily → industry_valuation_daily`、`stock_list → security_master`、`forecast_snapshots → consensus_snapshot`、`cycle_evidence → evidence`、`stock_prices_weekly → equity_bar(freq=1w)`。
   - 统一日期为 DATE；`knowledge_time` 取事件日收盘后；`source='legacy_duckdb'`；`quality_flag='ok'|'partial'`；anti-join 幂等。
   - `sw_index_daily` 的日期范围取为 `trading_calendar` 的近似来源，标记 `partial`。
   - 空表先建 schema：`adj_factor`、`corporate_action`、`income_q`、`balance_q`、`cashflow_q`、`chain_graph`。

5. **评估器**
   - `tg/kernel/metrics.py`：Sharpe、MaxDD、换手、rank IC、超额。
   - `tg/kernel/evaluation.py`：周频重采样、IS/OOS、年度 fold、regime 分桶、成本模型、t+1 执行。
   - `tg/kernel/strategies/trend_momentum.py`：参数化 12-1 动量模板（唯一允许的基线代码）。
   - `tg eval run` 写 `experiment`/`experiment_fold`，输出 JSON + 表格。

6. **进化循环**
   - `tg/evolution/search.py`：读 `space/trend_v0.yaml`，grid/seeded random，生成候选 artifact 与 hash。
   - `tg/evolution/loop.py`：propose/run/promote 状态机。
   - `tg/evolution/gates.py`：上述闸门，返回逐项 pass/fail。
   - `tg/evolution/ledger.py`：`experiment`、`promotion_decision`、champion 切换。
   - 默认 `--approve` 才能晋升；无 champion 时用绝对门槛（Sharpe≥1.0、MDD≤25%、换手≤6x）。

7. **Agent 骨架**
   - `agents/roles.yaml`：至少 data_steward、trend_pm、growth_pm、evaluator、red_team、cio（human）。
   - `agents/schemas.py`：`DataQualityMemo`、`TrendMemo`、`CycleMemo`。
   - `agents/runtime.py`：角色注册、输入校验、memo 落库；`llm/client.py` 默认 `NullClient`。
   - 实现 `data_steward`（跑数据审计）与 `trend_pm`（读最新实验写 memo）；growth_pm 先 stub。

8. **调度**
   - `config/schedule.yaml`：daily 数据质量、weekly 趋势评估、monthly walk-forward、quarterly 方法论评审。
   - `tg/scheduler`：`due(date)` 计算到期任务；`--run` 串行执行并写 `job_run` 幂等键。
   - 不实现守护进程；由系统计划任务调用 `tg schedule due --run`。

9. **配置与文档**
   - 重写 `config/settings.yaml`（data/evaluation/evolution/schedule），删除旧 factors/backtest 段。
   - 更新 `README.md`、`CLAUDE.md` 为新架构不变量（PIT、两本账、禁止 legacy 导入、禁止合成分数）。

## 验证

```
uv run pytest -q
uv run tg data init
uv run tg data audit
uv run tg data migrate --source-table sw_index_daily --target industry_price_daily --dry-run
uv run tg data migrate --source-table sw_index_daily --target industry_price_daily   # 跑两次行数不变
uv run tg eval run --desk trend --artifact v0 --start 2015-01-01 --end 2026-05-29
uv run tg evolve propose --desk trend --space trend_v0 --n 8
uv run tg evolve run --batch B0001
uv run tg evolve promote --experiment E0001          # 无 --approve 应退出码 3
uv run tg agent run --role data_steward --as-of 2026-12-09
uv run tg schedule due --date 2026-12-09 --dry-run
```

测试重点：

- `test_as_of_pit`：`knowledge_time > as_of` 不可见；`income_q` 用 `ann_date` 而非 `report_period`。
- `test_no_lookahead`：篡改 D 日之后价格，D 日之前信号不变；调仓 t+1。
- `test_promotion_gates`：逐项构造过/不过；无 `--approve` 必须失败。
- `test_migrate_idempotent`：重复迁移行数不变。
- `test_cli_smoke`：所有子命令 `--help` 可运行。
- `test_legacy_import_guard`：`tg` 不导入 `legacy`。

## 风险与延后

- 数据止于 2026-05：审计标 stale；OOS 截止 2026-05，不用缺口期做晋升；后续补日线/复权/财报。
- 17 行业 + 122 股统计功效有限：v1 只验证架构与流程，不宣称策略有效。
- 单文件 DuckDB 单写者：调度串行、`job_run` 幂等；延后并发。
- LLM 先桩：memo 用模板；真实 prompt 进化与成本控制延后。
- 旧模块归档后不可运行：接受，git 历史可查；不修复旧 import。
- `--approve` 全量人工：v1 保守；后续按配置允许常规参数自动晋升，全局目标/跨 desk 仍人工。
