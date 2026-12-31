# TradingGod 方法论有效性与独立性检察官 (`prosecutor`)

`prosecutor/` 是站在**真金白银使用者（独立风控与资金委托人）**视角构建的独立方法论证伪、归因测谎与整改验收子系统。
它对 `tg/` 与 `tools/` 保持**只读取证、零侵入修改**。

> **致整改执行端 Agent**：请直接阅读完整整改规范 **[prosecutor/REMEDIATION_SPEC.md](REMEDIATION_SPEC.md)**（涵盖 `RX-01` ~ `RX-06` 共 18 项确诊问题与验收红线），施工过程中**严禁修改 `prosecutor/` 与 `tests/test_prosecutor.py`**。

## 核心命令

```bash
# 1. 构建/刷新零后见之明的 IPO 时序等距分层对照股票池 (140 股日线复权 + 东财 PIT 季报)
uv run python -m prosecutor build-control

# 2. 整改处方自动化验收化验单（逐项核验 RX-01 ~ RX-06 共 12 大核心机器门禁，加 --strict 未全过返回码 1）
uv run python -m prosecutor recheck --as-of 2026-12-30

# 3. 日常/周常实时第二意见质询官（核查当日晨报/周报冲突与 config/holdings.yaml 越线）
uv run python -m prosecutor check --as-of 2026-12-30

# 4. 运行全量历史实证大庭审（按 卷宗3 -> 卷宗1 -> 卷宗2 顺序出具完整裁决书）
uv run python -m prosecutor trial --as-of 2026-12-30
```

## 关键文件导览

- `REMEDIATION_SPEC.md`：**全量 8 大场景、18 项病灶（`RX-01` ~ `RX-06`）代码级整改规范与反作弊/防过拟合准则**；
- `BASELINE_DIAGNOSIS.md`：**整改前全量实证基线诊断快照**（供整改后 `git pull` 对比前后各项指标改善幅度）；
- `recheck.py`：`RX-01` ~ `RX-06` 12 项自动化机器复查门禁；
- `dossier3_reports.py`：每日晨报、每周周报、场外补丁与 17 条个股规则在【钦定 41 股】vs【140 股无偏对照池】双盲庭审；
- `dossier1_attribution.py`：双核底座收益归因剥离、零智商静态基准擂台、1,000 次分块随机相位测谎与海外零超额压力测试；
- `dossier2_overfit.py`：四因子逐一消融、200 次 `±25%` 全参数蒙特卡洛联合扰动酷刑与 2005 泡沫估值锚检验；
- `control_pool.py`：零后见之明的 IPO 代码等距分层抽样对照库构建器（落盘至 `data/prosecutor_control.duckdb`）。
