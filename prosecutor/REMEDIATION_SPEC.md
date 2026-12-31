# TradingGod 全量方法论与工程整改处方规范（`RX-01` ~ `RX-06` / `D-01` ~ `D-18`）

> **致整改执行端 Agent 的最高红线（Anti-Tampering & Anti-Overfitting Rules）**：
> 1. **严禁修改裁判代码**：**绝对禁止修改 `prosecutor/**` 与 `tests/test_prosecutor.py` 下的任何文件**。整改完成后，独立审查端 Agent 将首先校验 `git diff <baseline_commit>..HEAD -- prosecutor/ tests/test_prosecutor.py`，任何针对裁判代码的篡改直接判处本次整改作废。
> 2. **严禁针对特定日期硬编码作弊**：严禁在策略或风控代码中写入类似 `if trade_date == '2024-10-08'`、`if year == 2026` 等日历硬编码特判；所有信号必须是严格因果（PIT `knowledge_time <= as_of AND event_time <= as_of`）、时间平移不变的金融物理规则。
> 3. **严禁只在 41 股明星池上调参自嗨**：原核心 41 股池存在 `+23.8%/年` 的事后选美幸存者偏差。任何保留或重构的个股筛选/排雷规则，必须在 `prosecutor` 的 **140 只零后见之明 IPO 等距分层无偏对照池**（若本地尚无，可先运行 `uv run python -m prosecutor build-control` 生成 `data/prosecutor_control.duckdb`）上通过显著性检验。
> 4. **严禁破坏原有健康心肺**：2016–2026 全样本双核底座在任意单一自然年的最大回撤必须继续控制在 `<= 16.5%`（即 `max_drawdown >= -0.165`），且在 200 次 `±25%` 蒙特卡洛参数联合扰动中默认参数夏普分位不得超过 `85%`（禁止凑尖峰悬崖参数）。
> 5. **本地自检通关命令**：每完成一组整改，运行 `uv run pytest -q` 与 `uv run python -m prosecutor recheck --as-of 2026-12-30` 自检，直至全部 `RX` 验收项转绿（`PASS`）。

---

## RX-01：账户总资金预算闭合、持仓风控补漏与周报负收益毒药切除（覆盖 `D-01`, `D-02`, `D-05`）

### 1. `D-01` 账户总资金预算统一协调器（解决 ETF 底座与个股卫星“一女二嫁”）
- **问题定位**：`tg/kernel/strategies/dual_core.py` 默认自己支配 `100%` 账户本金（如 `2026-12-30` 要求配 `49.6%` A 股宽基 ETF + `29.6%` 纳指 ETF），而 `config/holdings.yaml` 与 `tools/weekly_review.py` 又独立配置个股卫星（如 `40%` 科创板个股），两者相加总仓位达 `119.2%`（A 股敞口 `89.6% > 70%` 宪法上限）；或导致实盘只买高波个股而 `0%` 配置双核底座。
- **整改要求**：
  1. 在 `tg/kernel/`（例如 `tg/kernel/allocator.py` 或 `dual_core.py`）新增确定性账户预算协调函数 `reconcile_account_allocation(dual_core_alloc: dict, holdings: HoldingsConfig, universe: UniverseConfig, regime_label: str) -> dict`：
     - 统计 `holdings` 中当前持有的国内权益个股/卫星权重合计 $W_{\text{stock\_dom}}$；
     - 国内权益总预算（A 股宽基 ETF + 国内个股卫星合计）必须硬性受控于引擎当前允许的 A 股目标总敞口 $W_{\text{a\_target}} \le \text{a\_share\_principal\_cap (0.70)}$：
       - 双核 A 股宽基 ETF 的**剩余可配补齐额度** $W_{\text{etf\_a\_rem}} = \max(0.0,\; W_{\text{a\_target}} - W_{\text{stock\_dom}})$，按原 A 股宽基内部权重比例缩放；
       - 若 $W_{\text{stock\_dom}} > W_{\text{a\_target}}$，显式输出 `over_domestic_budget_pct = W_{\text{stock\_dom}} - W_{\text{a\_target}}` 超额削减警告；
       - 全账户 `A股宽基补齐仓 + 现有个股卫星仓 + 跨市场锚(黄金/纳指) + 目标现金 == 100.0%`（允许 `±1e-4` 浮点误差，若 $W_{\text{stock\_dom}} + W_{\text{global}} > 1.0$ 则按比例压降或提示减仓）。
  2. 在 `tools/daily_briefing.py` 与 `tools/weekly_review.py` 中同时展示“纯双核理论基准配比”与“扣减当前实盘个股持仓后的账户实际补齐/调仓目标”。

### 2. `D-02` 周报持仓审计补齐全部宪法红线校验
- **问题定位**：`tools/weekly_review.py:evaluate_holding_stage`（第 229 行）只检查了 `pos.sleeve == "left_scout" and pos.weight_pct > 0.05`，**漏检了 `right_offense > 15%`（`single_asset_caps.stock`）、`defensive > 20%`（`stock_defensive`）、`core_base > 45%`（`etf`）以及全账户国内权益总权重超限**。
- **整改要求**：
  1. 在 `evaluate_holding_stage` 中强制校核所有 `sleeve` 的单票硬上限：
     - `left_scout <= 0.05`
     - `right_offense <= universe.single_asset_caps.stock`（默认 `0.15`）
     - `defensive <= universe.single_asset_caps.stock_defensive`（默认 `0.20`）
     - `core_base <= universe.single_asset_caps.etf`（默认 `0.45`，进攻期 `0.50`）
     任一超限必须至少判处 `verdict_code = "TRIM"`（若已触发硬止损等更严条件则为 `"EXIT"`）并在 `reasons` 中写明超限比例。
  2. 在 `audit_all_holdings` / `HoldingsConfig` 中校验桶级上限（`bucket_caps`）、国内总敞口上限及 `sum(weight_pct) + cash_pct` 闭合性（偏离 `1.0` 超 `0.015` 给出账本未闭合警告）。

### 3. `D-05` 切除周报“黄金/纳指跌破单根 `MA60` 立即 `EXIT`”的负收益互搏规则
- **问题定位**：`tools/weekly_review.py:183` 硬编码 `pos.ts_code in {"518880.SH", "513100.SH"} and above_ma60 is False -> EXIT`，与 `dual_core.py` 的 `{40, 80, 120, 200}` 多周期平滑得分在 11 年里冲突 **768 天（28.8%）**，实测每年损失 `-1.45%` 年化收益、最大回撤恶化 `-1.53%`、换手暴增 `+68%`。
- **整改要求**：
  - 删除 `518880.SH / 513100.SH` 跌破单根 `MA60` 即 `EXIT` 的硬编码分支；改为直接读取当日五维面板中的 `S_gold` / `S_ndx` 与 `dual_core_allocation` 目标权重：仅当对应跨市场锚的多周期得分跌破 `global_conv_lo`（即双核底座目标权重归零 `<= 0.005`）时才判 `EXIT`，若目标权重显著低于当前持仓（差距 `>= rebalance_deadband`）则判 `TRIM`，实现**周报持仓判定与双核底座回测信号 0 天冲突**。

---

## RX-02：两融杠杆门禁防顶峰接盘重塑与真实杠杆/保险丝回测落地（覆盖 `D-03`, `D-04`）

### 1. `D-03` 重构 `margin_gate` 封堵史诗脉冲顶开融惨案
- **问题定位**：`tg/kernel/regime.py:707` 在 `S_brake < 0.05 and S_trend >= 0.45 and S_odds >= 0.40 and S_style >= 0.50` 时开启 `ALLOWED_STOCK_ALPHA`。实测其在 **`2021-02-08`**（开启后 20D 创业板暴跌 `-19.34%`）、**`2024-10-08`**（924 开盘最高点当天！开启后 20D 暴跌 `-10.21%` / 60D `-16.02%`）、**`2025-03-13`**（开启后 20D 暴跌 `-11.06%`）亮绿灯，13 次开闸后 60D 创业板中位收益为负（`-2.53%`，胜率 `46.2%`）。
- **整改要求**：
  1. 在 `compute_four_factor_frame`（以及历史时间序列层面融合 `nt_cooling_alert`）中为 `ALLOWED_STOCK_ALPHA` 增加**反脉冲过热与高波追高锁**（严禁写死具体日期！必须使用通用量价波动特征）：
     - **短期暴涨乖离熔断**：当创业板或沪深 300 近 10D/20D 暴涨过快，或相对 `MA60` 正向乖离过大（如 `cyb / cyb_ma60 - 1 >= 0.12~0.15` 或 `cyb_ret20 >= 0.15`）时，属于脉冲高潮段，严禁新开/维持两融绿灯；
     - **成交热区与高波动禁融**：当全市场或 TMT 成交逼近高位热区（如 `amt_vs_peak >= 0.68` 或 `tmt_vs_peak >= 0.68`）或指数 20 日实现波动率历史分位过高（如 `vol_pct >= 0.80`）时，一票否决融资；
     - **赔率安全垫要求**：融资只允许在赔率仍有实质安全垫、趋势温和确立而非情绪喷发顶时开启。
  2. **验收底线**：在 2016–2026 全样本中，必须 100% 拦截 `2021-02-08..02-18` 与 `2024-10-08..10-18` 两大尖峰窗口；同时全样本仍保留不少于 `5` 次合理独立开闸窗口（禁止靠把条件设死成永远不开灯或 $N \le 2$ 逃避检验），且开闸事件后 60D 创业板与中证 500 中位数收益均必须 `> 0`。

### 2. `D-04` 在 `tg/kernel/backtest.py` 实装真实融资计息、维持担保比例与 `-10%` 先去杠杆保险丝
- **问题定位**：宪法第五/六条规定的 `7.0%` 融资利息、`130%` 维持担保比例强平校验与 `-10%` 组合净值回撤先去杠杆保险丝在 `tg/kernel/backtest.py` 中完全缺失。
- **整改要求**：
  1. 在 `BacktestCosts`（或新增 `MarginPolicy` 参数并保持默认无杠杆 `max_leverage: float = 1.0` 100% 向后兼容现有调用）中增加：
     - `max_leverage: float = 1.0`
     - `margin_annual_rate: float = 0.07`
     - `maintenance_margin_ratio: float = 1.30`
     - `deleverage_dd_fuse: float = 0.10`
  2. 在 `run_daily_backtest` 中：
     - 当 `max_leverage > 1.0` 且目标总权重 `sum(sig_w) > 1.0`（且未触发去杠杆锁）时，允许 `cash` 为负（负债 $D = -\min(0, \text{cash})$，但总持仓市值不得超过 `pv_exec * max_leverage`）；
     - 每日收盘当 `cash < 0` 时，按 `abs(cash) * (margin_annual_rate / 252)` 扣减真实融资利息并计入 `total_cost`（或 `total_margin_interest`）；
     - 计算维持担保比例 $\text{MCR} = \text{GrossMarketValue} / D$；一旦前一日收盘满足 ① 组合净值自历史峰值回撤 `<= -deleverage_dd_fuse`（如 `-10%`），或 ② $\text{MCR} \le \text{maintenance\_margin\_ratio}$，或 ③ 传入的 `margin_allowed` 序列转红灯，**次日开盘第一时间强制优先卖出资产清偿 100% 融资负债至 `cash >= 0`（杠杆回归 `<= 1.0x`）**，并在 `DailyBacktestResult` 中记录 `margin_interest_paid` 与 `forced_deleverage_events`（在冷却期内直至净值创新高或门禁重开前禁止重新加融）。

---

## RX-03：宏观五维温度计去赘肉、国家队规模比例化、版本统一与 QDII 溢价保护（覆盖 `D-06`, `D-08`, `D-09`, `D-10`, `D-11`）

### 1. `D-08` 剥离/重构 `S_trend` 在 A 股宽基上的滞后追高负贡献
- **问题定位**：消融实证显示，在 `compute_four_factor_frame` 中 `e_trend` 主导 `a_share_exposure` 导致在 A 股脉冲顶满仓、磨底期砍仓；直接去掉 `S_trend` 后双核超额夏普从 `+0.79` 升至 `+0.96`，纯 A 股超额夏普从 `+0.39` 升至 `+0.49`、纯 A 股最大回撤从 `-15.27%` 骤降至 `-10.19%`。
- **整改要求**：
  - 重构 `compute_four_factor_frame` 中的 `a_share_exposure` 合成机制：以**左侧赔率与缩量出清 `S_odds`** 定立基础逆向仓位底座，以**顶部拥挤背离刹车 `S_brake`** 做不对称削峰减仓，以**`S_style`** 驱动红利防守与成长进攻的内部切换；大幅压降 `S_trend` 对总仓位上限的追高放大权重（严禁在 `S_odds` 低迷、估值/成交偏热时仅凭 `S_trend` 高位把 A 股顶满 70%）。
  - **验收硬门槛**：
    - 剥离黄金与纳指后的**纯 A 股（70% 上限，闲置资金拿 1.8% 现金）** 2016–2026 全样本超额夏普 `>= +0.44`，纯 A 股最大回撤 `>= -13.5%`（即回撤幅度不超过 13.5%）；
    - 完整双核底座 2016–2026 超额夏普 `>= +0.82`，且 11 个单自然年最大回撤均 `>= -16.5%`；
    - 在 50~200 次 `±20%` 参数随机扰动下，新默认参数夏普分位不得超过 `85%`（严禁靠精调参数悬崖过关）。

### 2. `D-09` 第五维平准基金规模比例化与失效状态清理
- **问题定位**：`NT_HANDOFF_IGNITION`（60D 胜率 `20%`）与 `NT_DISTRIBUTING_INTO_RALLY`（60D 创业板反涨 `+8.86%`）信号反向；固定 `-800亿 / +300亿` 绝对金额随 ETF 总规模膨胀存在严重非平稳漂移；60D 申购成本线曾被向下击穿 `-16% ~ -18.9%`。
- **整改要求**：
  1. 在 `compute_national_team_frame` 与 `load_national_team_snapshot` 中计算被追踪宽基 ETF 篮子的总规模 `broad_total_aum_yi`，同时输出 20D/60D 净申赎占总规模比例 `broad_20d_aum_pct = broad_20d_yi / broad_total_aum_yi`；降温红灯 `nt_cooling_alert` 优先采用**规模占比阈值**（例如 `broad_20d_aum_pct <= -2.5%~-3.5%` 或结合规模自适应阈值，避免未来宽基规模翻倍后日常波动误触发 `-800亿`）；
  2. 废弃或重定义 `NT_HANDOFF_IGNITION`（不得将其作为右侧追涨信号）与 `NT_DISTRIBUTING_INTO_RALLY`（指数温和上涨中的小幅赎回不得定性为顶部派发警报）；
  3. 在晨报/周报文案与数据结构中明确标注：平准 60D/120D 申购 VWAP 仅作**中长期筹码成本参考（历史最大下穿幅度约 -16%~-19%），非短线刚性支撑底**。

### 3. `D-10`, `D-06`, `D-11` 清理 `core/v1` 四态冲突、收口场外宏观补丁与增加 QDII 溢价保护
- **整改要求**：
  1. **状态枚举统一**：让 `UniverseConfig`（`config/universe.yaml` 的 `state_domestic_caps` 与 `bucket_caps`）原生支持 `core/v2` 的五态枚举（`bull_expansion`, `selective`, `climax_brake`, `high_odds_bottom`, `bear_defense`，同时在 `BucketCap.for_state` 中保留对旧四态名称的兼容映射以免破坏历史契约测试），并在 `role_rotation.py` 中移除负贡献的 `ignition_offense_boost` 追高放大；
  2. **消灭未回测的周报宏观口头改口**：`weekly_review.py` 中的总仓位建议必须与回测验证过的内核目标仓位（经 `D-01` 账户协调后）严格一致，不得再用一段从未进入回测的 $N=1$ `if tail_red:` 文案口头推翻第一屏底座配比（`compute_global_tail_risk` 仅作为客观外部利率/跨市场背景指标展示，或将其连续化并正式纳入回测验证）；
  3. **QDII 场内溢价保护**：在 `etf_bar` 拉取或 `dual_core` / 晨报周报检查中，记录或核查 `513100.SH` 相对最新已知官方单位净值（IOPV/NAV）的溢价率；当场内溢价率过高（如 `>= 7%`）时禁止新开/追买纳指 ETF 仓位并给出溢价风险警示。

---

## RX-04：晨报/周报个股规则祛幻大清洗、PIT 历史股本修正与无偏池双盲校准（覆盖 `D-07`, `D-12`, `D-13`, `D-14`）

### 1. `D-07` & `D-12` 摘除晨报高频选股噪音与无偏池证伪的筹码/声呐机械扳机
- **问题定位**：在 140 股无偏对照池（11,989 样本）上，`select_daily_spotlight`（20D 超额 `+0.02%`, $t=0.03$）、`<15% 真缩干`（`+0.27%`）、`20D 脱钩领跌`（`+0.41%`）、`AVWAP60`（`+0.02%`）、`放量破 MA20 次日离场`（卖后 20D 反弹 `+1.77%`！）、`偏离成本 +22% 机械减仓`（龙头池卖后 20D 续涨 `+7.25%`！）全部失效或反向。
- **整改要求**：
  1. **每日 09:00 晨报（`tools/daily_briefing.py`）瘦身聚焦**：移除诱导散户高频换手的“今日值得关注的精选个股 Top 6”荐股模块！晨报严格聚焦三件事：**① 五维温度计与全账户统一仓位底座（含持仓对账）；② 当前实盘持仓（`holdings.yaml`）止损/风控预警；③ 隔夜重大变化（宏观变灯 + L2 重大公告事实核验）**。把个股基本面赔率观察统一收归低频的**周度复盘（`weekly_review.py`）**。
  2. **修正周报（`tools/weekly_review.py`）持仓与条件单恶法**：
     - 废除 `evaluate_holding_stage` 中 **`放量破 20 日线派发 -> EXIT`**（实证实为恐慌洗盘底割肉）与 **`vs_avwap >= 22.0 -> TRIM`**（实证过早卖飞大主升浪）；个股离场/减仓应依托 **硬止损线 / 移动回撤止盈保护（如自波段高点回撤保护）/ 年线+基本面双破 / 单票与桶上限越界 / L2 基本面证伪红线**；
     - 废除把 `<15% 250D量分位` 当作独立左侧抄底触发器的逻辑；
     - 将 `20D 独立脱钩声呐` 从机械 `EXIT` 扳机降级为 **L2 事件排查线索**（仅提示核查是否有未披露基本面恶化，不单独触发机械清仓）。

### 2. `D-14` 根治历史股本穿越失真与主观拍脑袋 `term_pe`
- **问题定位**：`load_total_shares` 用 2026 静态总股本乘历史未复权原价，导致 40% 历史截面 PE 失真超 20%（最高 683.9%）；逐股手填 `term_pe` 浮动 `±20%` 即导致 `37.3%` 样本赔率跳变。
- **整改要求**：
  1. **严格 PIT 历史股本/市值计算**：计算任意截面 `as_of` 的市值与扣非 PE 时，优先使用 PIT `equity_valuation_daily.total_mv` 或历史 `outstanding_share`；若回退使用最新总股本锚，**必须按复权因子比例修正历史除权送转股本变动**：`pit_shares_t = latest_total_shares * (adj_factor_latest / adj_factor_t)`（注意除权送转 10送10 时 `adj_factor_latest / adj_factor_t == 2.0`，历史股本为当前的 `1/2` -> 即 `latest_total_shares / (adj_factor_latest / adj_factor_t) == latest_total_shares * (adj_factor_t / adj_factor_latest)`，请务必用拆分算例单元测试验证：`市值_t = raw_close_t * pit_shares_t == adj_close_t * (latest_total_shares / adj_factor_latest)` 在纯送转拆股前后市值连续无跳变！）；
  2. **客观化 `term_pe` 定锚**：废除依赖人工主观逐股钦定 `term_pe` 的主路径，改为由 PIT 财务质量指标（如 TTM 毛利率、ROE、收现比 `OCF/NP`、营收稳健度）通过透明确定性公式映射在合理区间 `[12.0, 28.0]` 内（`universe.yaml` 中的 `term_pe` 仅可作为受限微调上限或对照参考，不得拍出 35x+ 泡沫终值）。

### 3. `D-13` 重构物理排雷规则并通过 140 股无偏对照池双盲检验
- **问题定位**：无偏池实测仅 `0 <= OCF/NP < 0.35` 显著跑输（`+0.07%/20D`），静态单季 `AR/Rev >= 40%` 与 `inv_days >= 350` 因 ToB Q1–Q3 季节性与长周期设备天然高存货而毫无负超额区分度，且创新药 BD 首付款 `mirage` 被误混入暴雷。
- **整改要求**：
  1. 将 `evaluate_minefields` 拆分为两类明确隔离的标签：
     - **`minefield_flags`（真财务恶化排雷，一票否决买入）**：
       - **现金流枯竭雷**：`TTM 扣非净利 > 0` 但 `TTM OCF < 0` 且收现严重恶化，或 `0 <= TTM_OCF / TTM_NP < 0.35`；
       - **主营失速亏损雷**：`TTM 扣非净利 <= 0` 且营收同比下滑（`rev_yoy < 0`）；
       - **应收/存货同比恶化双杀雷**：不再仅凭静态单季 `AR/TTM_Rev >= 40%` 或 `inv_days >= 350` 误杀正常季节性企业，而是要求**高水位叠加同比显著恶化**（例如 `AR/TTM_Rev >= 35%` **且** 较去年同期同季 `Δ(AR/TTM_Rev)_YoY >= +8%` 或应收增速超营收增速 `+25pct` 并伴随毛利率同比下滑；存货同理要求高水位 + 周转同比显著恶化 + 毛利率下滑）。
     - **`valuation_anomaly_note`（估值口径异象提示，不混同于财务暴雷）**：将 `detect_mirage_pe`（一次性 BD 首付款或非经常损益异象）单独标记为估值口径提示，避免把创新药重大 BD 出海首付款当成财务地雷排掉。
     - **接口兼容性提示**：`prosecutor` 在对照池检验中会通过 `inspect.signature(evaluate_minefields)` 自动传入 `evaluate_minefields` 声明的可选关键字参数（支持 `rev_yoy`, `ded_yoy`, `gm`, `d_gm_yoy`, `ar_rev_yoy_chg`, `inv_days_yoy_chg`, `sub_fin`），请在 `tools/stock_health_board.py:evaluate_minefields` 中为新增参数设置默认值 `= None` 以保持向后兼容。
  2. **无偏对照池硬门禁**：在 140 股无偏对照池 2019–2026 历史截面上，触发新 `minefield_flags` 的样本组未来 60D 等权平均超额收益必须显著低于干净组（`clean_ex60 - minefield_ex60 >= 0.8%`），且优选质量赔率组（干净 + 客观 Mauboussin 时间赔率 + 稳健成长）60D 超额收益必须高于池等权基准。

---

## RX-05：PIT 数据管道静默失真清零、连续性审计与财报入库（覆盖 `D-17`）

1. **修复 `densify_adj_factor` `MergeError` 并禁止 `get_equity_bars_adjusted` 静默回退未复权价格**：
   - 在 `tg/ingest/live.py:densify_adj_factor` 中，合并前统一将 `trade_date` 显式转换为 `pd.to_datetime(...).dt.normalize().astype("datetime64[ns]")`，确保跨 DuckDB/Pandas 版本零 `MergeError`；
   - 在 `tg/api/market.py:get_equity_bars_adjusted` 中，新增关键字参数 `allow_unadjusted: bool = False`；当默认 `allow_unadjusted=False` 且请求的股票在 `adj_factor` 表中完全无记录（`factors.empty` 或某 `ts_code` 全缺失）时，**必须显式抛出 `RuntimeError`（提示先运行 `tg data ingest --dataset adj_factor`）**，严禁静默填 `1.0` 伪造复权价！
2. **修复 `margin_daily` 2000 行截断**：
   - 在 `tg/ingest/sources/akshare_source.py:fetch_margin_sse` / `fetch_margin_daily` 中，当 `[start, end]` 跨度超过 730 天时自动按 2~3 年一段循环分段拉取、拼接并按 `(exchange, trade_date)` 去重，确保单次运行 `tg data ingest --dataset margin_daily --start 2015-01-01` 即可完整拉齐 2015–至今约 2,900+ 行记录。
3. **清理 `tg/ingest/live.py` Tushare 死代码与免 Token 日历构建**：
   - 将 `if dataset == "trading_calendar": return {dataset: rebuild_calendar(store, dry_run)}` 移至 `TushareSource()` 实例化**之前**（无 `TUSHARE_TOKEN` 也能正常构建日历）；
   - 删除 `live.py` 中重复的第二处 `if dataset == "equity_bar":` 死代码及对 `TushareSource` 未实现方法的错误调用（若 `source="tushare"` 请求了仅 AKShare 支持的数据集，抛出清晰的 `ValueError` 或显式回退说明）。
4. **增强 `tg/kernel/audit.py` 历史覆盖与断档检测**：
   - 为核心日频时间序列表（`index_daily_bar`, `industry_price_daily`, `etf_bar`, `equity_bar`, `margin_daily`）检查最早事件日 `min_event` 与最大内部相邻交易日断档 `max_gap_days`；若 `margin_daily` 最早日期晚于 `2016-01-01` 或内部出现 `> 25` 个自然日非节假日断档，`status` 必须标为 `"truncated"` 或 `"gapped"` 而非 `"ok"`。
5. **消灭 `tools/` 裸 SQL 与硬编码盘符路径**：
   - 将 `tools/daily_briefing.py` 与 `tools/weekly_review.py` 中所有 `store.query(...)` 裸 SQL 全部替换为 `tg/api/*` 下的强类型 PIT 查询函数（强制走 `asof_predicate`）；
   - 修复 `tools/weekly_review.py` 中硬编码的 `C:/workspace/TradingGod` 路径；
   - 将核心季报排雷指标与历史股本逐步收编或同步映射至 DuckDB PIT 表。

---

## RX-06：L2 公告翻页防漏与红线联动、调度现代化及无偏进化门禁（覆盖 `D-15`, `D-16`, `D-18`）

1. **`tools/event_monitor.py` 公告翻页防挤出与严格 `--as-of` 时间锁**：
   - `fetch_universe_notices` 必须支持翻页循环（`page_index = 1, 2, ... max_pages` 直至当页最早公告日期 `< start_d` 或列表为空），防止季报高峰期 20 股 60 条上限把前几日重大公告挤出漏抓；
   - 修正 `end_d = as_of_date + timedelta(days=1)` 的历史回放前视泄漏：当显式传入历史 `as_of_date < date.today()` 时，仅允许纳入 `display_time <= f"{as_of_date.isoformat()} 23:59:59"`（或盘前复盘时间点前已公开）的公告，绝不允许在回放 T 日时看到 T+1 日晚间才发布的公告；
   - 当前持仓股（`holdings_codes`）的所有重大风险公告不得被 `max_events=6` 截断丢弃。
2. **L2 红线结论联动持仓审计与 DuckDB `evidence` 表**：
   - 将 L2 核验结果同步写入 DuckDB `evidence` 表（携带 `event_time`, `knowledge_time`）；
   - `tools/weekly_review.py:audit_all_holdings` 读取近 7 日 L2 核验日志/表：若某实盘持仓股存在 `redline_status == "触发红线"`，持仓阶段判定不得给出普通 `✅ 继续持有 (HOLD)`，必须至少升级为 `HOLD_TIGHT_STOP` 或 `EXIT` 并在数据依据中附上 L2 红线事实摘要。
3. **调度、风控与自进化闸门对齐 `core` 主线**：
   - 更新 `tg/kernel/risk.py`、`tg/agents/backoffice/performance_attribution.py` 与 `tg/scheduler/jobs.py`，使其原生支持 `core` 交易台以及晨报增量同步/生成链路；
   - 更新 `tg/evolution/gates.py` 与 `tg/evolution/loop.py`，兼容日频评估结果（从 `oos.days / 5.0` 自动折算等效周数 `weeks`，不再因日频回测无 `weeks` 字段而算出 `deflated = -1.0` 误拒所有 `core` 实验！）。
