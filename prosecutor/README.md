# TradingGod 方法论有效性与独立性检察官 (`prosecutor`)

`prosecutor/` 是完全站在**真金白银使用者（独立风控与资金委托人）**视角构建的独立审计与证伪子系统。
它对 `tg/` 与 `tools/` 保持**只读取证、零侵入修改**，以便上游策略更新后随时运行全套交叉质询与统计测谎。

## 核心命令

```bash
# 1. 构建/刷新零后见之明的 IPO 时序等距分层对照股票池 (140 股日线复权 + 东财 PIT 季报)
uv run python -m prosecutor build-control

# 2. 日常/周常实时第二意见质询官（每次查看晨报、周报或更新 config/holdings.yaml 后必跑）
uv run python -m prosecutor check --as-of 2026-12-30

# 3. 运行全量历史实证大庭审（按 卷宗3 -> 卷宗1 -> 卷宗2 顺序出具完整裁决书）
uv run python -m prosecutor trial --as-of 2026-12-30
```

## 三大审判卷宗

1. **卷宗 3（`dossier3_reports.py`，第一优先级）**：针对每日晨报（`tools/daily_briefing.py`）、每周深度周报（`tools/weekly_review.py`）与个股体检看板（`tools/stock_health_board.py` v3.0）：
   - 量化 `core/v2`、`core/v1` 与周报口头补丁之间的仓位指令冲突率，并将全球尾险砍仓、周报 `MA60` 离场、第五维平准基金降温清仓真实塞入 T+1 回测核算净影响；
   - 对宏观红灯与第五维平准基金状态执行**去重叠真实独立事件数 $N$ 尸检**及五大宽基申购成本线穿仓深度检验；
   - 在 **【2026 年底钦定 41 股池】vs【140 股零后见之明无偏对照池】** 上对 17 条个股选股/筹码/声呐/排雷/Mauboussin 规则做非重叠 20D/60D 双盲历史检验；
   - 对当前最新报告与 `config/holdings.yaml` 出具实时违约与冲突质询单。
2. **卷宗 1（`dossier1_attribution.py`）**：双核底座收益归因剥离（A 股 vs 黄金/纳指搭便车占比）、零智商静态基准对决、1,000 次分块自助法随机择时相位测谎（Block-Bootstrap Placebo $p$-value）及海外零超额压力测试。
3. **卷宗 2（`dossier2_overfit.py`）**：四因子逐一消融（同时对比双核总账与纯 A 股真账）、200 次 `±25%` 16 参数联合蒙特卡洛扰动酷刑测试，以及 2005 泡沫估值锚 vs 2014 对齐锚偏差检验。
