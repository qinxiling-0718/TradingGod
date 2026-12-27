# TradingGod — Agent & Engineering Invariants

> **最高准则**：修改任何代码、策略、数据契约或交易规则前，必先阅读并遵守 [docs/CONSTITUTION.md](docs/CONSTITUTION.md)。本文件是宪法的工程与 Agent 执行细则。

## 一、核心方法论铁律（来自 2026H2 血的教训）

1. **A 股是流动性与估值周期市场，不是“花花轿子人抬人”的价值慢牛**：
   - 中期收益由 $\Delta\text{PE}$（流动性、风险偏好、筹码拥挤度）主导，即使盈利预测和一致预期全对，杀估值依然会造成 -40% ~ -76% 亏损。
   - **禁止**用静态 PE / PEG / 一致预期目标价作为买入触发或扛单理由；基本面仅用于排雷、盈利质量验证与资产角色标注。
2. **市场状态与结构性流动性是第一闸门**：
   - 任何开仓与仓位上限必须先经过 `Regime & Liquidity` 模块（指数趋势、全市场宽度及顶背离、成交额流动性趋势、两融/波动率/风格风险偏好）。
   - **进取但不失血（不对称纪律）**：在 `OFFENSE` 主升浪敢于吃满主线（80%–100%）；在宽度塌陷、流动性退潮、跌破生命线或触发移动止盈时**日频快速离场**，切换至强势跨市场/避险资产或现金。
3. **核准资产池与资产角色化分类（`config/universe.yaml`）**：
   - A 股核心指数/主线：**科创50、创业板指、沪深300、红利指数**。
   - 角色化核心个股：每只个股必须显式声明宏观桶（`bucket`）与风险角色（`role`），强制执行 `bucket_caps` 桶级集中度上限，严禁资金集中于单一高相关性主题。
   - 跨市场与避险资产：**黄金 ETF、纳斯达克 ETF、恒生科技 ETF、中概互联 ETF + 现金**（严禁擅自引入未核准资产）。
   - A 股个股横截面存在显著反转效应，**禁止盲目追高处于 52 周高点且极度拥挤的个股**。
4. **执行形态（当前阶段）**：
   - **每个交易日早盘 08:45 数据/两融同步 → 09:00 推送《早盘操作指令单》（飞书 + 本地归档）** → 人类手动挂单 → 反馈真实成交回执更新持仓账本。
   - 执行层保持 `ExecutionAdapter` 抽象，未来可平滑切换至 `miniQMT (XtQuant)` / `PTrade`。
   - 交易信号、仓位、风控与记账必须 100% 确定性代码，LLM 仅做离线归因与巡检。

## 二、Kernel vs Methodology 分离

- **Kernel（不可由 Agent 擅自改写）**：`tg/kernel/`、`tg/api/`、`tg/evolution/gates.py`、`tg/scheduler/`、`tg/cli/`、未来 `tg/execution/`、数据契约与日频回测引擎。
- **Methodology（受控演进）**：`methodology/` 下的参数、规则与资产角色配置，任何变更必须经完整样本外回测与参数平坦性验证，并由人类审批（`--approve`）。

## 三、数据与 PIT 不变量

- 实时拉取依赖 `.env` 或环境变量中的 `TUSHARE_TOKEN`；**严禁在任何代码、脚本或配置中硬编码密钥**。
- Tushare 配额受限，由 AKShare 补充指数、ETF、申万行业、财报、估值与资金数据。
- 所有 L1 Canonical 表必须包含 `event_time`、`knowledge_time`、`source`、`quality_flag`、`ingest_run_id`、`schema_version`。
- 所有公开数据 API 必须显式传入 `as_of`，严格过滤 `knowledge_time <= as_of AND event_time <= as_of`。
- 财报数据必须以 `ann_date`（公告日）为 `knowledge_time`，严禁使用 `report_period`。
- 严禁前视偏差（如用未来某日静态因子倒推历史）、严禁不复权价格直接算收益、严禁伪造历史或证据。
- `tg data audit` 是数据新鲜度与质量的唯一事实源。

## 四、回测、进化与导入规范

- 回测必须以**日频撮合 + T+1 执行**为基础，显式计入涨跌停、停牌、佣金、滑点、印花税（个股）；不允许跳过 `tg/evolution/gates.py` 的防过拟合闸门。
- `tg/**` 严禁导入 `legacy/**`、`factors`、`analysis`、`backtest`、`knowledge`、`cycle`。
- `legacy/` 仅作为历史教训档案只读保留，不再维护。

## 五、常用命令

```bash
uv run pytest -q
uv run tg data init
uv run tg data audit
uv run tg eval run --desk trend --artifact v0
uv run tg agent run --role data_steward --as-of 2026-12-10
uv run tg agent run --role trend_market_regime --as-of 2026-12-10
uv run tg schedule due --date 2026-12-10
```
