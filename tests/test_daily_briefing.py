"""Unit and live-smoke tests for tools/daily_briefing.py (lean 3-module morning brief)."""

from __future__ import annotations

from datetime import date, datetime
import json
from pathlib import Path

from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore
from tools.daily_briefing import (
    build_feishu_card,
    build_feishu_test_card,
    compute_global_tail_risk,
    compute_state_delta,
    is_cn_trading_day,
    load_local_dotenv,
    resolve_briefing_as_of,
    run_daily_briefing,
    select_daily_spotlight,
)
from tools.stock_health_board import FIN_CACHE_PATH, build_health_board


def test_trading_day_gate_and_preopen_asof_resolution():
    cal = [
        date(2026, 12, 25),  # Fri
        date(2026, 12, 28),  # Mon
        date(2026, 12, 29),  # Tue
        date(2026, 12, 30),  # Wed
    ]
    assert is_cn_trading_day(date(2026, 12, 28), cal) is True
    assert is_cn_trading_day(date(2026, 12, 27), cal) is False
    assert is_cn_trading_day(date(2026, 12, 26), cal) is False

    assert resolve_briefing_as_of(datetime(2026, 12, 30, 9, 0), cal) == date(2026, 12, 29)
    assert resolve_briefing_as_of(datetime(2026, 12, 30, 16, 0), cal) == date(2026, 12, 30)
    assert resolve_briefing_as_of(datetime(2026, 12, 30, 9, 0), cal, "2026-12-25") == date(2026, 12, 25)


def test_overnight_delta_tracker_catches_regime_and_stock_shifts():
    prev = {
        "as_of": "2026-12-28",
        "signal_date": "2026-12-28",
        "regime_cn": "高赔率左侧磨底期",
        "margin_gate_cn": "【红灯】严禁融资",
        "nt_phase_cn": "平准基金孤军焊地板",
        "tail_risk_level": "🟡 外部宏观波动警戒",
        "stocks": {
            "300054.SZ": {
                "name": "鼎龙股份",
                "tier_sort": 4,
                "tier": "🔴 四梯队",
                "sonar": "平稳跟踪",
                "washout": "⏳缩量中(15-35%)",
                "minefield": "干净",
                "vol_pct_250": 18.0,
            }
        },
    }
    curr = {
        "as_of": "2026-12-29",
        "signal_date": "2026-12-29",
        "regime_cn": "高赔率左侧磨底期",
        "margin_gate_cn": "【红灯】严禁融资",
        "nt_phase_cn": "平准基金孤军焊地板",
        "tail_risk_level": "🚨 全球流动性尾险红灯",
        "stocks": {
            "300054.SZ": {
                "name": "鼎龙股份",
                "tier_sort": 2,
                "tier": "🟡 二梯队",
                "sonar": "⚡缩量脱钩蓄势",
                "washout": "✅真缩干(<15%分位)",
                "minefield": "干净",
                "vol_pct_250": 7.6,
            }
        },
    }
    delta = compute_state_delta(prev, curr)
    assert delta["has_prev"] is True
    assert len(delta["macro_changes"]) == 1
    assert "全球尾险防线" in delta["macro_changes"][0]
    assert len(delta["stock_changes"]) == 1
    assert "鼎龙股份" in delta["stock_changes"][0]
    assert "升级" in delta["stock_changes"][0]
    assert "真缩干" in delta["stock_changes"][0]


def test_live_lean_daily_briefing_and_feishu_card_payload(tmp_path: Path):
    store = DuckDBStore()
    try:
        has_db = store.table_exists("equity_bar") and store.table_exists("macro_rate_daily")
        if has_db:
            tail = compute_global_tail_risk(store, AsOf.parse("2026-12-29"))
            assert tail["us_10y"] is not None
            assert tail["gold"].get("dd_1y_pct") is not None
            assert tail["nasdaq"].get("dd_1y_pct") is not None
    finally:
        store.close()
    if not has_db or not FIN_CACHE_PATH.exists():
        return

    res = run_daily_briefing(
        as_of_str="2026-12-29",
        sync=False,
        force=True,
        out_dir=tmp_path,
        send_feishu=False,
        with_l2=False,
    )
    assert res["skipped"] is False
    assert Path(res["report_path"]).exists()
    assert Path(res["state_path"]).exists()
    md = res["summary_md"]
    assert "一、今日市场状态" in md
    assert "二、今日值得关注的个股" in md
    assert "三、今日新增变化" in md
    # Daily brief must stay razor-sharp (no bloated 41-stock full tables dumped into daily!)
    assert "全池 41 股全景体检明细表" not in md

    meta, df = build_health_board(AsOf.parse("2026-12-29"), refresh_fin=False)
    spotlight, _ = select_daily_spotlight(df, max_items=6)
    assert len(spotlight) <= 6
    assert not spotlight["独立定价声呐"].str.contains("脱钩领跌").any()
    # Verify non-independent PCA clusters are deduplicated in daily spotlight
    non_indep = [c for c in spotlight["集群ID"].tolist() if c != "独立"]
    assert len(non_indep) == len(set(non_indep))

    card = build_feishu_card(meta, df, res["tail_risk"], res["delta"], report_path=Path(res["report_path"]))
    assert card["msg_type"] == "interactive"
    assert card["card"]["header"]["template"] in {"red", "orange", "green"}
    assert len(card["card"]["elements"]) >= 4
    card_json = json.dumps(card, ensure_ascii=False)
    assert "`" not in card_json
    assert "平准成本(60D/120D)" in card_json
    assert "20D超额500%" in df.columns

    # Also verify populated overnight delta strips backticks cleanly for Feishu Card v1 markdown
    rich_delta = {
        "has_prev": True,
        "prev_date": "2026-12-28",
        "macro_changes": ["**全球尾险防线**：`警戒` → **`红灯`**"],
        "stock_changes": ["- **鼎龙股份**：首次进入真缩干(`量分位 7.6%`)"],
    }
    card_delta = build_feishu_card(meta, df, res["tail_risk"], rich_delta)
    assert "`" not in json.dumps(card_delta, ensure_ascii=False)

    # Also verify Feishu card with L2 block ④ stays cleanly formatted & backtick-free
    mock_l2 = {
        "status": "ok",
        "model": "deepseek-chat",
        "items": [
            {
                "ts_code": "688188.SH",
                "name": "柏楚电子",
                "event_type": "机构调研纪要",
                "evidence_grade": "E2调研纪要",
                "redline_status": "正常",
                "fact": "26Q1-Q3扣非+20.4%，智能焊接销量同比稳步上涨",
                "check": "未触红线，持续跟踪焊接毛利守住70%",
            }
        ],
    }
    card_l2 = build_feishu_card(meta, df, res["tail_risk"], rich_delta, l2_result=mock_l2)
    card_l2_json = json.dumps(card_l2, ensure_ascii=False)
    assert "④ 隔夜公告与异动核验" in card_l2_json
    assert "`" not in card_l2_json


def test_dotenv_loader_and_feishu_test_card(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("TEST_TG_DUMMY_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text('# comment\nTEST_TG_DUMMY_KEY="hello_feishu"\n', encoding="utf-8")
    loaded = load_local_dotenv(env_file)
    assert loaded.get("TEST_TG_DUMMY_KEY") == "hello_feishu"
    card = build_feishu_test_card()
    assert card["msg_type"] == "interactive"
    assert "TradingGod" in card["card"]["header"]["title"]["content"]
    assert "`" not in json.dumps(card, ensure_ascii=False)
