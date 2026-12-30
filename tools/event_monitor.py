"""TradingGod L2 轻量事件驱动核验哨兵（东财官方公告直连 + DeepSeek API 反幻觉核验）。

设计铁律（严格守卫 L1 / L2 / L3 三层边界）：
  1. 零介入 L1：只读 L1 的温度计与个股体检结果，绝不修改任何 L1 打分、梯队、估值或仓位数字；
  2. 严格事件驱动：先由纯规则过滤 41 股重大公告（业绩/合同/调研纪要/减持解禁回购/监管风险）与 20D 脱钩领跌警报；
     无事件 = 零 API 调用、零 Token 消耗；
  3. 三段式瘦上下文防幻觉：绝不喂整个代码库，仅向 DeepSeek 发送：
     ① 冻结宪法约束 + E0–E4 证据等级规则；
     ② 触发标的在 config/universe.yaml 的角色/证伪红线 + L1 物理快照；
     ③ 抓到的公告正文原文（或明确标注“近7日无重大公开公告”）；
  4. 绝对容错降级：Eastmoney 或 DeepSeek 任何超时/异常均由外层静默降级，绝不阻塞 09:00 L1 晨报准点送达；
  5. 周度闭环归档：每日核验落盘至 reports/daily/l2_YYYYMMDD.json，供周日周报汇总并沉淀进 L3 复盘。

用法：
    uv run python tools/event_monitor.py --as-of 2026-12-29 --dry-run    # 仅拉取真实公告并预览喂给 DeepSeek 的数据包（0 Token）
    uv run python tools/event_monitor.py --as-of 2026-12-29              # 若 .env 已填 DEEPSEEK_API_KEY 则执行实测核验
"""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import requests

from tg.kernel.asof import AsOf
from tg.kernel.universe import AssetEntry, UniverseConfig, load_universe

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = PROJECT_ROOT / ".env"

EM_NOTICE_LIST_URL = "https://np-anotice-stock.eastmoney.com/api/security/ann"
EM_NOTICE_CONTENT_URL = "https://np-cnotice-stock.eastmoney.com/api/content/ann"
DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_DEEPSEEK_MODEL = "deepseek-chat"

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://data.eastmoney.com/notices/",
}

# 高优关键风险词：即使标题混杂常规后缀，也绝不能被噪声过滤器误杀
HIGH_PRIORITY_OVERRIDE_RE = re.compile(
    r"减持|询价转让|业绩预告|业绩快报|问询函|监管函|警示函|立案|停产|断供|制裁|"
    r"计提.*减值|重大合同|中标|核心技术人员|董事长.*辞职|BD|授权许可|临床|获批"
)

# 常规程序性公告噪声过滤（避免浪费 Token 和刷屏）
NOISE_TITLE_RE = re.compile(
    r"法律意见书|核查意见|持续督导|股东大会通知|股东会通知|股东大会决议|股东会决议|"
    r"股东大会资料|股东会资料|会议资料|提供担保|对外担保|担保的进展|担保进展|"
    r"募集资金专户|注销.*专户|开立.*专户|闲置.*理财|现金管理|翌日披露报表|证券变动月报表|"
    r"独立董事|公司章程|议事规则|内控制度|证券事务代表|董事会决议|监事会决议|"
    r"续聘会计师|变更签字|选举职工代表|取消监事会|募集资金存放与.*使用情况|自查报告"
)

# 实质性公告白名单（按影响力优先级排序：数字越小越优先）
MATERIAL_RULES: list[tuple[int, str, re.Pattern[str]]] = [
    (
        1,
        "业绩/订单实锤",
        re.compile(
            r"业绩预告|业绩快报|年度报告摘要|半年度报告摘要|季度报告|主要经营数据|"
            r"自愿披露.*经营|重大合同|中标|订单|战略合作|研发进展|临床|获批|BD|授权许可"
        ),
    ),
    (
        2,
        "风险/监管红灯",
        re.compile(
            r"问询函|监管函|警示函|立案|重大诉讼|仲裁|计提.*减值|停产|断供|制裁|"
            r"核心技术人员|董事长.*辞职|风险提示|异常波动"
        ),
    ),
    (
        3,
        "筹码/供给冲击",
        re.compile(
            r"减持|询价转让|限售股.*上市流通|限售股份上市流通|解禁|回购|增持|"
            r"向特定对象发行|定增|可转债|员工持股计划.*解锁|股权激励.*归属|股权激励.*行权"
        ),
    ),
    (
        4,
        "机构调研纪要",
        re.compile(r"投资者关系活动记录表|投资者活动记录表|调研活动|业绩说明会"),
    ),
]

L2_SYSTEM_PROMPT = """你是 TradingGod 交易决策系统的 L2 隔夜公告与异动客观核验员（严格遵循反幻觉宪法，绝非投顾）。

你必须严格遵守以下 5 条不可违背的铁律：
1. 【只核验事实，严禁喊单】：绝不输出“建议买入/抄底/逢低布局/加仓/卖出/值得配置”等主观买卖指令，也绝不修改、质疑系统提供的 L1 宏观与估值数字。
2. 【严格区分证据等级】：
   - E1公告实锤：基于官方公告正文里的具体数字、比例、日期、金额或事实；
   - E2调研纪要：基于公司公开披露的投资者关系活动记录表管理层原话（注意管理层表态天然偏乐观，需提炼硬口径而非口号）；
   - E4无公告待查：材料明确标注“近7日无重大公开公告”的盘面脱钩领跌警报。
3. 【零编造原则】：严禁凭记忆编造原文未出现的财务数字、客户名称或小道消息。面对 E4 无公告待查标的，只能说明“近7日无重大公开公告”，并结合该股预设核心逻辑/证伪红线给出 1 句人工核查方向。
4. 【红线对照判定】：每条事件必须对照该股在系统中的“预设核心逻辑与证伪红线”，判定 redline_status 为：
   - "正常"（中性或正向兑现，未触及红线）
   - "警惕"（出现解禁/减持/管理层口径转谨慎/无公告脱钩领跌，需盯防）
   - "触发红线"（明确击穿预设证伪条件，如业绩大幅下滑、核心减持/断供/监管立案等）
5. 【严格输出格式】：必须仅返回合法 JSON 对象，严禁包含任何反引号(`)字符。JSON 结构如下：
{
  "items": [
    {
      "ts_code": "688072.SH",
      "name": "拓荆科技",
      "event_type": "筹码/供给冲击",
      "evidence_grade": "E1公告实锤",
      "redline_status": "警惕",
      "fact": "不超过65字的客观原文要点（必须带关键数字/比例/日期，无公告则写近7日无重大公开公告）",
      "check": "不超过45字：对照预设红线的结论或下一步人工核查点"
    }
  ]
}"""


def _load_dotenv_if_needed(env_path: Path = ENV_PATH) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def sanitize_no_backticks(text: str) -> str:
    """Remove raw backticks and excessive whitespace so Feishu Card v1 renders cleanly."""
    cleaned = str(text or "").replace("`", "")
    return re.sub(r"[ \t\r\n]+", " ", cleaned).strip()


# ── 1. Materiality Classifier (Zero-Token Deterministic Pre-Gate) ──────────

def classify_notice_materiality(
    title: str, columns: Optional[list[str]] = None
) -> Optional[tuple[int, str]]:
    """Classify an official A-share notice; return (priority, category) or None if routine noise."""
    t = str(title or "").strip()
    cols = [str(c or "").strip() for c in (columns or [])]
    col_joined = " ".join(cols)
    if not t:
        return None

    # 1. Drop routine boilerplate unless a high-priority risk keyword overrides it
    if NOISE_TITLE_RE.search(t) and not HIGH_PRIORITY_OVERRIDE_RE.search(t):
        return None
    if any(c in {"法律意见书", "保荐/核查意见", "股东大会通知", "召开股东大会通知", "股东大会决议公告", "提供/对外担保公告"} for c in cols):
        if not HIGH_PRIORITY_OVERRIDE_RE.search(t):
            return None

    # 2. Match high-signal materiality whitelist
    combined = f"{t} {col_joined}"
    for priority, category, pattern in MATERIAL_RULES:
        if pattern.search(combined):
            return priority, category

    return None


# ── 2. Fast Eastmoney Batch Notice & Full-Text Fetcher ─────────────────────

def _parse_notice_date(item: dict[str, Any]) -> Optional[date]:
    for key in ("display_time", "notice_date", "eitime"):
        raw = str(item.get(key) or "").strip()
        if len(raw) >= 10:
            try:
                return date.fromisoformat(raw[:10])
            except ValueError:
                continue
    return None


def fetch_universe_notices(
    ts_codes: list[str],
    *,
    as_of_date: date,
    window_days: int = 7,
    timeout: int = 10,
    session: Optional[requests.Session] = None,
) -> list[dict[str, Any]]:
    """Fetch recent official notices for all core stocks in 2-3 fast batch requests."""
    code6_to_ts = {tc.split(".")[0]: tc for tc in ts_codes}
    codes_6 = list(code6_to_ts.keys())
    if not codes_6:
        return []

    start_d = as_of_date - timedelta(days=window_days)
    end_d = as_of_date + timedelta(days=1)  # Include pre-open T-morning announcements!

    http = session or requests.Session()
    results: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    for i in range(0, len(codes_6), 20):
        chunk = ",".join(codes_6[i : i + 20])
        params = {
            "sr": "-1",
            "page_size": "60",
            "page_index": "1",
            "ann_type": "A",
            "client_source": "web",
            "stock_list": chunk,
            "f_node": "0",
            "s_node": "0",
        }
        resp = http.get(EM_NOTICE_LIST_URL, params=params, timeout=timeout, headers=HTTP_HEADERS)
        resp.raise_for_status()
        items = ((resp.json() or {}).get("data") or {}).get("list") or []

        for it in items:
            nd = _parse_notice_date(it)
            if nd is None or nd < start_d or nd > end_d:
                continue
            code_objs = it.get("codes") or []
            matched_ts = None
            short_name = ""
            for co in code_objs:
                c6 = str(co.get("stock_code") or "").strip()
                if c6 in code6_to_ts:
                    matched_ts = code6_to_ts[c6]
                    short_name = str(co.get("short_name") or "").strip()
                    break
            if not matched_ts:
                continue

            title = str(it.get("title") or "").strip()
            cols = [str(c.get("column_name") or "").strip() for c in (it.get("columns") or []) if c.get("column_name")]
            mat = classify_notice_materiality(title, cols)
            if mat is None:
                continue
            priority, category = mat

            dedup_key = (matched_ts, title)
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            results.append({
                "ts_code": matched_ts,
                "name": short_name,
                "art_code": str(it.get("art_code") or "").strip(),
                "notice_date": nd.isoformat(),
                "display_time": str(it.get("display_time") or nd.isoformat())[:19],
                "title": title,
                "columns": cols,
                "priority": priority,
                "category": category,
            })

    results.sort(key=lambda x: (x["display_time"], -x["priority"]), reverse=True)
    return results


def _clean_notice_body(raw_text: str, *, max_chars: int = 1600) -> str:
    """Strip A-share boilerplate headers & long IR attendee rosters to keep pure substantive Q&A/facts."""
    if not raw_text:
        return ""
    cleaned = re.sub(r"\r\n?", "\n", raw_text)
    cleaned = re.sub(r"[ \t\u3000]+", " ", cleaned)
    cleaned = re.sub(r"\n[ \t]*\n+", "\n", cleaned).strip()

    # 1. For IR research transcripts, jump straight past long fund attendee lists to the actual Q&A!
    if any(k in cleaned[:300] for k in ("投资者关系活动", "投资者活动记录表")):
        m_qa = re.search(
            r"(投资者关系活动主要内容介绍|主要内容介绍|问答环节|交流的主要问题|主要交流内容|交流内容|一、|1[\.、]\s*问|Q1[:：])",
            cleaned,
        )
        if m_qa and m_qa.start() > 120:
            cleaned = cleaned[m_qa.start() :]
    else:
        # 2. For standard filings, jump past the legal disclaimer straight to 重要内容提示 / 一、
        m_imp = re.search(r"(重要内容提示[:：]?|特别提示[:：]?|一、)", cleaned)
        if m_imp and 30 < m_imp.start() < 700:
            cleaned = cleaned[m_imp.start() :]

    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "…(后略)"
    return cleaned


def fetch_notice_text(
    art_code: str,
    *,
    max_chars: int = 1600,
    max_pages: int = 4,
    timeout: int = 10,
    session: Optional[requests.Session] = None,
) -> str:
    """Fetch and clean the substantive text body of an Eastmoney announcement (up to 4 pages for giant IR rosters)."""
    if not art_code:
        return ""
    http = session or requests.Session()
    chunks: list[str] = []
    try:
        for page_idx in range(1, max_pages + 1):
            resp = http.get(
                EM_NOTICE_CONTENT_URL,
                params={"art_code": art_code, "client_source": "web", "page_index": str(page_idx)},
                timeout=timeout,
                headers=HTTP_HEADERS,
            )
            resp.raise_for_status()
            data = (resp.json() or {}).get("data") or {}
            part = str(data.get("notice_content") or "").strip()
            if part:
                chunks.append(part)
            total_pages = int(data.get("page_size") or 1)
            if page_idx >= total_pages:
                break
            # Only fetch page 2 when page 1 is likely filled with an IR attendee list or short intro
            joined_so_far = "\n".join(chunks)
            if len(_clean_notice_body(joined_so_far, max_chars=max_chars + 1)) >= max_chars:
                break
        return _clean_notice_body("\n".join(chunks), max_chars=max_chars)
    except Exception:
        return _clean_notice_body("\n".join(chunks), max_chars=max_chars) if chunks else ""


# ── 3. Event-Driven Trigger Selection ──────────────────────────────────────

def select_l2_triggers(
    *,
    universe: UniverseConfig,
    board_df: pd.DataFrame,
    as_of_date: date,
    notices_7d: list[dict[str, Any]],
    holdings_codes: Optional[set[str]] = None,
    spotlight_codes: Optional[set[str]] = None,
    daily_lookback_days: int = 1,
    max_events: int = 6,
) -> list[dict[str, Any]]:
    """Select ONLY genuinely material overnight events & decoupling alerts (max 6) for L2 verification."""
    holdings_set = holdings_codes or set()
    spotlight_set = spotlight_codes or set()
    asset_map: dict[str, AssetEntry] = universe.asset_map()
    board_map: dict[str, dict[str, Any]] = {
        str(r["代码"]): r.to_dict() for _, r in board_df.iterrows()
    }

    # On Mondays or after holidays, expand daily notice window cleanly so weekend notices aren't dropped
    cutoff_d = as_of_date - timedelta(days=max(daily_lookback_days, 1))
    red_alert_codes = set(
        board_df[board_df["独立定价声呐"].astype(str).str.contains("脱钩领跌")]["代码"].astype(str).tolist()
    )

    # Index 7-day notices by stock
    notices_7d_by_code: dict[str, list[dict[str, Any]]] = {}
    for n in notices_7d:
        notices_7d_by_code.setdefault(n["ts_code"], []).append(n)

    # A. Material overnight / recent notices (1 highest-priority notice per stock)
    daily_notice_by_code: dict[str, list[dict[str, Any]]] = {}
    for n in notices_7d:
        nd = date.fromisoformat(n["notice_date"])
        if nd >= cutoff_d:
            daily_notice_by_code.setdefault(n["ts_code"], []).append(n)

    candidates: list[dict[str, Any]] = []
    covered_codes: set[str] = set()

    for tc, nlist in daily_notice_by_code.items():
        nlist_sorted = sorted(nlist, key=lambda x: (x["priority"], -int(x["notice_date"].replace("-", ""))))
        top_n = nlist_sorted[0]
        entry = asset_map.get(tc)
        brow = board_map.get(tc) or {}
        if entry is None:
            continue

        # Priority score (lower = more urgent): fresh overnight filings outrank persistent silent decoupling alerts
        base_map = {1: 10, 2: 14, 3: 20, 4: 26}
        score = base_map.get(top_n["priority"], 28)
        if tc in holdings_set:
            score -= 40
        if tc in red_alert_codes:
            score -= 20
        if tc in spotlight_set:
            score -= 12
        if not entry.tradable:
            score += 25

        candidates.append({
            "ts_code": tc,
            "name": entry.name,
            "trigger_kind": "notice",
            "score": score,
            "category": top_n["category"],
            "notices": nlist_sorted[:2],  # At most 2 material notices per stock
            "no_public_notice_7d": False,
            "profile": {
                "risk_bucket": entry.risk_bucket,
                "tactical_role": entry.tactical_role,
                "sub_theme": entry.sub_theme,
                "redline_note": entry.note,
                "in_holdings": tc in holdings_set,
                "in_spotlight": tc in spotlight_set,
            },
            "l1_snapshot": _extract_l1_snapshot(brow),
        })
        covered_codes.add(tc)

    # B. Active 20D Decoupling Red Alerts not already triggered by an overnight notice
    for tc in sorted(red_alert_codes):
        if tc in covered_codes:
            continue
        entry = asset_map.get(tc)
        brow = board_map.get(tc) or {}
        if entry is None:
            continue
        recent = notices_7d_by_code.get(tc) or []
        # Held decoupling alerts jump straight to top; non-held ones fill remaining slots after fresh overnight filings
        score = 32 - (45 if tc in holdings_set else 0) - (5 if recent else 0) + (20 if not entry.tradable else 0)
        candidates.append({
            "ts_code": tc,
            "name": entry.name,
            "trigger_kind": "decoupling_alert",
            "score": score,
            "category": "20D脱钩领跌警报",
            "notices": recent[:1],
            "no_public_notice_7d": len(recent) == 0,
            "profile": {
                "risk_bucket": entry.risk_bucket,
                "tactical_role": entry.tactical_role,
                "sub_theme": entry.sub_theme,
                "redline_note": entry.note,
                "in_holdings": tc in holdings_set,
                "in_spotlight": tc in spotlight_set,
            },
            "l1_snapshot": _extract_l1_snapshot(brow),
        })

    candidates.sort(key=lambda x: (x["score"], x["ts_code"]))
    return candidates[:max_events]


def _extract_l1_snapshot(row: dict[str, Any]) -> dict[str, Any]:
    if not row:
        return {}
    def _num(k: str) -> Any:
        v = row.get(k)
        return None if (v is None or pd.isna(v)) else round(float(v), 2)

    return {
        "pe_deduct": _num("扣非PE"),
        "implied_3y_cagr_pct": _num("隐含3Y增速%"),
        "vol_pct_250d": _num("250D量分位%"),
        "excess_20d_vs_csi500_pct": _num("20D超额500%"),
        "sonar": str(row.get("独立定价声呐") or ""),
        "minefield": str(row.get("排雷红灯") or "干净"),
        "odds_bet": str(row.get("赔率赌注") or ""),
    }


def enrich_triggers_with_text(
    triggers: list[dict[str, Any]],
    *,
    max_chars_per_notice: int = 1600,
    timeout: int = 10,
    session: Optional[requests.Session] = None,
) -> list[dict[str, Any]]:
    """Attach official full-text excerpts to each triggered notice (1 request per triggered filing)."""
    http = session or requests.Session()
    for trig in triggers:
        for n in trig.get("notices") or []:
            if "text" not in n:
                n["text"] = fetch_notice_text(
                    n.get("art_code", ""),
                    max_chars=max_chars_per_notice,
                    timeout=timeout,
                    session=http,
                )
    return triggers


# ── 4. Compact 3-Part Prompt Builder & DeepSeek API Client ─────────────────

def build_deepseek_messages(
    *,
    as_of_str: str,
    macro_summary: str,
    triggers: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Build the compact 3-part anti-hallucination context packet for DeepSeek."""
    blocks: list[str] = [
        f"截面日期：{as_of_str}",
        f"L1 宏观背景：{sanitize_no_backticks(macro_summary)}",
        f"本次触发事件数：{len(triggers)}（请逐条输出对应 JSON items，严禁遗漏，严禁增删标的）",
        "",
    ]
    for idx, t in enumerate(triggers, 1):
        p = t["profile"]
        s = t["l1_snapshot"]
        tag_flags = []
        if p.get("in_holdings"):
            tag_flags.append("当前持仓")
        if p.get("in_spotlight"):
            tag_flags.append("今日精选")
        if t["trigger_kind"] == "decoupling_alert":
            tag_flags.append("20D独立脱钩领跌")
        flag_str = " / ".join(tag_flags) if tag_flags else "核心池观察"

        blocks.append(f"=== 事件 {idx}：{t['name']} ({t['ts_code']}) [{t['category']} | {flag_str}] ===")
        blocks.append(
            f"系统画像：{p.get('risk_bucket')} | 战位={p.get('tactical_role')} | 业务={p.get('sub_theme')}"
        )
        blocks.append(f"预设核心逻辑与证伪红线：{p.get('redline_note')}")
        blocks.append(
            f"L1快照：扣非PE={s.get('pe_deduct')}x, 隐含3Y={s.get('implied_3y_cagr_pct')}%, "
            f"250D量分位={s.get('vol_pct_250d')}%, 20D相对中证500超额={s.get('excess_20d_vs_csi500_pct')}%, "
            f"声呐={s.get('sonar')}, 排雷={s.get('minefield')}"
        )
        if t.get("no_public_notice_7d"):
            blocks.append("原文材料：【近7日无重大公开公告】——严禁编造任何利空传闻，仅基于预设证伪红线给1句人工核查点。")
        else:
            for ni, n in enumerate(t.get("notices") or [], 1):
                blocks.append(
                    f"公告{ni}（{n.get('display_time')} | {n.get('category')}）：{n.get('title')}"
                )
                txt = (n.get("text") or "").strip()
                if txt:
                    blocks.append(f"正文节选：{txt}")
                else:
                    blocks.append("正文节选：（接口未返回正文，仅基于官方公告标题做最克制客观陈述，严禁脑补未披露数字）")
        blocks.append("")

    return [
        {"role": "system", "content": L2_SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(blocks).strip()},
    ]


def _extract_json_object(raw_content: str) -> dict[str, Any]:
    text = str(raw_content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


def call_deepseek_attribution(
    messages: list[dict[str, str]],
    *,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    model: Optional[str] = None,
    timeout: int = 40,
    session: Optional[requests.Session] = None,
) -> dict[str, Any]:
    """Call DeepSeek OpenAI-compatible chat completions API with strict JSON output."""
    _load_dotenv_if_needed()
    key = (api_key or os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if not key:
        raise ValueError("DEEPSEEK_API_KEY 未配置")
    url_base = (base_url or os.environ.get("DEEPSEEK_BASE_URL") or DEFAULT_DEEPSEEK_BASE_URL).strip().rstrip("/")
    mdl = (model or os.environ.get("DEEPSEEK_MODEL") or DEFAULT_DEEPSEEK_MODEL).strip()

    payload = {
        "model": mdl,
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": 1500,
        "response_format": {"type": "json_object"},
    }
    http = session or requests.Session()
    resp = http.post(
        f"{url_base}/chat/completions",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    content = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or "{}"
    parsed = _extract_json_object(content)
    raw_items = parsed.get("items") or []

    clean_items: list[dict[str, str]] = []
    for it in raw_items:
        if not isinstance(it, dict):
            continue
        clean_items.append({
            "ts_code": sanitize_no_backticks(it.get("ts_code") or ""),
            "name": sanitize_no_backticks(it.get("name") or ""),
            "event_type": sanitize_no_backticks(it.get("event_type") or ""),
            "evidence_grade": sanitize_no_backticks(it.get("evidence_grade") or "E4无公告待查"),
            "redline_status": sanitize_no_backticks(it.get("redline_status") or "警惕"),
            "fact": sanitize_no_backticks(it.get("fact") or ""),
            "check": sanitize_no_backticks(it.get("check") or ""),
        })

    return {
        "model": data.get("model") or mdl,
        "usage": data.get("usage") or {},
        "items": clean_items,
    }


def _build_fallback_items(triggers: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Zero-LLM deterministic fallback so users never miss a material filing if DeepSeek is unreachable."""
    items: list[dict[str, str]] = []
    for t in triggers:
        if t.get("no_public_notice_7d"):
            items.append({
                "ts_code": t["ts_code"],
                "name": t["name"],
                "event_type": t["category"],
                "evidence_grade": "E4无公告待查",
                "redline_status": "警惕",
                "fact": "近7日无重大公开公告，盘面触发20D相对中证500脱钩领跌",
                "check": sanitize_no_backticks(t["profile"].get("redline_note") or "")[:45],
            })
        else:
            n0 = (t.get("notices") or [{}])[0]
            is_warn = (
                t.get("trigger_kind") == "decoupling_alert"
                or t["category"] in {"风险/监管红灯", "筹码/供给冲击"}
            )
            items.append({
                "ts_code": t["ts_code"],
                "name": t["name"],
                "event_type": t["category"],
                "evidence_grade": "E1公告标题",
                "redline_status": "警惕" if is_warn else "正常",
                "fact": sanitize_no_backticks(f"{n0.get('notice_date', '')} {n0.get('title', '')}")[:65],
                "check": "DeepSeek暂未响应，已保留原文标题供人工复核",
            })
    return items


# ── 5. Fail-Safe End-to-End Orchestrator & Formatters ──────────────────────

def run_l2_event_monitor(
    *,
    as_of_date: date,
    macro_summary: str,
    board_df: pd.DataFrame,
    universe: Optional[UniverseConfig] = None,
    holdings_codes: Optional[set[str]] = None,
    spotlight_codes: Optional[set[str]] = None,
    daily_lookback_days: Optional[int] = None,
    max_events: int = 6,
    out_dir: Optional[Path] = None,
    dry_run: bool = False,
    api_key: Optional[str] = None,
) -> dict[str, Any]:
    """Fail-safe L2 orchestrator. Never raises; always returns a structured audit dict."""
    _load_dotenv_if_needed()
    uni = universe or load_universe()
    key = (api_key if api_key is not None else os.environ.get("DEEPSEEK_API_KEY", "")).strip()

    # On Mondays or Sunday weekend runs, look back 3 days so Friday evening / weekend filings are caught
    if daily_lookback_days is None:
        daily_lookback_days = 3 if as_of_date.weekday() in {0, 6} else 1

    result: dict[str, Any] = {
        "as_of": as_of_date.isoformat(),
        "status": "ok",
        "model": None,
        "usage": {},
        "notice_count_7d": 0,
        "trigger_count": 0,
        "items": [],
        "raw_triggers": [],
        "error": None,
    }

    try:
        notices_7d = fetch_universe_notices(
            uni.stock_codes(), as_of_date=as_of_date, window_days=7
        )
        result["notice_count_7d"] = len(notices_7d)
    except Exception as exc:
        notices_7d = []
        result["error"] = f"公告拉取降级({type(exc).__name__}: {str(exc)[:60]})"

    triggers = select_l2_triggers(
        universe=uni,
        board_df=board_df,
        as_of_date=as_of_date,
        notices_7d=notices_7d,
        holdings_codes=holdings_codes,
        spotlight_codes=spotlight_codes,
        daily_lookback_days=daily_lookback_days,
        max_events=max_events,
    )
    result["trigger_count"] = len(triggers)

    if not triggers:
        result["status"] = "no_events"
        _save_l2_log(out_dir, as_of_date, result)
        return result

    try:
        enrich_triggers_with_text(triggers)
    except Exception:
        pass

    result["raw_triggers"] = [
        {
            "ts_code": t["ts_code"],
            "name": t["name"],
            "trigger_kind": t["trigger_kind"],
            "category": t["category"],
            "no_public_notice_7d": t["no_public_notice_7d"],
            "titles": [n.get("title") for n in (t.get("notices") or [])],
        }
        for t in triggers
    ]

    messages = build_deepseek_messages(
        as_of_str=as_of_date.isoformat(),
        macro_summary=macro_summary,
        triggers=triggers,
    )

    if dry_run:
        result["status"] = "dry_run"
        result["prompt_chars"] = sum(len(m["content"]) for m in messages)
        result["messages"] = messages
        result["items"] = _build_fallback_items(triggers)
        return result

    if not key:
        result["status"] = "fallback_no_key"
        result["items"] = _build_fallback_items(triggers)
        _save_l2_log(out_dir, as_of_date, result)
        return result

    try:
        ds_res = call_deepseek_attribution(messages, api_key=key)
        result["model"] = ds_res["model"]
        result["usage"] = ds_res["usage"]
        result["items"] = ds_res["items"] or _build_fallback_items(triggers)
        result["status"] = "ok"
    except Exception as exc:
        result["status"] = "fallback_api_error"
        result["error"] = f"DeepSeek降级({type(exc).__name__}: {str(exc)[:80]})"
        result["items"] = _build_fallback_items(triggers)

    _save_l2_log(out_dir, as_of_date, result)
    return result


def _save_l2_log(out_dir: Optional[Path], as_of_date: date, result: dict[str, Any]) -> None:
    if out_dir is None:
        return
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        tag = as_of_date.isoformat().replace("-", "")
        log_path = out_dir / f"l2_{tag}.json"
        # Strip bulky full prompt messages if present
        persisted = {k: v for k, v in result.items() if k != "messages"}
        log_path.write_text(json.dumps(persisted, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


STATUS_BADGE: dict[str, str] = {
    "触发红线": "🔴",
    "警惕": "🟡",
    "正常": "🟢",
}


def render_l2_markdown(l2_result: Optional[dict[str, Any]]) -> str:
    """Render Section 4 (L2 Event Attribution) for local daily Markdown report."""
    if not l2_result or l2_result.get("status") in {None, "disabled"}:
        return ""
    items = l2_result.get("items") or []
    lines = ["## 四、隔夜公告与异动核验（L2 DeepSeek 事件哨兵，仅供事实核查、不改 L1 信号）", ""]
    if l2_result.get("status") == "no_events" or not items:
        lines.append("- 过去交易窗口 41 股无重大公告与新增异动触发，本次未调用大模型（0 Token）。")
        lines.append("")
        return "\n".join(lines)

    status_note = f"模型：`{l2_result.get('model')}`" if l2_result.get("model") else f"状态：`{l2_result.get('status')}`"
    if l2_result.get("error"):
        status_note += f" ｜ 提示：{l2_result['error']}"
    lines.append(f"> {status_note} ｜ 触发事件：`{len(items)}` 条")
    lines.append("")
    lines.append("| 标的 | 类别 / 证据等级 | 红线判定 | 客观事实要点 | 对照预设红线 / 下一步核查 |")
    lines.append("| :--- | :--- | :---: | :--- | :--- |")
    for it in items:
        badge = STATUS_BADGE.get(it.get("redline_status", ""), "⚪")
        lines.append(
            f"| **{it['name']}** | {it['event_type']} · {it['evidence_grade']} | "
            f"{badge}{it['redline_status']} | {it['fact']} | {it['check']} |"
        )
    lines.append("")
    return "\n".join(lines)


def render_l2_feishu_markdown(l2_result: Optional[dict[str, Any]]) -> str:
    """Render zero-backtick compact Block ④ for Feishu Card v1 (returns '' when disabled or empty)."""
    if not l2_result or l2_result.get("status") in {None, "disabled", "no_events"}:
        return ""
    items = l2_result.get("items") or []
    if not items:
        return ""

    header_tag = (
        f"DeepSeek {l2_result.get('model')}"
        if l2_result.get("status") == "ok" and l2_result.get("model")
        else "原文降级模式"
    )
    lines = [f"**④ 隔夜公告与异动核验 ({sanitize_no_backticks(header_tag)})**"]
    for it in items[:6]:
        badge = STATUS_BADGE.get(it.get("redline_status", ""), "⚪")
        name = sanitize_no_backticks(it.get("name", ""))
        grade = sanitize_no_backticks(it.get("evidence_grade", ""))
        fact = sanitize_no_backticks(it.get("fact", ""))
        check = sanitize_no_backticks(it.get("check", ""))
        lines.append(f"• {badge} **{name}**({grade})：{fact} ｜ 核查：{check}")
    if l2_result.get("error"):
        lines.append(f"注：{sanitize_no_backticks(l2_result['error'])}")
    return "\n".join(lines)


# ── 6. Weekly L2 Roll-Up for L3 Review Loop ────────────────────────────────

def load_weekly_l2_logs(
    daily_dir: Path,
    as_of_date: date,
    lookback_days: int = 7,
) -> list[dict[str, Any]]:
    """Collect all daily L2 audit logs from the trailing week for Sunday L3 review aggregation."""
    if not daily_dir.exists():
        return []
    start_tag = (as_of_date - timedelta(days=lookback_days)).isoformat().replace("-", "")
    end_tag = as_of_date.isoformat().replace("-", "")
    logs: list[dict[str, Any]] = []
    for p in sorted(daily_dir.glob("l2_*.json")):
        tag = p.stem.replace("l2_", "")
        if start_tag <= tag <= end_tag:
            try:
                logs.append(json.loads(p.read_text(encoding="utf-8")))
            except Exception:
                continue
    return logs


def render_weekly_l2_markdown(logs: list[dict[str, Any]]) -> str:
    """Render Section 5 of the Weekly Review: aggregated L2 audit trail ready for L3 iteration."""
    lines = ["## 五、本周 L2 隔夜公告与异动核验汇总（供周末 L3 复盘与红线迭代）", ""]
    all_rows: list[tuple[str, dict[str, Any]]] = []
    seen: set[tuple[str, str, str]] = set()
    for lg in logs:
        d_str = str(lg.get("as_of") or "")
        for it in lg.get("items") or []:
            key = (it.get("ts_code", ""), it.get("fact", ""), it.get("evidence_grade", ""))
            if key in seen:
                continue
            seen.add(key)
            all_rows.append((d_str, it))

    if not all_rows:
        lines.append("- 本周尚无落盘的 L2 公告与异动核验记录（配置 `DEEPSEEK_API_KEY` 后每日自动累积至此，供周末 L3 复盘）。")
        lines.append("")
        return "\n".join(lines)

    n_red = sum(1 for _, it in all_rows if it.get("redline_status") == "触发红线")
    n_warn = sum(1 for _, it in all_rows if it.get("redline_status") == "警惕")
    lines.append(
        f"- 本周共归档 `{len(all_rows)}` 条去重事件（🔴触发红线 `{n_red}` 条 ｜ 🟡警惕 `{n_warn}` 条）。"
    )
    lines.append("")
    lines.append("| 日期 | 标的 | 类别 / 证据等级 | 红线判定 | 客观事实要点 | 对照红线 / 待 L3 复核 |")
    lines.append("| :---: | :--- | :--- | :---: | :--- | :--- |")
    for d_str, it in all_rows:
        badge = STATUS_BADGE.get(it.get("redline_status", ""), "⚪")
        lines.append(
            f"| {d_str} | **{it.get('name', '')}** | {it.get('event_type', '')} · {it.get('evidence_grade', '')} | "
            f"{badge}{it.get('redline_status', '')} | {it.get('fact', '')} | {it.get('check', '')} |"
        )
    lines.append("")
    return "\n".join(lines)


# ── 7. Standalone CLI ──────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(
        description="TradingGod L2 轻量事件哨兵（41股官方公告直连 + DeepSeek API 反幻觉核验）"
    )
    parser.add_argument("--as-of", default=date.today().isoformat(), help="截面日期 YYYY-MM-DD")
    parser.add_argument("--dry-run", action="store_true", help="仅拉取真实公告并预览 DeepSeek 输入包（不消耗 Token）")
    parser.add_argument("--lookback-days", type=int, default=None, help="公告回溯天数（默认平时1天、周一3天）")
    parser.add_argument("--max-events", type=int, default=6, help="单次最多核验事件数（默认6）")
    args = parser.parse_args()

    from tools.daily_briefing import select_daily_spotlight
    from tools.stock_health_board import build_health_board
    from tools.weekly_review import load_holdings

    as_of = AsOf.parse(args.as_of)
    meta, df = build_health_board(as_of, refresh_fin=False)
    spotlight, _ = select_daily_spotlight(df, max_items=6)
    holdings = load_holdings()
    m = meta.get("macro") or {}
    nt = m.get("national_team") or {}
    macro_summary = f"{m.get('regime_cn', '未知')} | {nt.get('nt_phase_cn', '无')} | {m.get('margin_gate_cn', '未知')}"

    res = run_l2_event_monitor(
        as_of_date=as_of.value,
        macro_summary=macro_summary,
        board_df=df,
        holdings_codes={p.ts_code for p in holdings.positions},
        spotlight_codes=set(spotlight["代码"].astype(str).tolist()),
        daily_lookback_days=args.lookback_days,
        max_events=args.max_events,
        dry_run=args.dry_run,
    )

    print(f"[L2] status={res['status']} | 7d_notices={res['notice_count_7d']} | triggers={res['trigger_count']}")
    if res.get("prompt_chars"):
        print(f"[L2 DRY-RUN] compact prompt chars={res['prompt_chars']}")
    if res.get("usage"):
        print(f"[L2 USAGE] {res['usage']}")
    print()
    print(render_l2_markdown(res))
    if args.dry_run and res.get("messages"):
        print("=== PREVIEW USER PROMPT (first 1200 chars) ===")
        print(res["messages"][1]["content"][:1200])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
