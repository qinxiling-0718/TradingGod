# TradingGod — A 股中期系统化交易系统

[设计路线](docs/ROADMAP.md) · [盘面与独立研究](docs/market-behavior/README.md) · [个股研究卡](docs/market-behavior/attention-cards.md) · [按问题选字段](docs/market-behavior/cards.md) · [机器人模拟账户](docs/paper-investor.md) · [投资者 Skill](.agents/skills/tradinggod-paper-investor/SKILL.md)

> **最高准则**：修改任何代码、数据契约或策略前，必先阅读 [docs/CONSTITUTION.md](docs/CONSTITUTION.md) 与 [CLAUDE.md](CLAUDE.md)。

经过 2026 下半年复盘，TradingGod 彻底告别“单点价值预测 / 静态 PEG 选股”，重构为一套面向 A 股高波动、强流动性周期的**中期系统化交易系统（持仓数周至数月，非超短线量化）**：

- **第一闸门（结构性流动性与市场状态）**：全市场 31 个申万一级行业宽度 + 顶背离监测 + 指数趋势 + 两市成交额流动性脉冲 + 上交所两融（`IGNITION / NORMAL / CROWDED / DEFENSE`）。
- **声明式资产角色池（[config/universe.yaml](config/universe.yaml)）**：
  - 核准 ETF 池：科创50、创业板、沪深300、红利、黄金、纳指、恒生科技、中概互联 + 现金；
  - 角色化核心个股池：覆盖大科技链路、避险红利周期、能源/变压器出海、商业航天、创新药、国内消费与消费电子出海，通过 `bucket_caps` 强制控制桶级集中度。
- **当前执行形态**：每个交易日 **08:45** 数据与两融同步 → **09:00**（集合竞价前 15 分钟）生成并推送《早盘操作指令单》（飞书 / 本地归档）→ 人工挂单 → 反馈真实成交回执更新持仓账本（底层抽象保留 `ExecutionAdapter`，便于后续无缝切换 miniQMT/PTrade）。

## Quick start

```bash
uv sync
uv run pytest -q

# 初始化 20 张规范 PIT 表与数据审计
uv run tg data init
uv run tg data audit

# 拉取核准核心池（全 31 申万一级行业 + 8 指数 + 含复权 ETF + 角色个股 + 两融 + 利率 + 市场估值 + 宽基 ETF 份额）
uv run tg data ingest --dataset industry_price_daily
uv run tg data ingest --dataset index_daily_bar --start 2014-01-01
uv run tg data ingest --dataset etf_bar --start 2014-01-01
uv run tg data ingest --dataset equity_bar --universe core --start 2015-01-01
uv run tg data ingest --dataset adj_factor --universe core --start 2015-01-01
uv run tg data ingest --dataset margin_daily --start 2015-01-01
uv run tg data ingest --dataset macro_rate_daily --start 2015-01-01
uv run tg data ingest --dataset market_valuation_daily
uv run tg data ingest --dataset etf_share_daily --start 2023-10-01

# 查看每日第一核心看板（五维大周期温度计：四因子 + 第五维平准基金份额/成交量指纹 + 双核底座比例）
uv run tg eval dashboard
uv run tg eval run --desk core --artifact v2
uv run tg eval regime

uv run tg schedule due --date 2026-12-28
```

## Architecture

```text
docs/CONSTITUTION.md    项目最高宪法（A股定价铁律、流动性闸门、角色池与不对称风控）
config/
  universe.yaml         声明式核准 ETF 与角色化个股池 + 桶级仓位上限
  schedule.yaml         交易日 08:45 同步 / 09:00 早盘推送节奏
  settings.yaml         内核与评估全局配置
tg/
  kernel/               数据契约、PIT as_of、DuckDB 存储、universe 校验、审计、评估与风控
  api/                  强类型只读 PIT API（强制 as_of）
  ingest/               AKShare/Tushare 适配器（含 ETF 分红总收益复权与两融 T+1 08:30 PIT）
  evolution/            防过拟合实验账本与晋升闸门
  agents/               数据管家、市场状态与独立绩效归因
  scheduler/            固定节奏任务调度
  cli/                  统一 `tg` 命令行入口
legacy/                 第一代历史代码（只读归档，严禁被 tg 导入）
```

## Data invariants

- 所有 L1 表统一携带 `event_time`、`knowledge_time`、`source`、`quality_flag`、`ingest_run_id`、`schema_version`。
- 公开查询 API 强制传入 `as_of`，严格过滤 `knowledge_time <= as_of AND event_time <= as_of`。
- 财报以 `ann_date` 为可见时间；两融数据与官方交易所宽基 ETF 份额（`etf_share_daily`，自动剔除 T0/T+1 份额拆合）以 `trade_date + 1d 08:30` 为可见时间（契合交易所次晨披露节奏与 09:00 早盘推送）。
- ETF 价格结合单位净值与日增长率重构总收益复权因子（`adj_factor` / `adj_close`），消除红利类 ETF 除息跳空失真。
