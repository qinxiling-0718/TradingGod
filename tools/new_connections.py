"""Retrospective research on new co-movement. No input themes, names, holdings or trade rules."""
from __future__ import annotations

import argparse
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from tools.market_history import REPLAYS, load_history


def read_span(start: date, as_of: date, *, sync=False):
    """Read in segments so each calendar request is within the local history cache."""
    if start > as_of:
        raise ValueError("invalid replay interval")
    end, chunks, count = as_of, [], 90
    while True:
        try:
            part = load_history(end, sync=sync, count=count)
        except RuntimeError as exc:
            if not sync or "次/分钟" not in str(exc):
                raise
            time.sleep(62)
            part = load_history(end, sync=sync, count=count)
        chunks.append(part)
        days = sorted(part.trade_date.unique())
        combined = sorted({d for chunk in chunks for d in chunk.trade_date.unique()})
        missing = 69 - sum(d < start.strftime("%Y%m%d") for d in combined)
        if missing <= 0:
            break
        # Overlap one exchange session. Only fetch the remaining warmup once start is covered.
        end = date.fromisoformat(days[0])
        count = 90 if combined[0] > start.strftime("%Y%m%d") else missing + 1
    return pd.concat(chunks, ignore_index=True).drop_duplicates(["trade_date", "ts_code"])


def replay(frame, start: date, as_of: date, *, limit=20, max_corr=.20, multiple=2.0):
    """Emit each day's shortlist, then pair with recently shortlisted names. No later rows."""
    first, last = start.strftime("%Y%m%d"), as_of.strftime("%Y%m%d")
    data = frame.loc[frame.trade_date <= last]
    if (first > last or data.empty or data.trade_date.max() != last or limit < 1
            or data.duplicated(["trade_date", "ts_code"]).any()):
        raise ValueError("bad dates, coverage, limit or repeated observations")
    live = (data.vol.gt(0) & data.amount.gt(0) & data.pct_chg.gt(-100)
            & np.isfinite(data.pct_chg) & np.isfinite(data.amount))
    base = data[live].pivot(index="trade_date", columns="ts_code", values=["pct_chg", "amount"])
    returns, amount = base["pct_chg"], base["amount"]
    if len(returns.index) != data.trade_date.nunique():
        raise ValueError("empty market session")
    i0 = returns.index.searchsorted(first)
    if i0 < 69:
        raise ValueError("need 69 preceding market sessions")
    share = amount.div(amount.sum(axis=1), axis=0) * 10000
    baseline = share.shift(1).rolling(20, min_periods=20).median()
    change = share - baseline
    ratio = share / baseline
    rank = returns.rank(axis=1, ascending=False, method="min")
    rising = returns.gt(0) & rank.le(np.ceil(returns.count(axis=1) * .1), axis=0)
    event = rising & ratio.gt(1)
    unusual = rising & ratio.ge(multiple)
    excess = returns.sub(returns.median(axis=1), axis=0)
    tape, edges, coverage = [], [], []
    queue = []
    for i in range(i0 - 9, len(returns)):
        day = returns.index[i]
        passing = change.iloc[i][unusual.iloc[i]].sort_values(ascending=False, kind="stable")
        selected = list(passing.index[:limit])
        queue = (queue + [selected])[-10:]
        if i < i0:
            continue
        for place, code in enumerate(selected, 1):
            tape.append((day, code, place, returns.at[day, code], share.at[day, code],
                         ratio.at[day, code], change.at[day, code]))
        # One end has to be new on today's page. The other could have appeared earlier.
        seen = sorted(set().union(*queue))
        active = [c for c in seen if event.at[day, c]]
        old = excess.iloc[i - 69:i - 9][active].corr(min_periods=60)
        burst = event.iloc[i - 9:i + 1][active]
        pairs = set()
        for a in selected:
            for b in active:
                if a == b or (b, a) in pairs:
                    continue
                pairs.add((a, b))
                correlation = old.at[a, b]
                if not np.isfinite(correlation) or abs(correlation) >= max_corr:
                    continue
                joint = burst.index[burst[a] & burst[b]].tolist()
                if len(joint) >= 2:
                    edges.append((day, a, b, correlation, len(joint), ",".join(joint)))
        coverage.append((day, int(returns.iloc[i].count()), len(passing), len(selected), len(active)))
    return dict(
        tape=pd.DataFrame(tape, columns=["date", "code", "place", "pct", "share_bp", "multiple", "delta_bp"]),
        pairs=pd.DataFrame(edges, columns=["date", "a", "b", "old_corr", "times", "together"]),
        coverage=pd.DataFrame(coverage, columns=["date", "traded", "unusual", "selected", "active"]),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, type=date.fromisoformat)
    parser.add_argument("--as-of", required=True, type=date.fromisoformat)
    parser.add_argument("--out-dir", type=Path, default=REPLAYS)
    parser.add_argument("--sync", action="store_true")
    args = parser.parse_args()
    raw = read_span(args.start, args.as_of, sync=args.sync)
    output = replay(raw, args.start, args.as_of)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for key, result in output.items():
        file = args.out_dir / f"connections_{args.start:%Y%m%d}_{args.as_of:%Y%m%d}_{key}.csv"
        result.to_csv(file, index=False)
        print(file, len(result))
