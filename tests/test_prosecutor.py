"""Unit and integration smoke tests for the Independent Methodology Prosecutor (`prosecutor/`)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from prosecutor.cli import build_parser, render_live_check_markdown
from prosecutor.control_pool import select_unbiased_control_codes
from prosecutor.dossier2_overfit import _recompute_exposure_from_ablation
from prosecutor.dossier3_reports import (
    _cluster_episodes,
    _evaluate_episodes_forward,
    _summarize_rule_mask,
)
from prosecutor.recheck import AssayCheckResult, render_recheck_markdown


def test_unbiased_control_sampler_excludes_core_and_stratifies_deterministically():
    rows = []
    for i in range(600000, 600120):
        rows.append({"code": f"{i:06d}", "name": f"SH_{i}"})
    for i in range(1, 120):
        rows.append({"code": f"{i:06d}", "name": f"SZ_{i}"})
    for i in range(300001, 300080):
        rows.append({"code": f"{i:06d}", "name": f"CYB_{i}"})
    for i in range(688001, 688060):
        rows.append({"code": f"{i:06d}", "name": f"STAR_{i}"})
    all_df = pd.DataFrame(rows)

    exclude = {"600000.SH", "300001.SZ", "688001.SH"}
    picked1 = select_unbiased_control_codes(
        all_df, exclude, {"SH_MAIN": 10, "SZ_MAIN": 10, "CHINEXT": 8, "STAR": 6}
    )
    picked2 = select_unbiased_control_codes(
        all_df, exclude, {"SH_MAIN": 10, "SZ_MAIN": 10, "CHINEXT": 8, "STAR": 6}
    )

    assert list(picked1["ts_code"]) == list(picked2["ts_code"])
    assert not (set(picked1["ts_code"]) & exclude)
    assert len(picked1) == 34
    assert picked1["board"].value_counts().to_dict() == {
        "SH_MAIN": 10,
        "SZ_MAIN": 10,
        "CHINEXT": 8,
        "STAR": 6,
    }


def test_episode_clustering_deflates_autocorrelated_streak_inflation():
    dates = pd.bdate_range("2025-01-02", periods=100)
    mask = pd.Series(False, index=dates)
    mask.iloc[5:20] = True
    mask.iloc[24] = True
    mask.iloc[50:58] = True

    eps = _cluster_episodes(mask, cooldown_days=10)
    assert len(eps) == 2
    assert eps[0][2] == 16

    bm = pd.Series(100.0 * np.exp(0.001 * np.arange(100)), index=dates)
    ev = _evaluate_episodes_forward(mask, {"BM": bm}, horizons=(5, 20), cooldown_days=10)
    assert ev["raw_active_days"] == 24
    assert ev["independent_episodes"] == 2
    assert ev["inflation_ratio"] == 12.0
    assert ev["forward_returns"]["BM"]["20d"]["n_episodes"] == 2
    assert ev["forward_returns"]["BM"]["20d"]["mean_pct"] > 0.0


def test_rule_summary_and_ablation_exposure_bounds():
    dates = pd.to_datetime(["2024-01-05", "2024-01-05", "2024-02-05", "2024-03-05"])
    panel = pd.DataFrame(
        {
            "date": dates,
            "fwd20_pct": [4.0, 6.0, 2.0, -2.0],
            "ex20_fwd": [3.0, 5.0, 1.0, -1.0],
            "ex60_fwd": [6.0, 8.0, 3.0, -2.0],
            "flag": [True, True, True, False],
        }
    )
    res = _summarize_rule_mask(panel, panel["flag"])
    assert res["n_obs"] == 3
    assert res["n_dates"] == 2
    assert res["date_ew_ex20_pct"] == 2.5

    ff = pd.DataFrame(
        {
            "S_trend": [0.8, 0.2],
            "S_odds": [0.3, 0.9],
            "S_brake": [0.0, 0.5],
            "S_style": [0.8, 0.1],
        },
        index=pd.bdate_range("2025-01-02", periods=2),
    )
    ab = _recompute_exposure_from_ablation(ff, drop_brake=True)
    assert (ab["a_share_exposure"] >= 0.0).all()
    assert (ab["a_share_exposure"] <= 1.0).all()
    assert ab["S_brake"].max() == 0.0


def test_cli_parser_and_live_markdown_renderer():
    parser = build_parser()
    args = parser.parse_args(["check", "--as-of", "2026-12-30"])
    assert args.cmd == "check"
    assert args.as_of == "2026-12-30"

    md = render_live_check_markdown(
        {
            "as_of": "2026-12-30",
            "signal_date": "2026-12-30",
            "macro_summary": {
                "core_v2_regime": "高赔率左侧磨底期",
                "core_v2_a_share_pct": 49.6,
                "core_v2_global_pct": 29.6,
                "core_v2_cash_pct": 20.8,
                "core_v1_state": "DEFENSE",
                "core_v1_dom_cap_pct": 20.0,
                "tail_risk": "🚨 全球流动性尾险红灯",
                "nt_phase": "平准基金孤军焊地板",
            },
            "indictments": [
                {"severity": "CRITICAL", "target": "T1", "finding": "F1"}
            ],
            "holdings_verdicts": [],
            "daily_spotlight_names": ["药明康德"],
            "decoupled_drop_alerts": ["寒武纪"],
            "weekly_conditional_orders_count": 3,
        }
    )
    assert "CRITICAL" in md
    assert "药明康德" in md

    rc_args = parser.parse_args(["recheck", "--as-of", "2026-12-30", "--strict"])
    assert rc_args.cmd == "recheck"
    assert rc_args.strict is True

    rc_md = render_recheck_markdown(
        {
            "as_of": "2026-12-30",
            "total_checks": 1,
            "passed_checks": 0,
            "failed_checks": 1,
            "all_passed": False,
            "checks": [
                AssayCheckResult(
                    check_id="RX01_TEST",
                    rx_group="RX-01",
                    title="Test Gate",
                    passed=False,
                    detail="failed on baseline",
                ).to_dict()
            ],
        }
    )
    assert "RX01_TEST" in rc_md
    assert "FAIL" in rc_md

