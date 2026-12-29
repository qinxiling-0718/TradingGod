# TradingGod 24×7 云服务器部署指南（阿里云 ECS / 轻量应用服务器）

> **核心优势**：`tools/daily_briefing.py` 与 `tools/weekly_review.py` 均为 **100% 确定性纯 Python 脚本**，在云端通过 Linux 原生 `crontab` 定时运行并直推飞书 Webhook，**零 LLM Token 消耗、电脑关机不中断、全自动跳过 A 股法定节假日**。

---

## 一、服务器选型建议（避坑要点）

| 项目 | 推荐配置 | 选型理由 |
|---|---|---|
| **地域（关键！）** | **中国大陆节点（杭州 / 上海 / 北京 / 深圳）** | 直连新浪、东财、上交所/深交所数据源稳定且不封 IP；海外节点拉取 A 股公开接口易超时或被拦截。 |
| **实例规格** | **2核 4G 内存 + 40G SSD**（Ubuntu 22.04 / 24.04） | 轻量应用服务器约 ¥50–150/年；DuckDB + 41 股增量同步仅占 `<500MB` 内存，留足余量给后续自动化 Agent / 飞书双向机器人。 |
| **系统时区** | **`Asia/Shanghai` (CST +08:00)** | 确保 `crontab` 09:00 / 20:00 与 A 股交易日判断完全对齐北京时间。 |

---

## 二、5 分钟上线步骤

### 1. 初始化环境与拉取代码
```bash
# 锁定北京时区
sudo timedatectl set-timezone Asia/Shanghai

# 安装 uv (Python 包管理器)
curl -LsSf https://astral.sh/uv/install.sh | sh
source $HOME/.local/bin/env

# 克隆仓库并安装依赖
mkdir -p /opt && cd /opt
git clone https://github.com/qinxiling-0718/TradingGod.git
cd /opt/TradingGod
uv sync
```

### 2. 同步本地历史库、缓存与密钥（在本地 Windows PowerShell 执行）
把本地已有 11 年历史数据的 `trading_god.duckdb`、PIT 季报缓存和飞书 `.env` 一次性 `scp` 上云（省去云端全量回补时间）：
```powershell
# 替换 <SERVER_IP> 为你的阿里云公网 IP
scp c:\workspace\TradingGod\.env root@<SERVER_IP>:/opt/TradingGod/.env
scp c:\workspace\TradingGod\data\trading_god.duckdb root@<SERVER_IP>:/opt/TradingGod/data/trading_god.duckdb
scp -r c:\workspace\TradingGod\data\cache root@<SERVER_IP>:/opt/TradingGod/data/
```
*(若后续你在本地更新了真实持仓 `config/holdings.yaml`，直接 `git push` 并在云端 `git pull` 或 `scp` 同步即可。)*

### 3. （可选）开启 L2 隔夜公告与异动核验哨兵（DeepSeek API）
在云端 `/opt/TradingGod/.env` 中追加一行（大陆节点直连 `api.deepseek.com`，无需代理）：
```bash
DEEPSEEK_API_KEY=sk-你的DeepSeek密钥
# 可选默认即可：
# DEEPSEEK_MODEL=deepseek-chat
```
- **触发机制**：先由零 Token 规则过滤 41 股隔夜重大公告（业绩预告/合同/调研纪要/解禁减持回购/监管问询）与 20D 脱钩领跌警报；**无重大事件时不调 API**，有事件时仅单次批量调用（约 ¥0.01/天）。
- **容错隔离**：DeepSeek 超时或额度耗尽时自动静默降级为“仅展示官方公告原文标题”，绝不阻塞 09:00 L1 晨报准点推送。
- **零成本演练（0 Token）**：
  ```bash
  uv run python tools/event_monitor.py --as-of 2026-12-29 --dry-run
  ```

### 4. 云端连通性测试
```bash
cd /opt/TradingGod
uv run python tools/daily_briefing.py --test-feishu
uv run python tools/daily_briefing.py --sync --force --send-feishu
```

### 5. 配置原生 Linux `crontab`（工作日 09:00 日报 + 周日 20:00 周报）
运行 `crontab -e`，粘贴以下三行并保存：
```cron
CRON_TZ=Asia/Shanghai

# 每个工作日 09:00 推送极简日报（自动跳过中国股市法定节假日）
0 9 * * 1-5 cd /opt/TradingGod && /root/.local/bin/uv run python tools/daily_briefing.py --sync --send-feishu >> /var/log/tradinggod_daily.log 2>&1

# 每周日 20:00 推送深度周报（含本周复盘 + 大节点维度 + 持仓阶段判定 + 下周精确条件单）
0 20 * * 0 cd /opt/TradingGod && /root/.local/bin/uv run python tools/weekly_review.py --sync --send-feishu >> /var/log/tradinggod_weekly.log 2>&1

# 每月 1 日 21:00 刷新一次全池东财最新 PIT 季报与股本缓存（季报季4/8/10月也可手动执行 --refresh-fin）
0 21 1 * * cd /opt/TradingGod && /root/.local/bin/uv run python tools/stock_health_board.py --refresh-fin >> /var/log/tradinggod_fin.log 2>&1
```

### 5. 日常日志排查
```bash
tail -n 50 /var/log/tradinggod_daily.log
tail -n 50 /var/log/tradinggod_weekly.log
```
