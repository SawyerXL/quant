# coding: utf-8
"""Tests for daily-roll, date-meta gating and dry-run safety of built-in exec models."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(
        name, str(ROOT / "qmt_builtin" / filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


p3 = _load("p3_exec_daily_test", "model_p3_stock_execute_ready.py")
cb = _load("cb_exec_daily_test", "model_p2_cb_execute_ready.py")
plan = _load("p3_plan_daily_test", "p3_stock_plan.py")


def test_models_default_disabled_and_dynamic_date():
    assert p3.EXEC_ENABLED is False
    assert cb.EXEC_ENABLED is False
    assert p3.RUN_DATE == "AUTO"
    assert cb.EXEC_DATE == "AUTO"
    assert cb.CAPITAL == 700000.0
    assert cb.TOTAL_CAPITAL == 1000000.0
    assert cb.MAX_CB_INDUSTRY == 0.70


def test_parse_target_date_meta_is_fail_closed():
    today = "20261231"
    data = {"511990.SH": 2, "511991.SH": int(today), "600000.SH": 100}
    target, ok, reason = plan.parse_target(data, expected_date=today)
    assert ok is True and target == {"600000": 100}
    _, ok, reason = plan.parse_target(data, expected_date="20270104")
    assert ok is False and reason.startswith("stale_basket_date")
    nodate = {"511990.SH": 1}
    _, ok, reason = plan.parse_target(nodate, expected_date=today)
    assert ok is False and reason == "basket_date_missing"
    target, ok, _ = plan.parse_target(data)  # old callers without date still work
    assert ok is True and target == {"600000": 100}


def test_p3_daily_roll_resets_latches_and_cache():
    p3._STATE = {"date": None}
    p3._SENT.clear()
    p3._BASKET_CACHE["x"] = {"a": 1}
    assert p3._roll_day("2026-12-31") is True
    p3._SENT.add(("600000", "BUY", 0))
    assert p3._roll_day("2026-12-31") is False
    assert p3._SENT
    assert p3._roll_day("2027-01-04") is True
    assert not p3._SENT and p3._BASKET_CACHE == {}


def test_cb_daily_roll_resets_latches_and_cache():
    cb._STATE = {"date": None, "sent": {}, "failed": {}, "done": False}
    cb._BASKET_CACHE["x"] = {"a": 1}
    assert cb._roll_day("2026-12-31") is True
    cb._STATE["sent"]["110085"] = "BUY"
    cb._STATE["done"] = True
    assert cb._roll_day("2026-12-31") is False
    assert cb._STATE["sent"]
    assert cb._roll_day("2027-01-04") is True
    assert cb._STATE["sent"] == {} and cb._STATE["done"] is False
    assert cb._BASKET_CACHE == {}


def test_p3_basket_once_does_not_cache_missing(monkeypatch):
    p3._BASKET_CACHE.clear()
    calls = {"n": 0}

    def fake_load(ctx, name):
        calls["n"] += 1
        if calls["n"] < 2:
            return None
        return {"511990.SH": 1, "511991.SH": 20261231}

    monkeypatch.setattr(p3, "_read_basket_open", lambda name: None)
    ctx = type("Ctx", (), {"load_stk_vol_list": staticmethod(fake_load)})()
    assert p3._basket_once(ctx, "target_a_g0.csv") is None
    assert "target_a_g0.csv" not in p3._BASKET_CACHE
    got = p3._basket_once(ctx, "target_a_g0.csv")
    assert got is not None and calls["n"] == 2
    p3._basket_once(ctx, "target_a_g0.csv")
    assert calls["n"] == 2  # truthy data cached within day


def test_p3_disabled_dryrun_prints_plan_without_orders(monkeypatch):
    today = int(p3._today_compact())
    p3._STATE = {"date": None}
    p3._SENT.clear()
    p3._BASKET_CACHE.clear()
    monkeypatch.setattr(p3, "BASKET_DIR", str(ROOT / "qmt_builtin"))
    monkeypatch.setattr(p3, "EXEC_ENABLED", False)

    def fake_basket(ctx, name):
        if name == "target_a_g0.csv":
            return {"511990.SH": 1, "511991.SH": today}
        if name == "target_a_g1.csv":
            return {"511990.SH": 2, "511991.SH": today, "600000.SH": 100}
        if name == "industry_code.csv":
            return {"511990.SH": 1, "600000.SH": 1}
        return None

    monkeypatch.setattr(p3, "_basket_once", fake_basket)
    monkeypatch.setattr(p3, "_date_ok", lambda: True)
    monkeypatch.setattr(p3, "_time_ok", lambda: True)
    monkeypatch.setattr(p3, "_positions", lambda: {})
    monkeypatch.setattr(p3, "_inflight", lambda: {})
    monkeypatch.setattr(p3, "_prices", lambda ctx, codes: {"600000": 10.0})
    monkeypatch.setattr(p3, "_refs", lambda prices, pos: {"600000": 10.0})
    monkeypatch.setattr(p3, "_st_codes", lambda ctx, codes: set())
    monkeypatch.setattr(p3, "_industry_map", lambda ctx: {"600000": "1"})
    monkeypatch.setattr(p3, "_account", lambda: {"total": 300000.0})
    monkeypatch.setattr(p3, "passorder",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("order")),
                        raising=False)

    class Ctx:
        barpos = 1

    p3.exec_timer(Ctx())
    assert p3._SENT == set()


def test_cb_disabled_dryrun_and_stale_date_abort(monkeypatch):
    cb._STATE = {"date": None, "sent": {}, "failed": {}, "done": False}
    cb._BASKET_CACHE.clear()
    monkeypatch.setattr(cb, "EXEC_ENABLED", False)
    monkeypatch.setattr(cb, "_date_ok", lambda: True)
    monkeypatch.setattr(cb, "_time_window_ok", lambda: True)
    monkeypatch.setattr(cb, "_account", lambda: {"total": 9968825.0})
    monkeypatch.setattr(cb, "_positions", lambda: {})
    monkeypatch.setattr(cb, "_inflight", lambda: {})
    monkeypatch.setattr(cb, "_dump_orders", lambda codes: None)
    monkeypatch.setattr(cb, "passorder",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("order")),
                        raising=False)
    class Ctx:
        barpos = 1

    today = int(cb._today_compact())
    old = today - 100
    monkeypatch.setattr(cb, "_basket_once", lambda ctx, name: {
        "511990.SH": 2, "511991.SH": old, "110085.SH": 220})
    cb.exec_timer(Ctx())
    assert cb._STATE["sent"] == {}
    monkeypatch.setattr(cb, "_basket_once", lambda ctx, name: {
        "511990.SH": 2, "511991.SH": today, "110085.SH": 220})
    monkeypatch.setattr(cb, "_price_one", lambda ctx, code: 96.0)
    monkeypatch.setattr(cb, "_limit_prices", lambda ctx, code: (115.0, 77.0, "detail"))
    cb.exec_timer(Ctx())
    assert cb._STATE["sent"] == {}  # disabled -> plan only, no orders


def test_cb_sell_rotation_plans_and_uses_sell_opt_type(monkeypatch):
    cb._STATE = {"date": None, "sent": {}, "failed": {}, "done": False}
    cb._BASKET_CACHE.clear()
    monkeypatch.setattr(cb, "EXEC_ENABLED", True)
    monkeypatch.setattr(cb, "_date_ok", lambda: True)
    monkeypatch.setattr(cb, "_time_window_ok", lambda: True)
    monkeypatch.setattr(cb, "_account", lambda: {"total": 9968825.0})
    monkeypatch.setattr(cb, "_positions", lambda: {
        "110085": {"volume": 220, "can_use": 220, "mv": 21152.0, "last": 96.1}})
    monkeypatch.setattr(cb, "_inflight", lambda: {})
    monkeypatch.setattr(cb, "_dump_orders", lambda codes: None)
    today = int(cb._today_compact())
    monkeypatch.setattr(cb, "_basket_once", lambda ctx, name: {
        "511990.SH": 1, "511991.SH": today})  # valid empty CB target
    monkeypatch.setattr(cb, "_price_one", lambda ctx, code: 96.0)
    monkeypatch.setattr(cb, "_limit_prices", lambda ctx, code: (115.0, 77.0, "detail"))
    calls = []
    monkeypatch.setattr(cb, "passorder",
                        lambda *args: calls.append(args), raising=False)

    class Ctx:
        barpos = 1

    cb.exec_timer(Ctx())
    assert len(calls) == 1
    args = calls[0]
    assert args[0] == 24 and args[1] == 1101
    assert args[3] == "110085.SH" and args[6] == 220
    assert args[5] == 94.08  # 96*0.98 tick-normalized
    assert cb._STATE["sent"]["110085"] == "SELL"


def test_p3_risk_halt_uses_notional_equity_and_survives_day_roll():
    p3._STATE = {"date": None}
    p3._SENT.clear()
    halt, _ = p3._risk_halt({"total": 10_000_000.0})
    assert halt is False
    halt, _ = p3._risk_halt({"total": 10_000_000.0})
    assert halt is False
    halt, reason = p3._risk_halt({"total": 9_840_000.0})
    assert halt is True and "drawdown_halt" in reason
    assert p3._risk_halt({"total": 0})[0] is True
    base = p3._STATE.get("risk_base_total")
    p3._roll_day("2026-12-31")
    p3._roll_day("2027-01-04")
    assert p3._STATE.get("risk_base_total") == base


def test_cb_risk_halt_uses_notional_equity_and_survives_day_roll():
    cb._STATE = {"date": None, "sent": {}, "failed": {}, "done": False}
    halt, _ = cb._risk_halt({"total": 10_000_000.0})
    assert halt is False
    halt, reason = cb._risk_halt({"total": 9_840_000.0})
    assert halt is True and "drawdown_halt" in reason
    base = cb._STATE.get("risk_base_total")
    cb._roll_day("2026-12-31")
    cb._roll_day("2027-01-04")
    assert cb._STATE.get("risk_base_total") == base


def test_p3_plan_halt_blocks_new_buys_but_keeps_sells():
    pos = {"600000": {"volume": 200, "can_use": 200, "mv": 2000.0,
                      "last": 10.0}}
    args = ({"600000": 300}, pos, {}, {"600000": 10.0},
            {"600000": 10.0}, {"600000": "1"}, set())
    halted = plan.plan_orders(*args, capital=300000, halt=True)
    assert halted["buys"] == []
    assert any(b.get("reason") == "drawdown_halt"
               for b in halted["blocked"])
    ok = plan.plan_orders(*args, capital=300000, halt=False)
    assert ok["buys"]
    # full exit still allowed under halt
    exit_plan = plan.plan_orders({}, pos, {}, {"600000": 10.0},
                                 {"600000": 10.0}, {"600000": "1"}, set(),
                                 capital=300000, halt=True)
    assert exit_plan["sells"] and exit_plan["buys"] == []


def test_cb_halt_blocks_buys_but_sells_rotation_allowed(monkeypatch):
    today = int(cb._today_compact())
    cb._STATE = {"date": None, "sent": {}, "failed": {}, "done": False,
                 "risk_base_total": 10_000_000.0,
                 "risk_peak_equity": 1_000_000.0}
    cb._BASKET_CACHE.clear()
    monkeypatch.setattr(cb, "EXEC_ENABLED", True)
    monkeypatch.setattr(cb, "_date_ok", lambda: True)
    monkeypatch.setattr(cb, "_time_window_ok", lambda: True)
    monkeypatch.setattr(cb, "_account", lambda: {"total": 9_840_000.0})
    monkeypatch.setattr(cb, "_positions", lambda: {
        "110085": {"volume": 220, "can_use": 220, "mv": 21152.0,
                   "last": 96.1}})
    monkeypatch.setattr(cb, "_inflight", lambda: {})
    monkeypatch.setattr(cb, "_dump_orders", lambda codes: None)
    monkeypatch.setattr(cb, "_price_one", lambda ctx, code: 96.0)
    monkeypatch.setattr(cb, "_limit_prices",
                        lambda ctx, code: (115.0, 77.0, "detail"))
    calls = []
    monkeypatch.setattr(cb, "passorder",
                        lambda *args: calls.append(args), raising=False)
    class Ctx:
        barpos = 1

    # target wants more 110085 -> halted buys must not send
    monkeypatch.setattr(cb, "_basket_once", lambda ctx, name: {
        "511990.SH": 2, "511991.SH": today, "110085.SH": 330})
    cb.exec_timer(Ctx())
    assert calls == []
    # target empty -> sell rotation allowed even when halted
    cb._BASKET_CACHE.clear()
    monkeypatch.setattr(cb, "_basket_once", lambda ctx, name: {
        "511990.SH": 1, "511991.SH": today})
    cb.exec_timer(Ctx())
    assert len(calls) == 1 and calls[0][0] == 24
