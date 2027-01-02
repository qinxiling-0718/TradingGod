"""Research-only A-share tape scanner. Discovery sees no names, sectors, holdings or prompts."""
from __future__ import annotations

import math
from collections import Counter
from datetime import date

import numpy as np
import pandas as pd

from tools.market_history import HISTORY

WINDOWS = (1, 3, 5)


def _panel(history, as_of):
    frame = history.loc[history.trade_date <= as_of.strftime("%Y%m%d")].copy()
    days = sorted(frame.trade_date.unique())[-HISTORY:]
    if len(days) != HISTORY or days[-1] != as_of.strftime("%Y%m%d"):
        raise ValueError("缺少锚定交易日或不足 65 个交易日")
    frame = frame.loc[frame.trade_date.isin(days)]
    if frame.duplicated(["trade_date", "ts_code"]).any():
        raise ValueError("有重复行情，拒绝自动聚合")
    live = frame.vol.gt(0) & frame.amount.gt(0) & frame.pct_chg.gt(-100) & np.isfinite(frame.pct_chg)
    if not live.any():
        raise ValueError("缺少可用行情")
    panel = frame[live].pivot(index="trade_date", columns="ts_code", values=["pct_chg", "amount"])
    return panel["pct_chg"].reindex(days), panel["amount"].reindex(days)


def _neighbors(history, k):
    # Hold the last five sessions out of every historical correlation, even for 1d and 3d.
    deviations = history.sub(history.median(axis=1), axis=0)
    complete = deviations.dropna(axis=1)
    x = complete.to_numpy(dtype=float).T.copy()
    x -= x.mean(axis=1, keepdims=True)
    norm = np.linalg.norm(x, axis=1)
    valid = norm > 1e-9
    codes = complete.columns.to_numpy()[valid]
    if not 1 <= k < len(codes):
        raise ValueError("连续交易的股票不足以构造历史对照")
    x = x[valid] / norm[valid, None]
    peers = np.empty((len(x), k), dtype=int)
    for start in range(0, len(x), 256):
        block = x[start:start + 256] @ x.T
        block[np.arange(len(block)), np.arange(len(block)) + start] = -np.inf
        for offset, row in enumerate(block):
            cutoff = np.partition(row, -k)[-k]
            higher = np.flatnonzero(row > cutoff)
            ties = np.flatnonzero(row == cutoff)[:k - len(higher)]
            selection = np.concatenate([higher, ties])
            peers[start + offset] = selection[np.argsort(-row[selection], kind="stable")]
    return codes, peers


def _groups(codes, peers, strong, returns, amount):
    strong_mask = strong.reindex(codes).fillna(False).to_numpy(dtype=bool)
    joint = strong_mask[peers].sum(axis=1)
    # An anchor itself must also have a large positive return in the current window.
    anchors = np.flatnonzero(strong_mask & (joint >= 1))
    order = sorted(anchors, key=lambda i: (-int(joint[i]), codes[i]))
    chosen, rows = [], []
    for i in order:
        members = [str(codes[i]), *codes[peers[i]].tolist()]
        group = set(members)
        if any(len(group & earlier) > len(group) / 2 for earlier in chosen):
            continue
        chosen.append(group)
        front = [s for s in members if strong.at[s]]
        rows.append(dict(anchor=str(codes[i]), peers=members[1:], hits=int(joint[i]),
                         front=front, median=float(returns.reindex(members).median()),
                         turnover=float(amount.reindex(members).sum() / 100000),
                         observed=int(returns.reindex(members).count())))
    return rows, dict(Counter(map(int, joint[strong_mask]))), [
        str(codes[i]) for i in order if joint[i] == joint[order[0]]]


def _window(tail, fraction):
    returns = ((1 + tail / 100).prod(min_count=len(tail)) - 1) * 100
    ordered = returns.dropna().sort_values(ascending=False, kind="stable")
    if ordered.empty:
        raise ValueError("没有连续交易的样本")
    cutoff = float(ordered.iloc[math.ceil(fraction * len(ordered)) - 1])
    return returns, ordered, cutoff, returns.ge(cutoff) & returns.gt(0)


def discover(history: pd.DataFrame, as_of: date, *, k=10, fraction=0.10):
    """Find recurring co-movers competing for attention across three fixed windows."""
    if not 0 < fraction < 1:
        raise ValueError("invalid cross-section fraction")
    prices, turnover = _panel(history, as_of)
    prior = prices.iloc[:-max(WINDOWS)]
    codes, peers = _neighbors(prior, k)
    result = dict(day=as_of.isoformat(), prior_start=str(prior.index[0]), prior_end=str(prior.index[-1]),
                  neighbors=k, fraction=fraction, with_history=len(codes), windows={})
    for w in WINDOWS:
        tail = prices.tail(w)
        returns, ordered, cutoff, strong = _window(tail, fraction)
        amount = turnover.tail(w).sum(min_count=w)
        groups, distribution, tied = _groups(codes, peers, strong, returns, amount)
        result["windows"][w] = dict(
            first=str(tail.index[0]), eligible=len(ordered), rising=int((ordered > 0).sum()),
            median=float(ordered.median()), threshold=cutoff, leaders=int(strong.sum()),
            peer_eligible=int(returns.reindex(codes).count()), groups=groups,
            joint_counts=distribution, tied=tied,
            # Keep the raw cross-section too, including new listings with no historical peers.
            returns=ordered.to_dict(),
        )
        if w == 3:
            # Disjoint two-day vs three-day comparison, same pre-window neighbors.
            early = prices.iloc[-5:-3]
            first, _, limit, front = _window(early, fraction)
            old = _groups(codes, peers, front, first, turnover.iloc[-5:-3].sum(min_count=2))[0]
            split = []
            for source, selected in [("early", old), ("late", groups)]:
                for g in selected[:5]:
                    members = [g["anchor"], *g["peers"]]
                    legs = []
                    for values, mask in [(first, front), (returns, strong)]:
                        observed = values.reindex(members).dropna()
                        legs.append(dict(n=len(observed), hits=int(mask.reindex(members).sum()),
                                         median=float(observed.median()) if len(observed) else None))
                    split.append(dict(source=source, anchor=g["anchor"], members=members, legs=legs))
            result["split"] = dict(start=str(early.index[0]), end=str(early.index[-1]),
                                   eligible=int(first.count()), rising=int(first.gt(0).sum()),
                                   median=float(first.median()), threshold=limit, rows=split)
    return result


def _matching_cells(prior):
    # For explanation only. Never use comparison returns to select today's names.
    prior = prior.dropna(axis=1)
    last20 = (1 + prior.tail(20) / 100).prod() - 1
    sigma = prior.std()
    # Returns and volatility quantiles are based on the whole prior cross section.
    return pd.DataFrame({
        "board": [symbol[:2] for symbol in prior.columns],
        "past": np.ceil(last20.rank(pct=True) * 10),
        "vol": np.ceil(sigma.rank(pct=True) * 5),
    }, index=prior.columns)


def _inspect(group, cells, amount, window, w):
    members = [group["anchor"], *group["peers"]]
    values = pd.Series(window["returns"])
    pool = cells.drop(index=members).join(values.rename("change")).dropna()
    comparisons = pool.groupby(["board", "past", "vol"]).change.agg(["count", "median"])
    matched = cells.loc[members].join(comparisons, on=["board", "past", "vol"])
    controls = matched.loc[matched["count"] >= 5, "median"]
    common = values.reindex(controls.index).dropna()

    def share(m):
        part = m[members]
        if part.isna().any().any() or m.sum().sum() <= 0:
            return None
        return float(100 * part.sum().sum() / m.sum().sum())

    return dict(matched=len(common),
                matched_return=float(common.median()) if len(common) else None,
                control=float(controls.loc[common.index].median()) if len(common) else None,
                share=share(amount.tail(w)), old_share=share(amount.iloc[-w - 20:-w]))


def follow(previous, current):
    """Carry yesterday's membership forward, including failures and unquoted names."""
    before = previous["windows"][1]
    now = current["windows"][1]
    rows = []
    for g in before["groups"]:
        members = [g["anchor"], *g["peers"]]
        today = pd.Series([now["returns"].get(s, np.nan) for s in members])
        front = [s for s, ret in zip(members, today) if ret > 0 and ret >= now["threshold"]]
        rows.append(dict(anchor=g["anchor"], members=members, old_front=g["front"],
                         old_median=g["median"], front=front, retained=len(set(g["front"]) & set(front)),
                         rising=int(today.gt(0).sum()), observed=int(today.count()),
                         median=float(today.median()) if today.count() else None))
    return rows


def research(history, as_of, *, k=10, fraction=.10):
    days = sorted(history.loc[history.trade_date <= as_of.strftime("%Y%m%d"), "trade_date"].unique())
    if len(days) < HISTORY + 1:
        raise ValueError("昨日对照需要额外一个交易日")
    yesterday = date.fromisoformat(days[-2])
    prior = discover(history, yesterday, k=k, fraction=fraction)
    today = discover(history, as_of, k=k, fraction=fraction)
    today["previous"] = yesterday.isoformat()
    today["follow"] = follow(prior, today)
    panel, amount = _panel(history, as_of)
    cells = _matching_cells(panel.iloc[:-max(WINDOWS)])
    for w, data in today["windows"].items():
        for g in data["groups"][:5]:
            g.update(_inspect(g, cells, amount, data, w))
    return today
