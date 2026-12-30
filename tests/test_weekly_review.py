"""Unit and live-smoke tests for tools/weekly_review.py (data-driven weekly review & holdings audit)."""

from __future__ import annotations

import json
from pathlib import Path

from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore
from tools.stock_health_board import FIN_CACHE_PATH, build_health_board
from tools.weekly_review import (
    HoldingEntry,
    build_weekly_feishu_card,
    compute_weekly_recap,
    evaluate_holding_stage,
    load_holdings,
    run_weekly_review,
)


def test_evaluate_holding_stage_rules():
    base_macro = {"regime_label": "HIGH_ODDS_BOTTOM", "national_team": {"nt_cooling_alert": False}}
    calm_tail = {"alert_code": "CALM"}
    red_tail = {"alert_code": "TAIL_RISK_RED"}

    # 1. Hard stop-loss always forces EXIT
    p_stop = HoldingEntry(ts_code="300054.SZ", name="鼎龙股份", sleeve="left_scout", weight_pct=0.04, avg_cost=65.0, stop_loss_pct=-0.10)
    ev1 = evaluate_holding_stage(p_stop, cur_price=56.5, board_row={}, macro=base_macro, tail_risk=calm_tail)
    assert ev1["verdict_code"] == "EXIT"
    assert "硬止损" in ev1["reasons"][0]

    # 2. Software AR minefield forces EXIT
    p_soft = HoldingEntry(ts_code="688561.SH", name="奇安信", sleeve="right_offense", weight_pct=0.05, avg_cost=35.0, stop_loss_pct=-0.10)
    ev2 = evaluate_holding_stage(
        p_soft,
        cur_price=37.6,
        board_row={"排雷红灯": "🚨软件应收雷(119%)", "年线": "上", "独立定价声呐": "平稳跟踪", "筹码诊断": "", "需求与毛利评级": "基本面承压"},
        macro=base_macro,
        tail_risk=calm_tail,
    )
    assert ev2["verdict_code"] == "EXIT"
    assert "软件应收雷" in ev2["reasons"][0]

    # 3. Overheated vs AVWAP60 >= 22% triggers TRIM
    p_hot = HoldingEntry(ts_code="300454.SZ", name="深信服", sleeve="right_offense", weight_pct=0.08, avg_cost=130.0, stop_loss_pct=-0.10)
    ev3 = evaluate_holding_stage(
        p_hot,
        cur_price=177.6,
        board_row={"排雷红灯": "干净", "年线": "上", "独立定价声呐": "🔥独立强突(防追高)", "筹码诊断": "偏离过高", "vs成本60%": 33.2, "5Y分位%": 96.2, "250D量分位%": 70.4},
        macro=base_macro,
        tail_risk=calm_tail,
    )
    assert ev3["verdict_code"] == "TRIM"

    # 4. Left-side scout below MA250 with dry volume & red tail risk -> HOLD_TIGHT_STOP
    p_left = HoldingEntry(ts_code="300054.SZ", name="鼎龙股份", sleeve="left_scout", weight_pct=0.04, avg_cost=56.5, stop_loss_pct=-0.12)
    ev4 = evaluate_holding_stage(
        p_left,
        cur_price=56.5,
        board_row={"排雷红灯": "干净", "年线": "下", "独立定价声呐": "⚡缩量脱钩蓄势", "筹码诊断": "深水真地量", "vs成本60%": -6.5, "5Y分位%": 87.5, "250D量分位%": 7.6},
        macro=base_macro,
        tail_risk=red_tail,
    )
    assert ev4["verdict_code"] == "HOLD_TIGHT_STOP"

    # 5. Clean independent trend holding above MA250 -> HOLD
    p_clean = HoldingEntry(ts_code="688188.SH", name="柏楚电子", sleeve="right_offense", weight_pct=0.08, avg_cost=98.0, stop_loss_pct=-0.10)
    ev5 = evaluate_holding_stage(
        p_clean,
        cur_price=104.7,
        board_row={"排雷红灯": "干净", "年线": "上", "独立定价声呐": "🟢独立脱钩走强", "筹码诊断": "筹码极干净", "vs成本60%": 7.4, "5Y分位%": 91.0, "250D量分位%": 69.6},
        macro=base_macro,
        tail_risk=calm_tail,
    )
    assert ev5["verdict_code"] == "HOLD"

    # 6. Core base ETF breaks MA60 -> EXIT
    p_gold = HoldingEntry(ts_code="518880.SH", name="黄金ETF", sleeve="core_base", weight_pct=0.20, avg_cost=6.0, stop_loss_pct=-0.15)
    ev6 = evaluate_holding_stage(p_gold, cur_price=5.5, above_ma60=False, macro=base_macro, tail_risk=calm_tail)
    assert ev6["verdict_code"] == "EXIT"


def test_default_holdings_yaml_loads_cleanly():
    h = load_holdings()
    assert 0.0 <= h.cash_pct <= 1.0


def test_live_weekly_review_and_feishu_card(tmp_path: Path):
    store = DuckDBStore()
    try:
        has_db = store.table_exists("equity_bar") and store.table_exists("industry_price_daily")
    finally:
        store.close()
    if not has_db or not FIN_CACHE_PATH.exists():
        return

    # Test with a temporary realistic holdings file containing 2 positions to verify live audit!
    hold_file = tmp_path / "test_holdings.yaml"
    hold_file.write_text(
        """
updated_at: "2026-12-29"
cash_pct: 0.66
positions:
  - ts_code: "510880.SH"
    name: "红利ETF"
    sleeve: "core_base"
    weight_pct: 0.30
    avg_cost: 3.10
    stop_loss_pct: -0.08
  - ts_code: "300054.SZ"
    name: "鼎龙股份"
    sleeve: "left_scout"
    weight_pct: 0.04
    avg_cost: 56.51
    stop_loss_pct: -0.12
""",
        encoding="utf-8",
    )

    res = run_weekly_review(
        as_of_str="2026-12-29",
        sync=False,
        holdings_path=hold_file,
        out_dir=tmp_path,
        daily_dir=tmp_path,
        send_feishu=False,
    )
    assert Path(res["report_path"]).exists()
    assert len(res["holding_audits"]) == 2
    assert "一、本周复盘" in res["weekly_body"]
    assert "平准基金五大宽基实时申购成本线" in res["weekly_body"]
    assert "二、更大节点定位" in res["weekly_body"]
    assert "三、当前持仓逐笔体检" in res["weekly_body"]
    assert "四、下周精确买卖建议" in res["weekly_body"]
    assert "五、本周 L2 隔夜公告与异动核验汇总" in res["weekly_body"]
    assert len(res["plan"]["orders"]) >= 1
    # Ensure concrete price/volume triggers exist in orders
    first_order = res["plan"]["orders"][0]
    assert "AVWAP60" in first_order["精确触发条件"] or "MA20" in first_order["精确触发条件"] or "箱体" in first_order["精确触发条件"]

    # Verify weekly Feishu cards contain zero literal backticks (including L2 roll-up block ④)
    as_of = AsOf.parse("2026-12-29")
    meta, df = build_health_board(as_of, refresh_fin=False)
    store = DuckDBStore()
    try:
        recap = compute_weekly_recap(store, as_of, df)
    finally:
        store.close()
    mock_l2_logs = [
        {
            "as_of": "2026-12-29",
            "items": [
                {
                    "ts_code": "688072.SH",
                    "name": "拓荆科技",
                    "event_type": "筹码/供给冲击",
                    "evidence_grade": "E1公告实锤",
                    "redline_status": "警惕",
                    "fact": "限售股上市流通",
                    "check": "观察解禁供给",
                }
            ],
        }
    ]
    card_with_pos = build_weekly_feishu_card(
        meta, recap, res["tail_risk"], res["holding_audits"], res["plan"], report_path=Path(res["report_path"]), l2_logs=mock_l2_logs
    )
    card_empty_pos = build_weekly_feishu_card(
        meta, recap, res["tail_risk"], [], res["plan"], report_path=Path(res["report_path"])
    )
    card_pos_json = json.dumps(card_with_pos, ensure_ascii=False)
    assert "④ 本周 L2 公告与异动归档" in card_pos_json
    assert "`" not in card_pos_json
    assert "`" not in json.dumps(card_empty_pos, ensure_ascii=False)
