# TradingGod 整改前全量实证基线诊断档案（`BASELINE_DIAGNOSIS.md`）

> **档案用途**：本文件固化记录了上游 `TradingGod` 在 `master @ 2c20440` 状态下、基于 **2016–2026 全量 PIT 数据库** 与 **140 只零后见之明 IPO 等距分层无偏对照股票池** 的完整基线诊断数据与 `0/12` 初始验收结果，供整改执行端对照施工，以及供 `prosecutor` 在拉取整改提交后逐项核验前后改善幅度。

---

## 一、整改前 `prosecutor recheck` 12 项门禁基线（0 / 12 通过）

| 处方组 | 化验项 ID | 状态 | 整改前基线实测明细 |
| :---: | :--- | :---: | :--- |
| **RX-01** | `RX01_A_Holdings_Cap_Enforcement` | ❌ FAIL | `right_20%=HOLD, def_26%=HOLD, left_10%=TRIM`（漏检右侧>15%与防守>20%） |
| **RX-01** | `RX01_B_Zero_Global_MA60_Conflict` | ❌ FAIL | `When DualCore target=25% (S_ndx=0.65) & above_ma60=False -> verdict=EXIT`（历史互搏 768~906 天） |
| **RX-01** | `RX01_C_Unified_Account_Budget_Closure` | ❌ FAIL | 缺失 `reconcile_account_allocation`（ETF底座与个股卫星一女二嫁，总敞口超 100%） |
| **RX-02** | `RX02_A_MarginGate_Blocks_Blowoff_Tops` | ❌ FAIL | `2021-02_green=True, 2024-10-08_green=True, n_episodes=13, ChiNext_60d_median=-2.53%` |
| **RX-02** | `RX02_B_Backtester_Margin_And_Deleverage_Fuse` | ❌ FAIL | `BacktestCosts / run_daily_backtest` 完全缺失融资计息、强平与 `-10%` 去杠杆保险丝 |
| **RX-03** | `RX03_A_Pure_AShare_Uplift_And_HeartLung_Guard` | ❌ FAIL | `pureA_ExSharpe=+0.389 (req >=0.44), pureA_MaxDD=-15.27% (req >=-13.5%), dualCore_ExSharpe=+0.787 (req >=0.82)` |
| **RX-03** | `RX03_B_NT_AUM_Scaling_And_Unified_Regimes` | ❌ FAIL | `universe_v2_5states=False, nt_has_aum_pct_col=False, handoff_chase_retired=False` |
| **RX-04** | `RX04_A_Daily_DeNoised_And_Weekly_AntiWhipsaw` | ❌ FAIL | `daily_no_spotlight_picks=False, highvol_break_ma20_verdict=EXIT, +25%_avwap_verdict=TRIM` |
| **RX-04** | `RX04_B_PIT_Shares_And_Unbiased_Minefield_Edge` | ❌ FAIL | `has_pit_share_fix=False, control140_clean_ex60=+1.72% vs minefield_ex60=+1.90% (spread=-0.18%, req >=+0.80%)` |
| **RX-05** | `RX05_A_AdjFactor_Merge_And_No_Silent_Unadjusted` | ❌ FAIL | `raised_on_missing_adj=False, mixed_dtype_merge=MergeError (<M8[us]> vs <M8[s]>)` |
| **RX-05** | `RX05_B_MarginChunk_AuditTruncation_ZeroRawSQL` | ❌ FAIL | `margin_chunked=False, audit_catches_truncation=False, live_equity_bar_branches=3, raw_sql=5处, hardcoded_paths=1处` |
| **RX-06** | `RX06_A_L2Pagination_RedlineLink_And_CoreGates` | ❌ FAIL | `l2_paginated=False, l2_no_t1_leak=False, weekly_links_l2_redline=False, evo_supports_daily_core=False, risk_has_core=False` |

---

## 二、三大卷宗核心基线统计数据（截至 2026-12-30）

### 1. 卷宗 3：每日晨报、每周周报与个股规则双盲基线
- **模块冲突与周报负收益补丁**：
  - `core/v2` vs `core/v1` 国内仓位分歧 `>=20%` 天数：**`993` 天（`37.2%`）**；
  - `core/v2` 持有黄金/纳指 ETF `>5%` 而周报判 `MA60` 下方立即 `EXIT` 的互搏天数：**`768` 天（`28.8%`）**；
  - 将周报 `MA60 EXIT` 塞入回测：全样本年化从 **`+11.97%` 跌至 `+10.52%`**，超额夏普从 **`+0.79` 跌至 `+0.70`**，最大回撤从 **`-15.90%` 恶化至 `-17.43%`**，换手从 **`3.15x` 升至 `5.30x`**。
- **宏观红灯、两融绿灯与第五维国家队去重叠真实独立事件数 $N$**：
  - `TAIL_RISK_RED`：76 天实为 **$N=1$ 次独立事件**（仅 2026 下半年单样本）；`TAIL_RISK_CAUTION`（$N=22$）触发后 60D 创业板均值 **`+4.88%`**；
  - `ALLOWED_STOCK_ALPHA`（两融绿灯，$N=13$）：竟在 **`2021-02-08`**（后 20D 创业板 `-19.34%`）与 **`2024-10-08`**（后 20D `-10.21%` / 60D `-16.02%`）顶峰开闸，13 次开闸后 60D 创业板中位收益 **`-2.53%`（胜率 `46.2%`）**；
  - `CORE_V1_IGNITION_TRIGGER`（$N=21$）：触发后 20D 沪深300 **`-0.18%`（胜率 `38%`）**；
  - `NT_HANDOFF_IGNITION`（$N=5$）：触发后 60D 沪深300 **`-1.28%`（胜率 `20%`）**；`NT_DISTRIBUTING_INTO_RALLY`（$N=6$）后 60D 创业板反涨 **`+8.86%`**；`NT_COOLING_EXIT`（$N=5$）后 60D 沪深300 **`-4.37%`（胜率 `20%`）**；
  - 平准五大宽基 60D 申购成本线历史最大向下击穿幅度：沪深300 **`-7.77%`**、中证500 **`-13.39%`**、创业板 **`-16.17%`**、中证1000 **`-16.58%`**、科创50 **`-18.85%`**。
- **17 条个股规则在【钦定 41 股池】vs【140 股无偏对照池】20D 非重叠超额（vs 中证500）**：
  - 池等权基准 `00_Pool_Baseline_All`：钦定池 **`+2.68%/20D` ($t=+5.50$)** vs 无偏池 **`+0.79%/20D` ($t=+1.87$)**（事后选股幸存者偏差虚增约 **`+23.8%/年`**）；
  - `01_Daily_Brief_Spotlight`（晨报精选）：无偏池 **`+0.02%/20D` ($t=+0.03$, 胜率 `50%`)**；
  - `02_UltraDry_Washout_Lt15Pct`（`<15%`真缩干）：无偏池 **`+0.27%/20D` ($t=+0.41$)**；
  - `03_Sonar_Decoupled_Drop`（20D脱钩领跌）：无偏池 **`+0.41%/20D` ($t=+0.63$)**；
  - `06_Above_AVWAP60` vs `07_Above_MA60`：无偏池 **`+0.02%` vs `+0.08%`**；
  - `08_Clean_Trend_Chip_Art4`：无偏池 **`-0.38%/20D` ($t=-0.51$)**；
  - `09_缩量破MA20(不卖)` vs `10_放量破MA20(离场)`：无偏池 **`+0.11%` vs `+1.77%`**（放量急跌次日割肉反向卖在反弹底）；
  - `11_Weekly_Trim_Ge22Pct`：钦定龙头池卖后 20D 续涨 **`+7.25%` ($t=+3.49$)**；
  - 无偏池排雷子项拆分：唯 `0 <= 收现比 < 0.35` 显著跑输（20D **`+0.07%`** / 60D **`+0.72%`**），静态单季 `软件应收>=40%`（20D `+0.97%` / 60D `+2.38%`）与 `存货>=350天`（`+0.93%` / `+1.70%`）无静态排雷区分度，创新药一次性 BD 首付款 `mirage` 60D 反涨 **`+7.16%`**；
  - 静态 2026 总股本回溯导致核心池 **`40.0%`** 历史截面 PE 失真 `>20%`（最高 `683.9%`）；`term_pe ±20%` 浮动导致 **`37.3%`** 样本赔率评级跳变。

### 2. 卷宗 1：双核底座归因剥离与笨基准对照基线
- **收益拆解（2016–2026）**：A 股四宽基贡献 **`+5.08%/年`（`39.8%`）**，**黄金 + 纳指贡献 `+7.32%/年`（`57.3%`）**；
- **零智商事前固定比例 `40%A股 + 25%纳指 + 25%黄金 + 10%现金`**：年化 **`+10.90%`**、超额夏普 **`+0.81`**、最大回撤 **`-15.54%`**、年换手 **`0.16x`**（夏普与回撤均略优于原 `core/v2` 的 `+0.79` / `-15.90%` / `3.15x`）；
- **纯 A 股剥离（70%上限，闲置拿 1.8% 现金）**：年化 **`+5.56%`**、超额夏普 **`+0.39`**、最大回撤 **`-15.27%`**（优于同等静态 A 股仓位的 `+2.91%` / `+0.17%`，1,000 次分块随机相位测谎 $p = 0.061$）。

### 3. 卷宗 2：四因子消融与 200 次 ±25% 参数扰动基线
- **删除 `S_trend`（右侧慢趋势）后**：双核年化升至 **`+12.70%`**、超额夏普从 **`+0.79` 跃升至 `+0.96`**；纯 A 股超额夏普从 **`+0.39` 升至 `+0.49`**，纯 A 股最大回撤从 **`-15.27%` 骤降至 `-10.19%`**（证实 `S_trend` 在 A 股宽基上滞后追高杀跌）；
- **删除 `S_brake`**：双核夏普跌至 `+0.70`；**删除 `S_style`**：双核年化跌至 `+10.72%`；**删除 `S_odds`**：纯 A 股最大回撤恶化至 `-17.48%`；
- **200 次 `±25%` 16 参数联合随机扰动**：双核超额夏普 `[P05, P50, P95] = [0.692, 0.768, 0.860]`（默认参数居 `49.5%` 分位，局部平坦无尖峰作弊）。
