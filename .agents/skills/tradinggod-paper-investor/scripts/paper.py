"""Isolated paper journals. No broker, outbound messaging or writes to TradingGod data."""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

CN = timezone(timedelta(hours=8))
CAPITAL = Decimal("1000000.00")
BENCH = "510300.SH"
ETF = {BENCH, "510880.SH", "588000.SH", "159915.SZ"}
STOCK = re.compile(r"(?:(?:60[0135]|688)\d{3}\.SH|(?:00[0123]|30[01])\d{3}\.SZ|(?:920|[48]\d\d)\d{3}\.BJ)")
# Only actual ordinary A shares are eligible, never CDRs or B shares.
FUND = re.compile(r"(?:5\d{5}\.SH|1[56]\d{4}\.SZ)")


def check(flag, message):
    if not flag:
        raise ValueError(message)


def num(x):
    d = Decimal(str(x))
    check(d.is_finite(), "invalid number")
    return d


def money(x):
    return num(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def price(x):
    d = num(x)
    check(d > 0, "positive price required")
    return d


def clock(s):
    dt = datetime.fromisoformat(s)
    check(dt.utcoffset() == CN.utcoffset(None), "timestamp requires +08:00")
    return dt


def need_text(obj, *fields):
    for name in fields:
        check(isinstance(obj.get(name), str) and obj[name].strip(), f"missing {name}")


def decode(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_float=Decimal)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, default=str, allow_nan=False)


def market_time(t):
    return (time(9, 30) <= t <= time(11, 30) or time(13) <= t <= time(15))


def allowed(code, etfs):
    return bool(STOCK.fullmatch(code)) or code in ETF or code in etfs


def decision(state, p, now):
    need_text(p, "as_of", "day", "mode", "question", "evidence", "alternative",
              "invalidation", "review", "reason")
    cutoff = clock(p["as_of"])
    day = date.fromisoformat(p["day"])
    check(cutoff <= now, "future information")
    check(day.isoformat() == p["day"] and day.weekday() < 5, "invalid session")
    check(day >= now.date() and p["day"] > state["last"], "past or settled session")
    check(clock(state["created"]) < datetime.combine(day, time(9, 25), CN),
          "wait for first full session after inception")
    check(not state["pending"] or state["pending"][0]["day"] == p["day"],
          "settle pending day first")
    if p["mode"] == "open":
        check(now < datetime.combine(day, time(9, 25), CN), "open already locked")
        check(not state["pending"], "only one opening plan per day")
    else:
        check(p["mode"] == "tick" and day == now.date() and market_time(now.time())
              and now.time() < time(15), "tick plan requires live session")
        check(not any(old["mode"] == "tick" and old["as_of"] == p["as_of"]
                      and old["orders"] == p["orders"] for old in state["pending"]),
              "duplicate intraday decision")
    orders = p["orders"]
    check(isinstance(orders, list), "orders must be a list")
    seen = set()
    for o in orders:
        need_text(o, "code", "thesis")
        code, qty = o["code"], o["qty"]
        check(allowed(code, state["etfs"]), f"outside A-share pool: {code}")
        check(code not in seen and type(qty) is int and qty != 0, "one signed integer quantity per symbol")
        seen.add(code)
        if qty > 0:
            if code.startswith("688"):
                check(qty >= 200, "paper STAR minimum 200")
            elif code.endswith(".BJ"):
                check(qty >= 100, "paper BSE minimum 100")
            else:
                check(qty % 100 == 0, "paper buy lot 100")
        else:
            check(-qty <= state["holdings"].get(code, 0), "cannot sell unowned units")
    return {**p, "locked": now.isoformat()}


def quote(plan, bar, day, now):
    check(bar["state"] in {"ok", "limit_up", "limit_down", "halt"}, "unverified market state")
    if bar["state"] == "halt":
        return None, None, None, "halt"
    locked = clock(plan["locked"])
    if plan["mode"] == "open":
        check(locked < datetime.combine(day, time(9, 25), CN), "late opening order")
        return price(bar["open"]), "open", None, bar["state"]
    check(clock(bar["coverage_from"]) <= locked, "missing start of quote coverage")
    need_text(bar, "feed")
    best = None
    unique = set()
    for tick in bar["ticks"]:
        at = clock(tick["at"])
        seen = clock(tick["seen"])
        check(at.date() == day and market_time(at.time()) and at <= seen <= now
              and seen <= datetime.combine(day, time(15), CN), "invalid quote time")
        check(at not in unique, "one observation per quote timestamp")
        unique.add(at)
        if at > locked and (best is None or (seen, at) < best[:2]):
            best = seen, at, price(tick["price"]), tick["state"]
    check(best is not None, "no verified post-decision quote")
    return best[2], best[1].isoformat(), best[0], best[3]


def settle(state, m, now):
    need_text(m, "day", "previous", "source", "as_of")
    day = date.fromisoformat(m["day"])
    prev = date.fromisoformat(m["previous"])
    check(prev < day and day.weekday() < 5 and str(day) == m["day"], "invalid trading day")
    check(datetime.combine(day, time(15), CN) <= clock(m["as_of"]) <= now, "close not available")
    pending = state["pending"]
    if state["last"]:
        check(str(prev) == state["last"], "missing intervening settlement")
    else:
        start = clock(state["created"])
        check(datetime.combine(prev, time(9, 25), CN) <= start < datetime.combine(day, time(9, 25), CN),
              "first mark must be the first full session after inception")
    check(all(p["day"] >= m["day"] for p in pending), "unsettled earlier decision")
    plans = [p for p in pending if p["day"] == m["day"]]
    for p in plans:
        check(clock(p["locked"]) >= datetime.combine(prev, time(9, 25), CN), "skipped opening session")
    bars = m["bars"]
    cash = num(state["cash"])
    pos = dict(state["holdings"])
    for code in pos:
        bar = bars[code]
        if bar.get("action_evidence") and code not in m.get("actions", {}):
            need_text(bar, "action_review")
        factors = bar.get("factors")
        if factors is not None and (len(factors) != 2 or
                any(x[2] != "ok" for x in factors) or factors[0][1] != factors[1][1]):
            check(code in m.get("actions", {}) or str(bar.get("action_review") or "").strip(),
                  "verify corporate action or missing adjustment factor")
    for code, event in m.get("actions", {}).items():
        need_text(event, "source")
        units = pos[code]
        credit = money(units * num(event.get("cash_per_unit", 0)))
        new = num(event.get("ratio", 1)) * units
        check(credit >= 0 and new > 0 and new == int(new), "unresolved corporate action")
        cash += credit
        pos[code] = int(new)
    available = dict(pos)
    events = []
    for p in plans:
        for step, o in enumerate(p["orders"]):
            code = o["code"]
            bar = bars[code]
            px, stamp, seen, status = quote(p, bar, day, clock(m["as_of"]))
            check(status in {"ok", "halt", "limit_up", "limit_down"}, "unverified market state")
            priority = seen or datetime.combine(day, time(9, 25), CN)
            events.append((priority, o["qty"] > 0, p["locked"], step, o, px, stamp, seen, status))
    fills = []
    for _, buy, lock, _, o, px, stamp, seen, status in sorted(events, key=lambda e: e[:4]):
        code, qty = o["code"], o["qty"]
        reason = None
        if status == "halt" or status == ("limit_up" if buy else "limit_down"):
            reason = status
        elif not buy and available.get(code, 0) < -qty:
            reason = "T+1 or already sold"
        elif buy and money(qty * px) > cash:
            reason = "insufficient cash"
        if not reason:
            cash -= money(qty * px)
            pos[code] = pos.get(code, 0) + qty
            if not buy:
                available[code] -= abs(qty)
        fills.append(dict(code=code, requested=qty, filled=0 if reason else qty, price=px,
                          quote_at=stamp, seen_at=seen.isoformat() if seen else None,
                          locked=lock, reason=reason, thesis=o["thesis"]))
    pos = {c: q for c, q in pos.items() if q}
    for code in pos:
        check(bars[code]["state"] in {"ok", "limit_up", "limit_down", "halt"}, "missing status")
        if bars[code]["state"] == "halt":
            need_text(bars[code], "mark_source")
    equity = cash + sum(money(q * price(bars[c]["close"])) for c, q in pos.items())
    check(equity > 0 and cash >= 0 and all(q > 0 for q in pos.values()), "invalid NAV")
    base = price(state.get("base") or m["benchmark_adj_open"])
    bnav = price(m["benchmark_adj_close"]) / base
    return dict(day=m["day"], cash=cash, holdings=pos, equity=equity, base=base,
                benchmark_nav=bnav, excess_pp=100 * (equity / CAPITAL - bnav),
                fills=fills, notes="decision" if plans else "no decision; carry",
                peak=max(num(state["peak"]), equity))


def status(log):
    check(log and log[0]["type"] == "start", "run start first")
    current = dict(created=log[0]["at"], account=log[0]["account"], cash=CAPITAL, holdings={},
                   equity=CAPITAL, peak=CAPITAL, pending=[], last="", etfs={})
    for entry in log[1:]:
        if entry["type"] == "etf":
            current["etfs"][entry["code"]] = entry["source"]
        elif entry["type"] == "plan":
            current["pending"].append(entry["plan"])
        elif entry["type"] == "close":
            mark = entry["mark"]
            current.update(mark, last=mark["day"], pending=[
                p for p in current["pending"] if p["day"] > mark["day"]])
    current["drawdown_pct"] = 100 * (num(current["equity"]) / num(current["peak"]) - 1)
    return current


def marks(log):
    return {e["mark"]["day"]: e["mark"] for e in log if e["type"] == "close"}


def compare(log, intent=(), actual=None):
    # Use only aligned, consecutive after-cost daily returns from a verified real account.
    r, t = marks(log), marks(intent)
    check(r, "no settled period")
    last = list(r)[-1]
    nav = num(r[last]["equity"]) / CAPITAL
    b = num(r[last]["benchmark_nav"])
    values = [CAPITAL] + [num(x["equity"]) for x in r.values()]
    high = CAPITAL
    dd = Decimal(0)
    for v in values:
        high = max(high, v)
        dd = min(dd, v / high - 1)
    same = list(r) == list(t) and all(
        t[d]["notes"] == "decision" and num(r[d]["benchmark_nav"]) == num(t[d]["benchmark_nav"])
        for d in r)
    theory = num(t[last]["equity"]) / CAPITAL if same else None
    a = None
    if actual is not None:
        check(actual.get("scope") == "A+cash", "actual scope mismatch")
        rows = actual["days"]
        check([x["day"] for x in rows] == list(r), "actual dates must match exactly")
        a = Decimal(1)
        for x in rows:
            need_text(x, "receipt")
            check(x["verified"] is True, "unverified actual")
            a *= price(1 + num(x["net_return"]))
    def spread(x, y):
        return None if x is None or y is None else (x - y) * 100

    return dict(first=next(iter(r)), last=last, robot_nav=nav, benchmark_nav=b,
                sessions=len(r), absent_days=[d for d in r if r[d]["notes"] != "decision"],
                wait_days=[d for d in r if r[d]["notes"] == "decision" and not r[d]["fills"]],
                unfilled_orders=sum(not x["filled"] for m in r.values() for x in m["fills"]),
                cash_pct=100 * num(r[last]["cash"]) / num(r[last]["equity"]),
                robot_excess_pp=spread(nav, b), robot_mdd_pct=100 * dd,
                theory_nav=theory, actual_nav=a, theory_excess_pp=spread(theory, b),
                actual_excess_pp=spread(a, b), actual_minus_robot_pp=spread(a, nav),
                actual_minus_theory_pp=spread(a, theory), theory_minus_robot_pp=spread(theory, nav))


def read(db):
    return [json.loads(x[0]) for x in db.execute("select data from journal order by seq")]


def run(root, account, cmd, item=None, now=None):
    now = now or datetime.now(CN)
    check(account in ("robot", "intent"), "unknown book")
    folder = root / "reports" / "paper"
    path = folder / (account + ".sqlite3")
    if cmd == "start":
        folder.mkdir(exist_ok=True, parents=True)
    else:
        check(path.is_file(), "run start first")
    db = sqlite3.connect(path)
    try:
        db.execute("begin immediate")
        db.execute("create table if not exists journal (seq integer primary key, data text not null)")
        log = read(db)
        if cmd == "history":
            return log
        if cmd == "status" or (cmd == "start" and log):
            return status(log)
        if cmd == "compare":
            check(account == "robot", "compare from robot")
            other = run(root, "intent", "history") if (folder / "intent.sqlite3").is_file() else []
            return compare(log, other, item)
        row = dict(type=cmd, at=now.isoformat(), account=account)
        if cmd == "start":
            row.update(capital=CAPITAL, benchmark=BENCH, version=1)
        else:
            state = status(log)
            check(now >= clock(log[-1]["at"]), "time reversal")
            if cmd == "plan":
                row["plan"] = decision(state, item, now)
            elif cmd == "close":
                row.update(packet=item, mark=settle(state, item, now))
            elif cmd == "etf":
                need_text(item, "code", "source", "index", "holdings_check")
                check(FUND.fullmatch(item["code"]) and item["code"] not in
                      {"518880.SH","513100.SH","513180.SH","513050.SH"} and
                      not item["code"].startswith(("513", "518", "517", "520", "511")) and
                      item.get("pure_a") is True, "needs verified domestic A-only ETF")
                row.update(code=item["code"], source=item["source"], proof=item)
            else:
                raise ValueError("unknown command")
        db.execute("insert into journal(data) values (?)", (encode(row),))
        db.commit()
        return status(log + [row])
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", choices=["robot", "intent"], default="robot")
    parser.add_argument("command", choices=["start","status","history","plan","etf","close","compare"])
    parser.add_argument("file", nargs="?")
    args = parser.parse_args()
    try:
        if args.command in ("plan","etf","close"):
            check(args.file, "JSON input file required")
        print(encode(run(Path.cwd(), args.account, args.command, decode(args.file) if args.file else None)))
    except (ValueError, KeyError, TypeError, ArithmeticError, OSError, sqlite3.Error) as exc:
        parser.exit(2, f"paper: {exc}\n")
