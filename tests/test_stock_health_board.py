"""Unit, synthetic, and live-invariant tests for tools/stock_health_board.py v3.0."""

from __future__ import annotations

import pandas as pd
import pytest

from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore
from tools.stock_health_board import (
    FIN_CACHE_PATH,
    build_health_board,
    classify_decoupling_sonar,
    classify_odds_bet,
    compute_implied_cagr,
    compute_pca_beta_clusters,
    detect_mirage_pe,
    evaluate_minefields,
    render_markdown_report,
)


def test_pca_beta_clusters_synthetic():
    """Verify synthetic 2-cluster + 1-independent return matrix splits cleanly."""
    import numpy as np

    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2026-06-01", periods=80)
    f1 = rng.normal(0, 0.02, len(dates))
    f2 = rng.normal(0, 0.02, len(dates))
    df = pd.DataFrame(
        {
            "A1": f1 + rng.normal(0, 0.004, len(dates)),
            "A2": f1 + rng.normal(0, 0.004, len(dates)),
            "A3": f1 + rng.normal(0, 0.004, len(dates)),
            "B1": f2 + rng.normal(0, 0.004, len(dates)),
            "B2": f2 + rng.normal(0, 0.004, len(dates)),
            "IND": rng.normal(0, 0.02, len(dates)),
        },
        index=dates,
    )
    meta, smap = compute_pca_beta_clusters(
        df, {k: k for k in df.columns}, window=60, corr_threshold=0.68
    )
    assert meta["pc1_pct"] > 35.0
    assert len(meta["clusters"]) == 2
    assert smap["A1"]["cluster_id"] == smap["A2"]["cluster_id"] == smap["A3"]["cluster_id"]
    assert smap["B1"]["cluster_id"] == smap["B2"]["cluster_id"]
    assert smap["A1"]["cluster_id"] != smap["B1"]["cluster_id"]
    assert smap["IND"]["cluster_id"] == "独立"


def test_mauboussin_implied_cagr_and_odds_classification():
    # If PE == term_pe, required 3Y profit CAGR for 15% annual return is exactly 15.0%
    assert compute_implied_cagr(30.0, 30.0) == pytest.approx(15.0, abs=0.1)
    # 52.88x ending at 25x -> ~47.6% (verified against super-prosperity 11-cases.md 思瑞浦 example!)
    assert compute_implied_cagr(52.88, 25.0) == pytest.approx(47.6, abs=0.2)
    assert compute_implied_cagr(-10.0, 25.0) is None

    assert "基本面时间赔率" in classify_odds_bet(23.5, 17.6, 50.0, 1.1, False, 200.0)
    assert "高增兑现赔率" in classify_odds_bet(55.4, 41.1, 60.0, 1.3, False, 9.7)
    assert "估值流动性赌注" in classify_odds_bet(136.6, 81.1, 100.0, -0.1, False, 38.7)
    assert "假PE" in classify_odds_bet(8.5, None, 300.0, 1.0, True, 34.0)


def test_mirage_pe_and_minefield_kill_switches():
    # Accounting anomaly: single-quarter deduct profit exceeds single-quarter revenue
    df_acct = pd.DataFrame(
        {
            "report_dt": pd.to_datetime(["2025-12-31", "2026-03-31"]),
            "TOTALOPERATEREVE": [59e8, 16e8],
            "KCFJCXSYJLR": [18e8, 21.7e8],
            "XSMLL": [85.0, 86.6],
        }
    )
    flag, note = detect_mirage_pe(df_acct)
    assert flag is True
    assert "会计异象" in note

    # One-time BD upfront jump: single-quarter rev jumps > 3.5x with 99% GM
    df_bd = pd.DataFrame(
        {
            "report_dt": pd.to_datetime(["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]),
            "TOTALOPERATEREVE": [5.8e8, 8.0e8, 2.5e8, 5.2e8, 47.7e8],
            "KCFJCXSYJLR": [-6e8, -8e8, -1.1e8, -2.3e8, 36.1e8],
            "XSMLL": [95.7, 95.7, 95.9, 96.0, 99.2],
        }
    )
    flag2, note2 = detect_mirage_pe(df_bd)
    assert flag2 is True
    assert "BD首付款" in note2

    # Software AR minefield (>40%)
    mf = evaluate_minefields(
        risk_bucket="B4_AI软件与网安",
        static_sw="计算机",
        ar_rev_pct=118.7,
        inv_days=255.0,
        ocf_np=None,
        ttm_ocf_yi=0.7,
        ttm_ded_yi=-17.5,
        is_mirage=False,
        mirage_note="",
        tradable=False,
    )
    assert any("软件应收雷" in x for x in mf)
    assert any("观察对照" in x for x in mf)

    # High-GM (>=90%) protein reagent with 900 inv_days but low inv/rev (<35%) must NOT false-alarm
    mf_reagent = evaluate_minefields(
        risk_bucket="B6_创新药与AI医药",
        static_sw="医药生物",
        ar_rev_pct=15.0,
        inv_days=927.0,
        inv_rev_pct=25.0,
        ocf_np=1.9,
        ttm_ocf_yi=3.4,
        ttm_ded_yi=1.7,
        is_mirage=False,
        mirage_note="",
        tradable=True,
    )
    assert mf_reagent == []


def test_densify_adj_factor_preserves_prior_factor_on_incremental_topup(tmp_path):
    """Ensure incremental adj_factor top-up carries forward prior cumulative factor instead of resetting to 1.0."""
    from datetime import date

    from tg.ingest.live import densify_adj_factor
    from tg.ingest.normalize import attach_meta
    from tg.kernel.contracts import DATASETS

    store = DuckDBStore(str(tmp_path / "test_adj.duckdb"))
    try:
        store.ensure_table(DATASETS["equity_bar"])
        store.ensure_table(DATASETS["adj_factor"])
        dates = [date(2026, 12, 23), date(2026, 12, 24), date(2026, 12, 25)]
        event_s = pd.Series(pd.to_datetime(dates))
        bars = attach_meta(
            pd.DataFrame(
                {
                    "ts_code": ["600036.SH"] * 3,
                    "trade_date": dates,
                    "freq": ["1d"] * 3,
                    "open": [44.0, 44.2, 44.5],
                    "high": [44.5, 44.6, 44.8],
                    "low": [43.8, 44.0, 44.3],
                    "close": [44.2, 44.5, 44.7],
                    "pre_close": [44.0, 44.2, 44.5],
                    "volume": [1000.0] * 3,
                    "amount": [44000.0] * 3,
                }
            ),
            event_time=event_s,
            knowledge_time=event_s + pd.Timedelta(hours=15),
            source="test",
            quality="ok",
            run_id="r1",
        )
        store.upsert_df("equity_bar", bars)
        prior_event_s = pd.Series(pd.to_datetime([date(2026, 12, 23)]))
        prior_adj = attach_meta(
            pd.DataFrame(
                {
                    "ts_code": ["600036.SH"],
                    "trade_date": [date(2026, 12, 23)],
                    "adj_factor": [6.7423],
                }
            ),
            event_time=prior_event_s,
            knowledge_time=prior_event_s + pd.Timedelta(hours=15),
            source="test",
            quality="ok",
            run_id="r1",
        )
        store.upsert_df("adj_factor", prior_adj)

        # Incremental fetch returns empty factors (no ex-dividend in [12-24, 12-25])
        out = densify_adj_factor(
            store, pd.DataFrame(), ["600036.SH"], "2026-12-24", "2026-12-25"
        )
        assert len(out) == 2
        assert list(out["adj_factor"]) == pytest.approx([6.7423, 6.7423])
    finally:
        store.close()


def test_decoupling_sonar_rules():
    assert "脱钩领跌" in classify_decoupling_sonar(-10.0, 0.47, 16.8, -10.9)
    assert "独立强突" in classify_decoupling_sonar(15.0, 0.50, 85.0, 30.0)
    assert "缩量脱钩蓄势" in classify_decoupling_sonar(-1.8, 0.62, 7.6, -6.5)
    assert "指数镜像绑定" in classify_decoupling_sonar(-2.0, 0.88, 30.0, -5.0)


def test_live_core41_health_board_v3_invariants():
    """Verify live v3.0 41-stock board enforces all CIO sensors when local DB+cache exist."""
    store = DuckDBStore()
    try:
        has_db = store.table_exists("equity_bar") and store.table_exists("industry_price_daily")
    finally:
        store.close()
    if not has_db or not FIN_CACHE_PATH.exists():
        return

    meta, df = build_health_board(AsOf.parse("2026-12-29"), refresh_fin=False)
    assert len(df) == 41
    assert meta["tradable_count"] == 39
    assert (df["静态行业"] == "未分类").sum() == 0
    assert meta["pca"]["pc1_pct"] > 25.0
    assert len(meta["pca"]["clusters"]) >= 3

    # 1. Crowded defensive highs flagged
    cmb = df[df["名称"] == "招商银行"].iloc[0]
    assert cmb["5Y分位%"] >= 95.0
    assert "5年极限高位" in cmb["筹码诊断"]

    # 2. Non-tradable contrasts (九安医疗, 奇安信) isolated out of Tier 1/2
    for obs_name in ("九安医疗", "奇安信"):
        row = df[df["名称"] == obs_name].iloc[0]
        assert row["tier_sort"] == 5
        assert bool(row["可交易"]) is False

    # 3. Software AR red flag triggers on 奇安信
    qax = df[df["名称"] == "奇安信"].iloc[0]
    assert "软件应收雷" in qax["排雷红灯"]

    # 4. Mauboussin valuation & outlier-proof washout active
    assert df["出清进度"].str.contains("真缩干|缩量中|仍活跃").all()
    wuxi = df[df["名称"] == "药明康德"].iloc[0]
    assert "基本面时间赔率" in wuxi["赔率赌注"]
    dl = df[df["名称"] == "鼎龙股份"].iloc[0]
    assert dl["250D量分位%"] < 15.0

    # 5. Cross-bucket risk attribution explicitly preserved (金盘科技 -> B1_海外算力)
    jp = df[df["名称"] == "金盘科技"].iloc[0]
    assert jp["风险归因桶"] == "B1_海外算力"

    md = render_markdown_report(meta, df)
    assert "PCA 隐含同源 β 集群透视" in md
    assert "20D 独立定价脱钩声呐" in md
    assert "中证500" in md
    assert "Mauboussin 价格反推" in md
    assert "20D超额500%" in df.columns
    nt_costs = (meta["macro"].get("national_team") or {}).get("cost_lines") or []
    assert len(nt_costs) == 5


def test_compute_national_team_cost_lines_synthetic():
    from tg.kernel.regime import compute_national_team_cost_lines

    dates = pd.bdate_range("2026-10-01", periods=15)
    # Day 0: 100 shares @ 4.00; Day 1: +100 shares @ 4.00; Day 2: +300 shares @ 4.40 -> VWAP = (100*4.0+300*4.4)/400 = 4.30
    shares = [100.0] + [200.0] + [500.0] * 13
    closes = [4.0, 4.0, 4.4] + [4.3] * 11 + [4.085]  # last close 4.085 = -5.0% below 4.30!
    df = pd.DataFrame({
        "ts_code": ["510300.SH"] * 15,
        "trade_date": dates,
        "shares": shares,
        "close": closes,
    })
    out = compute_national_team_cost_lines(df)
    assert len(out) == 1
    assert out[0]["vwap_60d"] == pytest.approx(4.30, abs=0.001)
    assert out[0]["vs_60d_pct"] == pytest.approx(-5.0, abs=0.1)
