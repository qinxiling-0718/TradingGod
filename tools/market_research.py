"""Render the research section for the local daily brief or run a dated replay."""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import duckdb

from tools.market_discovery import WINDOWS, research
from tools.market_history import CACHE, HISTORY, REPLAYS, ROOT, load_history


def labels(as_of):
    """Display-only. No security master, portfolio or theme is passed to discovery."""
    try:
        with duckdb.connect(str(ROOT / "data" / "trading_god.duckdb"), read_only=True) as db:
            return dict(db.execute(
                """select ts_code, name from security_master
                   where event_time <= ? and knowledge_time < ?::date + interval 1 day""",
                [as_of, as_of]).fetchall())
    except duckdb.Error:
        return {}


def _pct(n, precision=2, sign=True):
    if n is None:
        return "缺"
    return format(n, ("+" if sign else "") + f".{precision}f") + "%"


def _share(n):
    return _pct(n, 3, False)


def render(report, names):
    def name(code):
        return (names.get(code) or code).replace("*", "\\*").replace("|", "/")

    def join(codes):
        return "、".join(map(name, codes)) or "无"

    def size(g):
        return f"{len(g['front'])}/{g['observed']}"

    def peers(w, n):
        rows = report["windows"][w]["groups"][:n]
        return "，".join(f"{name(g['anchor'])}组 {size(g)}" for g in rows) or "无同步组"

    k = report["neighbors"]
    pct = f"{report['fraction']:.0%}"
    day = report["windows"][1]
    rolling = report["windows"][3]
    split = report["split"]
    overview = [
        f"**昨日强势，今天呢**　沿用 {report['previous']} 单日名单。"
        + "。".join(f"{name(g['anchor'])}组 {_pct(g['median'])}，"
                   f"原来 {len(g['old_front'])} 只中 {g['retained']} 只仍在前 {pct}"
                   for g in report["follow"][:2]) + "。",
        f"**当天与近三日**　当天进入涨幅前 {pct} 的有 {peers(1, 2)}。"
        f"近三日有 {peers(3, 2)}，市场中位数 {_pct(rolling['median'])}。",
    ]
    if not report["follow"]:
        overview[0] = "**昨日强势，今天呢**　昨日没有符合条件的同步组。"
    if rolling["groups"]:
        g = rolling["groups"][0]
        overview.append(f"**接下来查什么**　{join(g['front'][:4])}等为什么一起走强？"
                        f"同组成交占比从此前 20 日的 {_share(g['old_share'])} 变为 {_share(g['share'])}。"
                        "先查共同事件和反例。")
    if split["rows"]:
        def movement(row):
            return name(row["anchor"]) + "组 " + " → ".join(
                f"{leg['hits']}/{leg['n']}" for leg in row["legs"])
        samples = [next((r for r in split["rows"] if r["source"] == side), None)
                   for side in ("early", "late")]
        overview.insert(0, f"**前两日 → 后三日**　同组进入涨幅前 {pct} 的家数，"
                        + "，".join(movement(r) for r in samples if r) + "。")
    lines = [f"# 盘面研究 · {report['day']} 收盘", "",
             "先固定昨天的股票，再看今天。组名只取一只代表股，不能据此判定领涨者。", "",
             *[f"- {item}" for item in overview], "",
             "## 最近五日，先走强的和后来走强的是谁", "",
             f"前两日为 {date.fromisoformat(split['start'])} 至 {date.fromisoformat(split['end'])}，"
             f"{split['rising']:,}/{split['eligible']:,} 只上涨，中位数 {_pct(split['median'])}。"
             f"后三日为 {date.fromisoformat(rolling['first'])} 至 {report['day']}，"
             f"{rolling['rising']:,}/{rolling['eligible']:,} 只上涨，中位数 {_pct(rolling['median'])}。"
             "两段各自选组后交叉回看，使用同一份事前关系。后段选出的组当时未必已被注意。", "",
             f"| 从哪段选出 | 代表股 | 前两日中位数 | 后三日中位数 | 前两日进前 {pct} | 后三日进前 {pct} |",
             "|---|---|---:|---:|---:|---:|"]
    for row in split["rows"]:
        a, b = row["legs"]
        tag = "前两日" if row["source"] == "early" else "后三日"
        lines.append(f"| {tag} | {name(row['anchor'])} | {_pct(a['median'])} | {_pct(b['median'])} "
                     f"| {a['hits']}/{a['n']} | {b['hits']}/{b['n']} |")
    lines.extend(["", "## 昨天强度相近的组，今天分开了吗", "",
             f"取上一交易日单日观察里的前五组，固定所有成员。前 {pct} 按每天各自的市场分布计算，留存只数逐一核对代码。", "",
             "| 昨日代表股 | 昨日中位数 | 今日中位数 | 今日上涨 / 有行情 | 昨日前列 | 其中今日仍在前列 |",
             "|---|---:|---:|---:|---:|---:|"])
    for prev in report["follow"][:5]:
        lines.append(f"| {name(prev['anchor'])} | {_pct(prev['old_median'])} | {_pct(prev['median'])} "
                     f"| {prev['rising']}/{prev['observed']} | {len(prev['old_front'])} | {prev['retained']} |")

    lines.extend(["", "## 今天哪些股票一起被选择", "",
                  f"当日有效日线 {day['eligible']:,} 条，{day['rising']:,} 只上涨。"
                  f"以 {date.fromisoformat(report['prior_start'])} 至 {date.fromisoformat(report['prior_end'])} 的 60 个交易日建组。"
                  f"共有 {report['with_history']:,} 只具备历史对照。"
                  "最近五个交易日全部留出，三个窗口共享同一批关系。", ""])
    for w in WINDOWS:
        info = report["windows"][w]
        tied = info["tied"]
        lines.extend([f"### 近 {w} 日 · 从 {date.fromisoformat(info['first'])} 当天涨跌幅算起", "",
                      f"可比 {info['eligible']:,} 只，市场中位数 {_pct(info['median'])}，前 {pct} 分界 {_pct(info['threshold'])}。"
                      f"同步入围家数最多的原始组有 {len(tied)} 个，含重叠。代表股包括 {join(tied[:12])}"
                      + ("等。" if len(tied) > 12 else "。"), "",
                      f"| 代表股 | 前 {pct} / 有行情 | 组内中位数 | 对照中位数 | 配对数 | 前 20 日 → 本段成交占比 |",
                      "|---|---:|---:|---:|---:|---:|"])
        for g in info["groups"][:5]:
            lines.append(f"| {name(g['anchor'])} | {size(g)} | {_pct(g['median'])} | {_pct(g['control'])} "
                         f"| {g['matched']} | {_share(g['old_share'])} → {_share(g['share'])} |")
        lines.append("")
        for g in info["groups"][:2]:
            lines.append(f"- **{name(g['anchor'])}组**　{join([g['anchor'], *g['peers']])}。")
        lines.append("")
    lines.extend(["## 交给研究者的问题", "",
                  "1. 先用当时的公司披露核对共同业务，再检索首次公开的消息。哪些成员与这个解释不符？",
                  "2. 同类公司里谁没有涨？如果是整个行业或小盘风格回暖，会看到哪些相同现象？",
                  "3. 事前记下下次分歧的对照，保留今天的落选者。成交增加只能证明交易活跃，无法确认买方身份或持仓拥挤度。", "",
                  "## 口径与局限", "",
                  f"- 对每只股票的日收益减去全市场当日中位数。在历史 60 日连续交易样本里，按相关系数找出最同步的 {k} 只。"
                  f"当代表股自身上涨且位于前 {pct} 时，记录组内同时入围的数量。至少有一只同伴入围才展示。",
                  "- 同时入围数量相同按代码排列。与已有组超过半数成员重合的组不重复展示。表内只列前五组，完整结果和缺失代码查同日 JSON。"
                  "多个组和多个窗口可能描述同一件事，不能当作独立样本。",
                  "- 对照按代码前两位、留出期前 20 日收益十分位和 60 日波动五分位匹配，排除本组。"
                  "每个成员需至少五个可比样本，取各成员对照中位数的中位数。配对不足时不能直接解释全组差额。",
                  "- 日涨跌幅按除权昨收计算，区间连乘。没有有效交易的股票不补零。成交占比取区间组内累计成交额除以同期全市场累计成交额。"
                  "前 20 日紧接各窗口之前。新股及停牌可能无法形成历史组。",
                  "- 来源为 [Tushare 日线](https://tushare.pro/document/2?doc_id=27) 的事后查询。"
                  "简称只在计算后附加，可能与当时不同。单日快照不能证明历史上实际收到数据的时刻。"
                  "本页只提出研究问题，不触发交易。"])
    return overview, "\n".join(lines) + "\n"


def build(as_of: date, out_dir: Path, *, sync=False, cache=CACHE, max_downloads=None):
    history = load_history(as_of, sync=sync, count=HISTORY + 1, folder=cache,
                           max_downloads=max_downloads)
    report = research(history, as_of)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / f"market_{as_of:%Y%m%d}"
    # Persist the machine's selection before the first lookup of any company name.
    base.with_suffix(".json").write_text(
        json.dumps(report, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    overview, md = render(report, labels(as_of))
    path = base.with_suffix(".md")
    path.write_text(md, encoding="utf-8")
    return dict(day=report["day"], overview=overview, file=path.name)


def briefing_section(signal_date, out_dir, *, sync=False, cache=CACHE):
    # The normal briefing can add one session. Never start a full-market backfill at 09:00.
    try:
        as_of = date.fromisoformat(signal_date)
        prepared = len(list(cache.glob("daily_*.csv"))) >= HISTORY
        return build(as_of, out_dir, sync=sync and prepared, cache=cache, max_downloads=1)
    except Exception as error:
        return dict(day=signal_date, file=None, overview=[
            f"全市场研究数据未就绪（{type(error).__name__}），暂不判断方向。"
            f"可单独运行 `python -m tools.market_research --as-of {signal_date} --sync`。"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", required=True, type=date.fromisoformat)
    parser.add_argument("--out-dir", default=REPLAYS, type=Path)
    parser.add_argument("--sync", action="store_true", help="Download missing daily cross sections")
    args = parser.parse_args()
    try:
        packet = build(args.as_of, args.out_dir, sync=args.sync)
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(2, f"market: {exc}\n")
    print(args.out_dir / packet["file"])
    print(*packet["overview"], sep="\n")
