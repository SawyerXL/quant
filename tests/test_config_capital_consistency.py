"""资金常量一致性（2026-10-23；2027-01-02 审计收紧）：实盘链各脚本、
风控预检与 QMT 执行模型共用同一资金/风控口径，任何一处漂移都必须 fail-closed。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import check_config_alignment as c


def _vals(stock=300_000, cb=700_000):
    total = stock + cb
    return {
        ("scripts/daily_signal_a_grouped.py", "GROUP_CAPITAL"): stock // 2,
        ("scripts/daily_signal_a_grouped.py", "GROUPS"): {"g0": 2, "g1": 7},
        ("scripts/cb_signal.py", "CB_CAPITAL"): cb,
        ("scripts/qmt_nav_track.py", "NOTIONAL"): stock,
        ("scripts/qmt_nav_track.py", "NOTIONAL_CB"): cb,
        ("scripts/cash_sweep.py", "STOCK_CAPITAL"): stock,
        ("scripts/daily_signal_a_v2.py", "TRACK_A_CAPITAL"): stock,
        ("scripts/cb_rebalance_preview.py", "CB_CAPITAL"): cb,
        ("scripts/risk_precheck.py", "STOCK_CAPITAL"): float(stock),
        ("scripts/risk_precheck.py", "CB_CAPITAL"): float(cb),
        ("scripts/risk_precheck.py", "TOTAL_CAPITAL"): float(total),
        ("qmt_builtin/model_p3_stock_execute_ready.py", "CAPITAL"): float(stock),
        ("qmt_builtin/model_p3_stock_execute_ready.py", "TOTAL_CAPITAL"): float(total),
        ("qmt_builtin/model_p3_stock_execute_ready.py", "MAX_DRAWDOWN"): 0.15,
        ("qmt_builtin/model_p2_cb_execute_ready.py", "CAPITAL"): float(cb),
        ("qmt_builtin/model_p2_cb_execute_ready.py", "TOTAL_CAPITAL"): float(total),
        ("qmt_builtin/model_p2_cb_execute_ready.py", "MAX_DRAWDOWN"): 0.15,
        ("qmt_builtin/model_p2_cb_execute_ready.py", "MAX_ORDER"): 100_000.0,
    }


def _install(monkeypatch, vals):
    monkeypatch.setattr(c, "_const", lambda p, n: vals.get((p, n)))


def test_active_30_70_plan_aligned(monkeypatch):
    _install(monkeypatch, _vals())
    assert c.capital_alignment_issues() == []
    assert c.capital_section() is True


def test_partial_switch_detected(monkeypatch):
    vals = _vals()
    vals[("scripts/daily_signal_a_grouped.py", "GROUP_CAPITAL")] = 100_000
    _install(monkeypatch, vals)
    issues = c.capital_alignment_issues()
    assert any("stock capital inconsistent" in i for i in issues)
    assert c.capital_section() is False


def test_missing_constant_fails(monkeypatch):
    vals = _vals()
    vals.pop(("scripts/cash_sweep.py", "STOCK_CAPITAL"))
    _install(monkeypatch, vals)
    issues = c.capital_alignment_issues()
    assert any("missing" in i for i in issues)
    assert c.capital_section() is False


def test_plan_mismatch_enforced_for_active_plan(monkeypatch):
    # 内部互等但仍停在旧口径，必须在声明计划下失败（旧检查器对 30/70 不判）
    _install(monkeypatch, _vals(stock=1_000_000, cb=600_000))
    assert c.capital_section() is False
    assert any("plan mismatch" in i for i in c.capital_alignment_issues())


def test_execution_model_capital_or_halt_drift_detected(monkeypatch):
    vals = _vals()
    vals[("qmt_builtin/model_p3_stock_execute_ready.py", "CAPITAL")] = 500_000.0
    vals[("qmt_builtin/model_p2_cb_execute_ready.py", "MAX_DRAWDOWN")] = 0.20
    _install(monkeypatch, vals)
    issues = c.capital_alignment_issues()
    assert any("P3_STOCK_EXEC CAPITAL" in i for i in issues)
    assert any("P2_CB_EXEC MAX_DRAWDOWN" in i for i in issues)


def test_unknown_plan_fails(monkeypatch):
    monkeypatch.setattr(c, "CAPITAL_PLAN", "bogus")
    _install(monkeypatch, _vals())
    assert c.capital_section() is False
    assert any("unknown CAPITAL_PLAN" in i for i in c.capital_alignment_issues())
