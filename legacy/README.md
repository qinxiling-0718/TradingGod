# legacy/ — 历史遗留方法论隔离区（只读归档）

本目录完整隔离保存了第一代 TradingGod（2026-05 ~ 2026-06 及 2026-12 过渡周期模块）的历史代码：

- **已废弃/隔离的旧方法论**：`factors/`、`analysis/`、`backtest/`、`knowledge/`、`cycle/`、`scripts/`、`notebooks/`、`reports/`、`data_sources/`、`data_store/`。
- **硬隔离守卫**：`tests/test_legacy_import_guard.py` 通过 AST 扫描强制禁止 `tg/**` 导入本目录任何模块。

## 已抽离复用的通用数据基建

以下与方法论解耦的通用数据采集/研报能力，已重构并迁入 `tg/ingest/` 作为公共基建复用：

- 行情、复权、ETF 含分红总收益复权、31 申万一级行业、两融、利率、财报与一致预期：`tg/ingest/sources/akshare_source.py`、`tg/ingest/sources/tushare_source.py`、`tg/ingest/live.py`
- 个股券商研报拉取与关键词检索：`tg/ingest/reports.py`（统一 CLI：`uv run tg data reports <code>`）
- 国内宏观指标（PMI / M2 / 社融 / CPI / PPI 等）拉取：`tg/ingest/macro.py`

请勿修复或直接运行本目录下的旧方法论脚本；如需参考历史逻辑，仅作只读对照。
