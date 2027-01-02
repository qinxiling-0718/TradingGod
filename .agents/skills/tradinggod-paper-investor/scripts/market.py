"""Build a review-only EOD packet from the public market tables (read-only)."""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, time
from pathlib import Path

import duckdb

from paper import BENCH, CN, ETF, check, encode, price, run


def draft(db, state, day, now):
    check(datetime.combine(day, time(15), CN) <= now, "wait for session close")
    cutoff = now.astimezone(CN).replace(tzinfo=None)

    def records(table, code, field="trade_date", after=None, count=None):
        # Table and column names are internal constants. No raw SQL from CLI or ledger.
        sql = f"""select * from {table}
                  where ts_code=? and {field}<=? and event_time<=? and knowledge_time<=?"""
        args = [code, day, cutoff, cutoff]
        if table == "equity_bar":
            sql += " and freq='1d'"
        if after:
            sql += f" and {field}>=?"
            args.append(after)
        sql += f" order by {field} desc, knowledge_time desc"
        if count:
            sql += " limit ?"
            args.append(count)
        rows = db.execute(sql, args)
        names = [x[0] for x in rows.description]
        return [dict(zip(names, r)) for r in rows.fetchall()]

    refs = records("etf_bar", BENCH, count=2)
    check(len(refs) == 2 and refs[0]["trade_date"] == day and refs[1]["trade_date"] < day,
          "benchmark missing; do not substitute a stale date")
    check(all(x["quality_flag"] == "ok" and price(x["volume"]) for x in refs),
          "verify benchmark data")
    ref, prev = refs[0], refs[1]["trade_date"]
    factor = price(ref["adj_factor"])
    output = dict(day=str(day), previous=str(prev), as_of=now.isoformat(),
                  source=f"etf_bar / {BENCH} / {ref['ingest_run_id']}",
                  benchmark_adj_open=price(ref["open"]) * factor,
                  benchmark_adj_close=price(ref["close"]) * factor,
                  benchmark_evidence=refs, bars={}, actions={})
    codes = set(state["holdings"])
    for p in state["pending"]:
        if p["day"] == str(day):
            codes.update(o["code"] for o in p["orders"])
    for code in sorted(codes):
        fund = code in ETF or code in state["etfs"]
        rows = records("etf_bar" if fund else "equity_bar", code, after=prev)
        factors = rows if fund else records("adj_factor", code, after=prev)
        bar = dict(state="verify", evidence=rows,
                   factors=[(x["trade_date"], x["adj_factor"], x["quality_flag"]) for x in factors],
                   action_evidence=records("corporate_action", code, "ex_date", day))
        if rows and rows[0]["trade_date"] == day and rows[0]["quality_flag"] == "ok":
            bar.update(open=rows[0]["open"], close=rows[0]["close"])
        output["bars"][code] = bar
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--account", choices=["robot", "intent"], default="robot")
    args = parser.parse_args()
    try:
        root = Path.cwd()
        now = datetime.now(CN)
        state = run(root, args.account, "status")
        with duckdb.connect(str(root / "data" / "trading_god.duckdb"), read_only=True) as conn:
            packet = draft(conn, state, args.day, now)
        path = root / "reports" / "paper" / f"{args.account}-{args.day}-{now:%H%M%S%f}-draft.json"
        with path.open("x", encoding="utf-8") as stream:
            stream.write(encode(packet))
        print(path)
        print("Check calendar, actions, trading status, quotes and evidence before close.", file=sys.stderr)
    except (duckdb.Error, ArithmeticError, KeyError, TypeError, ValueError, OSError) as exc:
        parser.exit(2, f"market: {exc}\n")
