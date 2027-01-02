from datetime import date

import numpy as np
import pandas as pd
import pytest

from tools.new_connections import replay


def tape():
    rng = np.random.default_rng(2)
    days = pd.bdate_range(end="2023-03-31", periods=71).strftime("%Y%m%d")
    n = 100
    moves = rng.normal(0, 1, (71, n))
    share = np.ones_like(moves)
    for i in (64, 69):
        moves[i, :2] = 8
        share[i, :2] = 6
    return pd.DataFrame(dict(trade_date=np.repeat(days, n),
                             ts_code=np.tile([f"S{i:03d}" for i in range(n)], 71),
                             amount=share.ravel(), vol=1, pct_chg=moves.ravel()))


def test_weak_prior_new_joint_events_and_no_lookahead():
    df = tape()
    end = date(2023, 3, 30)
    report = replay(df, end, end)
    edge = report["pairs"]
    assert len(edge) == 1 and edge.iloc[0].times == 2
    assert set(edge.iloc[0][["a", "b"]]) == {"S000", "S001"}
    assert abs(edge.iloc[0].old_corr) < .20
    assert edge.iloc[0].together == "20230323,20230330"
    changed = df.copy()
    changed.loc[changed.trade_date > "20230330", ["amount", "pct_chg"]] = 0
    changed["name"] = "unavailable"
    for key, table in replay(changed, end, end).items():
        pd.testing.assert_frame_equal(table, report[key])
    # Today's output must be identical in a longer walk.
    later = replay(df, end, date(2023, 3, 31))
    for key, table in later.items():
        pd.testing.assert_frame_equal(table[table.date == "20230330"], report[key])


def test_preexisting_comovement_and_missing_rows_do_not_create_a_link():
    df = tape()
    end = date(2023, 3, 30)
    df.loc[df.ts_code == "S001", "pct_chg"] = df.loc[df.ts_code == "S000", "pct_chg"].values
    assert replay(df, end, end)["pairs"].empty
    assert replay(tape().iloc[1:], end, end)["pairs"].empty
    with pytest.raises(ValueError):
        replay(df.iloc[100:], end, end)
    with pytest.raises(ValueError):
        replay(pd.concat([df, df.iloc[:1]]), end, end)


def test_single_spike_and_marketwide_turnover_inflation():
    end = date(2023, 3, 30)
    df = tape()
    df.loc[df.trade_date == "20230323", ["amount", "pct_chg"]] = 1
    result = replay(df, end, end)
    assert len(result["tape"]) == 2 and result["pairs"].empty
    df.loc[df.trade_date == "20230330", "amount"] = 1e6
    assert replay(df, end, end)["tape"].empty
