"""Unit tests for tools/event_monitor.py (L2 event-driven DeepSeek sentinel)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd

from tg.kernel.universe import load_universe
from tools.event_monitor import (
    _clean_notice_body,
    build_deepseek_messages,
    call_deepseek_attribution,
    classify_notice_materiality,
    load_weekly_l2_logs,
    render_l2_feishu_markdown,
    render_l2_markdown,
    render_weekly_l2_markdown,
    run_l2_event_monitor,
    select_l2_triggers,
)


def test_notice_materiality_classifier_filters_noise_and_keeps_catalysts():
    # High-signal material filings must pass
    assert classify_notice_materiality("拓荆科技:关于2025年度向特定对象发行股票限售股上市流通的公告") == (3, "筹码/供给冲击")
    assert classify_notice_materiality("柏楚电子:2026-002投资者关系活动记录表", ["调研活动"]) == (4, "机构调研纪要")
    assert classify_notice_materiality("鼎龙股份:2026年度业绩预告") == (1, "业绩/订单实锤")
    assert classify_notice_materiality("某公司:关于收到上海证券交易所问询函的公告") == (2, "风险/监管红灯")
    assert classify_notice_materiality("某公司:关于股东减持股份计划的核查意见") == (3, "筹码/供给冲击")

    # Routine boilerplate must be dropped (0 tokens spent)
    assert classify_notice_materiality("东山精密:2026年度第四次临时股东会法律意见书", ["法律意见书"]) is None
    assert classify_notice_materiality("东山精密:关于2026年度持续督导培训情况报告", ["保荐/核查意见"]) is None
    assert classify_notice_materiality("拓荆科技:中信建投关于限售股上市流通的核查意见", ["保荐/核查意见"]) is None
    assert classify_notice_materiality("领益智造:关于为子公司提供担保的进展公告", ["提供/对外担保公告"]) is None
    assert classify_notice_materiality("安集科技:关于注销可转债部分募集资金专户的公告") is None
    assert classify_notice_materiality("中远海控:中远海控H股公告:翌日披露报表", ["其他"]) is None


def test_clean_notice_body_skips_ir_attendee_list_and_legal_boilerplate():
    ir_raw = (
        "证券代码：300308 证券简称：中际旭创\n投资者关系活动记录表\n"
        + "参与单位名称："
        + "；".join([f"某机构基金{i}" for i in range(60)])
        + "\n投资者关系活动主要内容介绍\n1、问：1.6T光模块出货节奏如何？答：按计划稳步推进。"
    )
    cleaned_ir = _clean_notice_body(ir_raw, max_chars=400)
    assert cleaned_ir.startswith("投资者关系活动主要内容介绍")
    assert "1.6T光模块" in cleaned_ir
    assert "某机构基金0" not in cleaned_ir

    filing_raw = (
        "证券代码：688072 拓荆科技股份有限公司公告\n"
        "本公司董事会及全体董事保证本公告内容不存在任何虚假记载、误导性陈述或者重大遗漏，"
        "并对其内容的真实性、准确性和完整性依法承担法律责任。\n"
        "重要内容提示：本次限售股上市流通数量为5,000,000股，占总股本1.8%。"
    )
    cleaned_filing = _clean_notice_body(filing_raw, max_chars=400)
    assert cleaned_filing.startswith("重要内容提示")
    assert "5,000,000股" in cleaned_filing


def test_select_l2_triggers_prioritizes_holdings_and_fresh_notices():
    uni = load_universe()
    board_df = pd.DataFrame([
        {
            "代码": "688188.SH", "名称": "柏楚电子", "扣非PE": 35.4, "隐含3Y增速%": 24.4,
            "250D量分位%": 69.6, "20D超额500%": 14.4, "独立定价声呐": "🟢独立脱钩走强", "排雷红灯": "干净", "赔率赌注": "基本面时间赔率",
        },
        {
            "代码": "688072.SH", "名称": "拓荆科技", "扣非PE": 80.0, "隐含3Y增速%": 45.0,
            "250D量分位%": 30.0, "20D超额500%": -8.0, "独立定价声呐": "平稳跟踪", "排雷红灯": "干净", "赔率赌注": "高增兑现赔率",
        },
        {
            "代码": "688256.SH", "名称": "寒武纪", "扣非PE": 90.0, "隐含3Y增速%": 40.0,
            "250D量分位%": 45.0, "20D超额500%": -19.0, "独立定价声呐": "🚨独立脱钩领跌(排雷)", "排雷红灯": "干净", "赔率赌注": "高增兑现赔率",
        },
    ])
    notices_7d = [
        {
            "ts_code": "688072.SH", "name": "拓荆科技", "art_code": "A1",
            "notice_date": "2026-12-29", "display_time": "2026-12-29 17:48:05",
            "title": "拓荆科技:限售股上市流通公告", "columns": ["限售股份上市流通"],
            "priority": 3, "category": "筹码/供给冲击",
        },
        {
            "ts_code": "688188.SH", "name": "柏楚电子", "art_code": "A2",
            "notice_date": "2026-12-29", "display_time": "2026-12-29 17:35:15",
            "title": "柏楚电子:投资者关系活动记录表", "columns": ["调研活动"],
            "priority": 4, "category": "机构调研纪要",
        },
    ]

    triggers = select_l2_triggers(
        universe=uni,
        board_df=board_df,
        as_of_date=date(2026, 12, 29),
        notices_7d=notices_7d,
        holdings_codes={"688188.SH"},
        spotlight_codes={"688188.SH"},
        max_events=6,
    )
    assert [t["ts_code"] for t in triggers] == ["688188.SH", "688072.SH", "688256.SH"]
    assert triggers[0]["profile"]["in_holdings"] is True
    assert triggers[2]["trigger_kind"] == "decoupling_alert"
    assert triggers[2]["no_public_notice_7d"] is True

    msgs = build_deepseek_messages(
        as_of_str="2026-12-29",
        macro_summary="高赔率左侧磨底期 | 全球尾险红灯",
        triggers=triggers,
    )
    assert len(msgs) == 2
    assert "反幻觉" in msgs[0]["content"]
    assert "近7日无重大公开公告" in msgs[1]["content"]
    assert "70%底线" in msgs[1]["content"]


def test_call_deepseek_attribution_parses_json_and_strips_backticks():
    mock_session = MagicMock()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "model": "deepseek-chat",
        "usage": {"prompt_tokens": 900, "completion_tokens": 180, "total_tokens": 1080},
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "items": [
                                {
                                    "ts_code": "688072.SH",
                                    "name": "拓荆科技",
                                    "event_type": "筹码/供给冲击",
                                    "evidence_grade": "E1公告实锤",
                                    "redline_status": "警惕",
                                    "fact": "本次解禁 `500万` 股，占总股本 `1.8%`，1月5日上市流通",
                                    "check": "关注解禁窗口短期供给压力",
                                }
                            ]
                        },
                        ensure_ascii=False,
                    )
                }
            }
        ],
    }
    mock_session.post.return_value = mock_resp

    out = call_deepseek_attribution(
        [{"role": "system", "content": "sys"}, {"role": "user", "content": "usr"}],
        api_key="sk-test-fake",
        session=mock_session,
    )
    assert out["model"] == "deepseek-chat"
    assert len(out["items"]) == 1
    assert "`" not in out["items"][0]["fact"]
    assert "500万" in out["items"][0]["fact"]


def test_run_l2_event_monitor_graceful_fallback_and_zero_event_short_circuit(tmp_path: Path, monkeypatch):
    uni = load_universe()
    quiet_df = pd.DataFrame([
        {
            "代码": "300054.SZ", "名称": "鼎龙股份", "扣非PE": 56.0, "隐含3Y增速%": 25.0,
            "250D量分位%": 7.6, "20D超额500%": -5.0, "独立定价声呐": "⚡缩量脱钩蓄势", "排雷红灯": "干净", "赔率赌注": "高增兑现赔率",
        }
    ])

    # 1. Zero events -> never calls DeepSeek API!
    monkeypatch.setattr("tools.event_monitor.fetch_universe_notices", lambda *a, **k: [])
    called = {"deepseek": False}
    def _boom(*a, **k):
        called["deepseek"] = True
        raise RuntimeError("API timeout")
    monkeypatch.setattr("tools.event_monitor.call_deepseek_attribution", _boom)

    res0 = run_l2_event_monitor(
        as_of_date=date(2026, 12, 29),
        macro_summary="磨底",
        board_df=quiet_df,
        universe=uni,
        out_dir=tmp_path,
        api_key="sk-test",
    )
    assert res0["status"] == "no_events"
    assert called["deepseek"] is False
    assert render_l2_feishu_markdown(res0) == ""

    # 2. DeepSeek API failure -> gracefully falls back to factual notice title without crashing!
    monkeypatch.setattr(
        "tools.event_monitor.fetch_universe_notices",
        lambda *a, **k: [
            {
                "ts_code": "300054.SZ", "name": "鼎龙股份", "art_code": "A9",
                "notice_date": "2026-12-29", "display_time": "2026-12-29 18:00:00",
                "title": "鼎龙股份:2026年度业绩预告", "columns": ["业绩预告"],
                "priority": 1, "category": "业绩/订单实锤",
            }
        ],
    )
    monkeypatch.setattr("tools.event_monitor.fetch_notice_text", lambda *a, **k: "重要内容提示：扣非增长50%。")

    res_err = run_l2_event_monitor(
        as_of_date=date(2026, 12, 29),
        macro_summary="磨底",
        board_df=quiet_df,
        universe=uni,
        out_dir=tmp_path,
        api_key="sk-test",
    )
    assert res_err["status"] == "fallback_api_error"
    assert len(res_err["items"]) == 1
    assert "业绩预告" in res_err["items"][0]["fact"]
    assert (tmp_path / "l2_20261229.json").exists()

    feishu_block = render_l2_feishu_markdown(res_err)
    assert "④ 隔夜公告与异动核验" in feishu_block
    assert "`" not in feishu_block
    md_block = render_l2_markdown(res_err)
    assert "四、隔夜公告与异动核验" in md_block

    # 3. Weekly roll-up collects persisted daily L2 logs cleanly
    logs = load_weekly_l2_logs(tmp_path, date(2026, 12, 30), lookback_days=7)
    assert len(logs) == 1
    weekly_md = render_weekly_l2_markdown(logs)
    assert "五、本周 L2 隔夜公告与异动核验汇总" in weekly_md
    assert "鼎龙股份" in weekly_md
