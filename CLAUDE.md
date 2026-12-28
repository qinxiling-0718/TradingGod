# TradingGod — Agent & Engineering Invariants

> **最高准则**：修改任何代码、策略、数据契约或交易规则前，必先阅读并遵守 [docs/CONSTITUTION.md](docs/CONSTITUTION.md)（v2.0）。本文件是宪法的工程与 Agent 执行细则。

## 一、核心方法论铁律（v2.0 双核大周期 + 筹码物理学）

1. **双核复利底座（零选股偏差、无杠杆 1.0x，每日第一更新面板）**：
   - **A 股本金上限 `70%`**：由四因子连续平滑大周期引擎驱动（`S_trend` `{60,120,180,250}` 慢趋势与宽度、`S_odds` 估值分位/ERP/缩量出清、`S_brake` 尖峰拥挤刹车、`S_style` 成长/红利大风格）+ `6%` 漂移死区（年换手 `~2.5x`）。
   - **跨市场压舱石**：A 股闲置本金动态配置至趋势向上的 **黄金 ETF (`518880.SH`)** 与 **纳指 ETF (`513100.SH`)**（最高合计 `75%`），趋势走弱回现金。
   - **港股科技与中概互联 (`513180.SH` / `513050.SH`)**：不作为独立配置方向（与创业板高度同源、波动收益比差），标记为非独立观察对照。
2. **分体制筹码物理法则（取代单因子均线）**：
   - 资金成本线 `AVWAP60` 优先于时间均线；
   - **非防守期**：买站上资金成本/年线 + 轻套牢（`trap_60` 低）+ 放量涨缩量跌真吸筹（`up_dn_vol` 高）；
   - **防守期**：严守极致缩量出清（`vol_clear` 低，31 行业 `IC=-0.086` / 149 股 `IC=-0.087`）；
   - **破 20 日线量能区分**：放量破 20 日线 = 真派发退出；缩量破 20 日线 = 健康洗盘不卖；
   - **禁区**：严禁追击深水套牢墙下的孤立大阳线（如 1127 陷阱），严禁触碰“天量滞涨派发”与“重套未缩量”。
3. **融资杠杆铁律**：
   - **严禁在宽基底座上常态满融**（7% 利息 + 波动率复利损耗构成 ~20%/年凯利门槛）；
   - **仅在高确定性个股 Alpha 卫星层 + 四因子共振黄金窗口（`S_brake == 0`）** 才允许启用受控战术融资；
   - **先去杠杆，后减本金**：触发 `S_brake > 0.05`、个股放量破 20 日线或权益回撤保险丝（`-8%~-10%`）时，第一时间清偿全部融资回 ≤ 1.0x。
4. **执行形态（当前阶段）**：
   - **每个交易日 08:45 数据/估值/两融同步 → 09:00 推送《早盘操作简报》**（首屏为四因子仪表盘 + 双核底座配置 + 融资灯号，其次为个股卫星与指令单）→ 人工挂单 → 回执更新账本。
   - 保持 `ExecutionAdapter` 抽象以便后续对接 miniQMT / PTrade；信号与风控必须 100% 确定性代码。

## 二、Kernel vs Methodology 分离

- **Kernel（不可由 Agent 擅自改写）**：`tg/kernel/`、`tg/api/`、`tg/evolution/gates.py`、`tg/scheduler/`、`tg/cli/`、未来 `tg/execution/`、数据契约与日频回测引擎。
- **Methodology（受控演进）**：`methodology/` 下的参数、规则与资产角色配置，任何变更必须经完整样本外回测与参数平坦性验证，并由人类审批（`--approve`）。

## 三、数据与 PIT 不变量

- 实时拉取依赖 `.env` 或环境变量中的 `TUSHARE_TOKEN`；**严禁在任何代码、脚本或配置中硬编码密钥**。
- 所有 L1 Canonical 表必须包含 `event_time`、`knowledge_time`、`source`、`quality_flag`、`ingest_run_id`、`schema_version`。
- 所有公开数据 API 必须显式传入 `as_of`，严格过滤 `knowledge_time <= as_of AND event_time <= as_of`。
- 财报以 `ann_date` 为 `knowledge_time`；两融以 `T+1 08:30` 为 `knowledge_time`；市场估值表 `market_valuation_daily` 提供 2005–至今无前视全 A / 沪深 300 / 创业板 PE 锚。
- `tg data audit` 是数据新鲜度与质量的唯一事实源。

## 四、回测、进化与导入规范

- 回测必须以**日频撮合 + T+1 执行**为基础，显式计入涨跌停、停牌、佣金、滑点、印花税（个股）及真实融资利息/强平校验；不允许跳过 `tg/evolution/gates.py` 的防过拟合闸门。
- `tg/**` 严禁导入 `legacy/**`、`factors`、`analysis`、`backtest`、`knowledge`、`cycle`。
- `legacy/` 仅作为历史教训档案只读保留，不再维护。

## 五、常用命令

```bash
uv run pytest -q
uv run tg data init
uv run tg data audit
uv run tg eval dashboard
uv run tg eval run --desk core --artifact v2
uv run tg eval regime
uv run tg schedule due --date 2026-12-28
```
