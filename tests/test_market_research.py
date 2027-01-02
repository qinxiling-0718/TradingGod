"""Anonymous market discovery, cutoff discipline, and the local morning-brief section."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from tools.market_discovery import _neighbors, _panel, discover, research
from tools.market_history import load_history
from tools.market_research import briefing_section, render


@pytest.fixture
def sample():
    rng = np.random.default_rng(24)
    days = pd.bdate_range(end="2025-04-30", periods=66)
    n = 160
    codes = [f"{i:06d}.SZ" for i in range(n)]
    changes = rng.normal(0, 1, (66, n))
    changes[:-5, :11] = changes[:-5, [0]] + rng.normal(0, 0.01, (61, 11))
    changes[-3:, :11] = 6
    return pd.DataFrame(dict(ts_code=np.tile(codes, 66),
                             trade_date=np.repeat(days.strftime("%Y%m%d"), n),
                             pct_chg=changes.ravel(), amount=1234., vol=200.))


DAY = date(2025, 4, 30)


def test_anonymous_neighborhood_and_later_data(sample):
    before = research(sample, DAY)
    group = before["windows"][3]["groups"][0]
    assert group["hits"] == 10
    assert set(group["front"]) == {f"{i:06d}.SZ" for i in range(11)}
    assert group["median"] == pytest.approx(100 * (1.06**3 - 1))
    # Other anchors can independently point to the same group.
    assert set(group["front"]) <= set(before["windows"][3]["tied"])
    assert sum(g["hits"] == 10 for g in before["windows"][3]["groups"]) == 1
    later = sample.tail(160).assign(trade_date="20250508", pct_chg=99.)
    mixed = pd.concat([sample, later]).sample(frac=1, random_state=9)
    assert research(mixed.assign(name="noise", sector="noise", holding=1), DAY) == before
    summary, md = render(before, {group["anchor"]: "匿名甲"})
    assert "匿名甲" in md and "前两日" in summary[0]
    late = next(row for row in before["split"]["rows"] if row["source"] == "late")
    assert late["legs"][1]["hits"] == 11
    assert "匿名甲" not in str(before)


def test_history_excludes_last_five_and_fixed_yesterday(sample):
    original = research(sample, DAY)
    panel, _ = _panel(sample, DAY)
    codes, links = _neighbors(panel.iloc[:-5], 10)
    edited = sample.copy()
    edited.loc[edited.trade_date == "20250430", "pct_chg"] *= -1
    updated = research(edited, DAY)
    next_panel, _ = _panel(edited, DAY)
    codes2, links2 = _neighbors(next_panel.iloc[:-5], 10)
    assert np.array_equal(codes, codes2) and np.array_equal(links, links2)
    assert original["follow"][0]["members"] == updated["follow"][0]["members"]
    assert original["follow"][0]["retained"] == 11
    assert updated["follow"][0]["retained"] == 0


def test_no_imputation_or_substituting_prior_day(sample):
    partial = sample.copy()
    partial.loc[0:1, "vol"] = 0
    partial.loc[160, "vol"] = 0
    partial.loc[partial.index[-1], "amount"] = 0
    result = discover(partial, DAY)
    assert result["windows"][1]["eligible"] == 159
    assert result["windows"][1]["peer_eligible"] == 158
    assert "000159.SZ" not in result["windows"][1]["returns"]
    with pytest.raises(ValueError):
        discover(sample, date(2025, 5, 1))
    with pytest.raises(ValueError):
        discover(pd.concat([sample, sample.tail(1)]), DAY)


def test_no_positive_return_does_not_require_a_theme(sample):
    sample.loc[sample.index[-160 * 5:], "pct_chg"] = -1
    tape = research(sample, DAY)
    assert all(not w["groups"] for w in tape["windows"].values())
    assert "无同步组" in render(tape, {})[1]


def test_offline_brief_does_not_download_or_substitute(tmp_path, monkeypatch):
    def forbidden():
        pytest.fail("offline task contacted provider")
    monkeypatch.setattr("tools.market_history._client", forbidden)
    data = briefing_section("2025-04-30", tmp_path, sync=False, cache=tmp_path)
    assert data["file"] is None and "暂不判断" in data["overview"][0]
    assert not list(tmp_path.iterdir())


def test_caps_morning_network_and_rejects_wrong_date(tmp_path):
    class Feed:
        def trade_cal(self, **params):
            return pd.DataFrame({"cal_date": ["20250429", "20250430"]})

        def daily(self, **params):
            pytest.fail("morning briefing attempted a backfill")
    with pytest.raises(FileNotFoundError):
        load_history(DAY, sync=True, folder=tmp_path, client=Feed(), count=2, max_downloads=1)
    Feed().trade_cal().to_csv(tmp_path / "calendar_20250430.csv", index=False)
    pd.DataFrame(dict(ts_code=["600000.SH"], trade_date=["20250429"], pct_chg=[2],
                      amount=[2], vol=[2])).to_csv(tmp_path / "daily_20250430.csv", index=False)
    with pytest.raises(ValueError, match="错日"):
        load_history(DAY, sync=False, folder=tmp_path, client=Feed(), count=2)
