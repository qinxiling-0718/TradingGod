"""Synthetic scenarios. No broker, workspace data or real journal."""
from datetime import date, datetime
from decimal import Decimal

import duckdb
import pytest

from market import draft
from paper import BENCH, CN, run

STOCK = "688000.SH"
FIRST = "2030-03-05"
SECOND = "2030-03-06"
PREVIOUS = "2030-03-04"


def at(day=FIRST, hms="09:00:00"):
    return datetime.fromisoformat(f"{day}T{hms}").replace(tzinfo=CN)


def order(code=STOCK, qty=200):
    return dict(code=code, qty=qty, thesis="synthetic recovery")


def plan(*orders, when=None, day=FIRST, mode="open"):
    return dict(as_of=(when or at()).isoformat(), day=day, mode=mode,
                question="breadth?", evidence="fixture", alternative="short covering",
                invalidation="reversal", review="next close", reason="limited exposure",
                orders=list(orders))


def packet(day=FIRST, previous=PREVIOUS, **bars):
    return dict(day=day, previous=previous, as_of=at(day, "15:05:00").isoformat(),
                source="synthetic", benchmark_adj_open=100, benchmark_adj_close=101, bars=bars)


@pytest.fixture
def account(tmp_path):
    def call(action, item=None, when=None, book="robot"):
        if when is None:
            when = at(item["day"], "16:00:00") if action == "close" else at()
        return run(tmp_path, book, action, item, now=when)

    call("start", when=at(PREVIOUS, "18:00:00"))
    return call


def test_open_and_immutable_history(account):
    assert account("start")["cash"] == 1000000
    data = plan(order())
    data["locked"] = "2000-01-01T08:00:00+08:00"
    assert account("plan", data)["pending"][0]["locked"] == at().isoformat()
    with pytest.raises(ValueError):
        account("plan", data)
    p = packet(**{STOCK: dict(state="ok", open=50, close=55)})
    out = account("close", p)
    assert out["holdings"] == {STOCK: 200} and out["cash"] == 990000
    assert out["equity"] == 1001000 and out["excess_pp"] == Decimal("-0.9")
    assert out["pending"] == []
    with pytest.raises(ValueError):
        account("close", p)
    with pytest.raises(ValueError):
        account("close", packet(SECOND, PREVIOUS))
    assert [x["type"] for x in account("history")] == ["start", "plan", "close"]
    p2 = packet(SECOND, FIRST, **{STOCK: dict(state="ok", open=51, close=45)})
    p2["actions"] = {STOCK: {"source": "synthetic", "cash_per_unit": "0.10"}}
    assert account("close", p2)["equity"] == 999020
    assert account("status")["notes"] == "no decision; carry"
    assert account("compare")["robot_mdd_pct"] < 0


@pytest.mark.parametrize("bad", [
    order("AAPL"), order("513100.SH"), order("518880.SH"), order("159941.SZ"),
    order("600000.SH", 101), order(STOCK, 100), order(STOCK, -200),
    order(STOCK, 0), order(STOCK, 200.5),
])
def test_outside_pool_lot_or_short(account, bad):
    with pytest.raises(ValueError):
        account("plan", plan(bad))
    assert not account("status")["pending"]


def test_approved_etf_and_time(account):
    proof = dict(source="fixture", index="fixture", holdings_check="fixture", pure_a=True)
    with pytest.raises(ValueError):
        account("etf", dict(proof, code="513050.SH"))
    with pytest.raises(ValueError):
        account("etf", dict(proof, code="588080.SH", pure_a=False))
    account("etf", dict(proof, code="588080.SH"))
    with pytest.raises(ValueError):
        account("plan", plan(when=at(SECOND)))
    with pytest.raises(ValueError):
        account("plan", plan(), when=at(FIRST, "09:25:00"))
    account("plan", plan(order("588080.SH", 100)))
    with pytest.raises(ValueError):
        account("close", packet(), when=at(FIRST, "14:59:00"))
    assert account("close", packet(**{"588080.SH": dict(state="ok", open=2, close=3)}))["equity"] == 1000100


def test_tick_first_visible_and_no_retroactive_fill(account):
    lock = at(FIRST, "10:00:00")
    decision = plan(order(), mode="tick", when=lock)
    account("plan", decision, when=lock)
    with pytest.raises(ValueError):
        account("plan", decision, when=lock)
    with pytest.raises(ValueError):
        account("plan", plan(order(qty=-200), mode="tick"), when=lock)
    def tick(a, b, px):
        return dict(at=at(FIRST, f"10:00:0{a}").isoformat(),
                    seen=at(FIRST, f"10:00:0{b}").isoformat(), price=px, state="ok")
    bar = dict(state="ok", open=1, close=70, coverage_from=at().isoformat(),
               feed="synthetic", ticks=[tick(0, 1, 10)])
    p = packet(**{STOCK: bar})
    with pytest.raises(ValueError):
        account("close", p)
    assert account("status")["pending"]
    bar["ticks"].append(dict(tick(1, 1, 50), seen=at(FIRST, "15:01:00").isoformat()))
    with pytest.raises(ValueError, match="invalid quote time"):
        account("close", p)
    bar["ticks"].pop()
    bar["ticks"] += [tick(3, 3, 55), tick(1, 5, 40), tick(2, 2, 50)]
    result = account("close", p)
    assert result["fills"][0]["price"] == 50 and result["equity"] == 1004000
    assert result["fills"][0]["seen_at"] == tick(2, 2, 50)["seen"]


def test_no_cash_or_tradability(account):
    account("plan", plan(order(), order(BENCH, 100), order("588000.SH", 100)))
    p = packet(**{STOCK: dict(state="verify", open=10000, close=50),
                  BENCH: dict(state="limit_up", open=4, close=4),
                  "588000.SH": dict(state="halt")})
    with pytest.raises(ValueError):
        account("close", p)
    p["bars"][STOCK]["state"] = "ok"
    out = account("close", p)
    assert out["equity"] == 1000000 and not out["holdings"]
    assert [x["reason"] for x in out["fills"]] == ["insufficient cash", "limit_up", "halt"]
    assert account("compare")["unfilled_orders"] == 3


def test_no_unearned_attribution(account):
    account("plan", plan())
    assert account("close", packet())["notes"] == "decision"
    assert account("compare")["actual_minus_robot_pp"] is None
    data = dict(scope="A+cash", days=[dict(day=FIRST, net_return="0.0015",
                                          receipt="synthetic", verified=True)])
    assert account("compare", data)["actual_minus_theory_pp"] is None
    account("start", book="intent")
    account("plan", plan(order()), book="intent")
    account("close", packet(**{STOCK: dict(state="ok", open=50, close=60)}), book="intent")
    result = account("compare", data)
    assert result["actual_minus_theory_pp"] == Decimal("-0.05")
    assert result["theory_minus_robot_pp"] == Decimal("0.2")
    assert result["actual_minus_robot_pp"] == Decimal("0.15")
    for invalid in [dict(data, scope="global"), dict(data, days=[]),
                    dict(data, days=[dict(data["days"][0], verified=False)])]:
        with pytest.raises(ValueError):
            account("compare", invalid)


def test_absent_human_plan_is_not_cash_decision(account):
    account("start", book="intent")
    account("close", packet())
    account("close", packet(), book="intent")
    assert account("compare")["theory_nav"] is None


def test_wait_and_absence_are_distinct(account):
    account("plan", plan())
    account("close", packet())
    account("close", packet(SECOND, FIRST))
    result = account("compare")
    assert result["wait_days"] == [FIRST] and result["absent_days"] == [SECOND]
    assert result["sessions"] == 2 and result["cash_pct"] == 100


def test_adjustment_in_draft_requires_review(account):
    account("plan", plan(order()))
    account("close", packet(**{STOCK: dict(state="ok", open=50, close=50)}))
    p = packet(SECOND, FIRST, **{STOCK: dict(state="ok", open=25, close=25,
                                           factors=[[SECOND, 2, "ok"], [FIRST, 1, "ok"]])})
    with pytest.raises(ValueError, match="corporate action"):
        account("close", p)
    p["actions"] = {STOCK: {"source": "synthetic split", "ratio": "2"}}
    out = account("close", p)
    assert out["holdings"][STOCK] == 400 and out["equity"] == 1000000


def test_draft_as_of_and_stale_data(account):
    with duckdb.connect(":memory:") as db:
        db.execute("""create table etf_bar as select '510300.SH' ts_code, d trade_date,
                   d event_time, k knowledge_time, 4.0 as open, 4.1 as close,
                   1.5 adj_factor, 1000 volume, 'ok' quality_flag, 'test' ingest_run_id
                   from (values (date '2030-03-04', timestamp '2030-03-04 15:00:00'),
                                (date '2030-03-05', timestamp '2030-03-05 18:00:00')) t(d,k)""")
        day = date.fromisoformat(FIRST)
        with pytest.raises(ValueError):
            draft(db, account("status"), day, at(FIRST, "17:59:59"))
        p = draft(db, account("status"), day, at(FIRST, "18:00:00"))
        assert p["previous"] == PREVIOUS and p["benchmark_adj_open"] == 6
        assert p["benchmark_adj_close"] == Decimal("6.15") and p["bars"] == {}
