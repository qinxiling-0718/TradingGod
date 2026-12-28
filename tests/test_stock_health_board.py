"""Smoke and invariant tests for tools/stock_health_board.py v2."""

from __future__ import annotations

import pandas as pd

from tg.kernel.asof import AsOf
from tg.kernel.store import DuckDBStore
from tools.stock_health_board import (
    FIN_CACHE_PATH,
    build_health_board,
    compute_pca_beta_clusters,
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


def test_live_core33_health_board_v2_invariants():
    """Verify live 33-stock v2 board enforces all 4 CIO upgrades when local DB+cache exist."""
    store = DuckDBStore()
    try:
        has_db = store.table_exists("equity_bar") and store.table_exists("industry_price_daily")
    finally:
        store.close()
    if not has_db or not FIN_CACHE_PATH.exists():
        return

    meta, df = build_health_board(AsOf.parse("2026-12-27"), refresh_fin=False)
    assert len(df) == 33
    assert (df["静态行业"] == "未分类").sum() == 0
    assert meta["pca"]["pc1_pct"] > 30.0
    assert len(meta["pca"]["clusters"]) >= 3

    # Upgrade 2: 5Y position percentile flags crowded defensive highs (>= 95%)
    cmb = df[df["名称"] == "招商银行"].iloc[0]
    assert cmb["5Y分位%"] >= 95.0
    assert "5年极限高位" in cmb["筹码诊断"]

    # Upgrade 3: Theme stock with deeply negative main revenue (九安医疗) is excluded from Tier 1
    jiuan = df[df["名称"] == "九安医疗"].iloc[0]
    assert jiuan["tier_sort"] != 1
    assert jiuan["需求与毛利评级"] == "主营下滑/非经常驱动"

    # Upgrade 4 (v2.1): Outlier-proof washout stage immune to single-day thematic spikes!
    assert df["出清进度"].str.contains("真缩干|缩量中|仍活跃").all()
    # 百济神州 had a single-day spike on 2026-08-07; outlier-proof percentile must NOT call it dry!
    beigene = df[df["名称"] == "百济神州"].iloc[0]
    assert not str(beigene["出清进度"]).startswith("✅")
    # 中际旭创 still burning >100亿/day must be clearly flagged as active brawl
    zj = df[df["名称"] == "中际旭创"].iloc[0]
    assert zj["250D量分位%"] > 50.0
    assert str(zj["出清进度"]).startswith("❌")

    md = render_markdown_report(meta, df)
    assert "PCA 隐含同源 β 集群透视" in md
    assert "去极值出清进度" in md
