"""受控研究流水线状态机测试（2026-12-27）。"""
import json
from pathlib import Path

import pytest

from scripts import research_pipeline as rp

GOOD = {
    "hypothesis_id": "H-TEST-1",
    "title": "test hypothesis",
    "mechanism": "institutional mechanism",
    "institutional_root": "institutional_arbitrage",
    "data_sources": ["local parquet"],
    "universe": "CSI800 PIT",
    "signal_time": "T_close",
    "entry_time": "T+1_open",
    "horizon": "5d",
    "cost_assumption": "20bp",
    "mde": "1.2pp",
    "criteria": ["alpha>=MDE", "OOS同号"],
    "oos_plan": "2024-2026 只用一次",
    "multiple_testing_n": 120,
    "kill_criteria": ["OOS<MDE"],
    "status": "draft",
}


def _fresh(tmp_path):
    led = tmp_path / "pipe.jsonl"
    art = tmp_path / "result.json"
    art.write_text('{"ok": true}', encoding="utf-8")
    return led, art


def test_register_gate_and_n_monotonic(tmp_path):
    led, art = _fresh(tmp_path)
    with pytest.raises(ValueError):
        rp.register(led, "H1", GOOD, "known", by="user")  # not proposed
    rp.propose(led, "H1", "t1")
    bad = {k: v for k, v in GOOD.items() if k != "mde"}
    with pytest.raises(ValueError, match="research_gate"):
        rp.register(led, "H1", bad, "known", by="user")
    with pytest.raises(ValueError, match="known_data"):
        rp.register(led, "H1", GOOD, "", by="user")
    with pytest.raises(ValueError, match="人类"):
        rp.register(led, "H1", GOOD, "known", by="agent")
    rp.register(led, "H1", GOOD, "known", by="user")
    rp.propose(led, "H2", "t2")
    with pytest.raises(ValueError, match="递增"):
        rp.register(led, "H2", {**GOOD, "hypothesis_id": "H2",
                                "multiple_testing_n": 119},
                    "known", by="user")
    with pytest.raises(ValueError, match="已被"):
        rp.register(led, "H2", {**GOOD, "hypothesis_id": "H2",
                                "multiple_testing_n": 120},
                    "known", by="user")
    rp.register(led, "H2", {**GOOD, "hypothesis_id": "H2",
                            "multiple_testing_n": 121},
                "known", by="user")
    assert not rp.audit(led)


def test_is_then_oos_once_and_passed_requirements(tmp_path):
    led, art = _fresh(tmp_path)
    rp.propose(led, "H1", "t1")
    rp.register(led, "H1", GOOD, "known", by="user")
    with pytest.raises(ValueError):
        rp.record_run(led, "H1", "oos", art, {"pass": True}, "2026-12-26")
    rp.record_run(led, "H1", "is", art, {"metric": 1}, "2026-12-26")
    rp.record_run(led, "H1", "oos", art, {"metric": 2}, "2026-12-26")
    with pytest.raises(ValueError, match="OOS 只用一次"):
        rp.record_run(led, "H1", "oos", art, {"metric": 3}, "2026-12-26")
    with pytest.raises(ValueError, match="OOS 只用一次"):
        rp.record_run(led, "H1", "is", art, {"metric": 4}, "2026-12-26")
    with pytest.raises(ValueError, match="criteria_met"):
        rp.decide(led, "H1", "passed", "user", "n", criteria_met=False)
    with pytest.raises(ValueError, match="人类"):
        rp.decide(led, "H1", "passed", "agent", "n", criteria_met=True)
    rp.decide(led, "H1", "passed", "user", "ok", criteria_met=True)
    st = rp.load_state(led)["H1"]
    assert st["stage"] == "decided:passed"
    assert not rp.audit(led)


def test_deploy_requires_request_human_and_protected_ack(tmp_path):
    led, art = _fresh(tmp_path)
    rp.propose(led, "H1", "t1")
    rp.register(led, "H1", GOOD, "known", by="user")
    rp.record_run(led, "H1", "is", art, {}, "2026-12-26")
    rp.record_run(led, "H1", "oos", art, {}, "2026-12-26")
    rp.decide(led, "H1", "passed", "user", "ok", criteria_met=True)
    with pytest.raises(ValueError, match="tests_passed"):
        rp.deploy_request(led, "H1", ["scripts/x.py"], tests_passed=False,
                          ab_evidence="ab", by="user", notes="n")
    rp.deploy_request(led, "H1", ["execution/risk.py"], tests_passed=True,
                      ab_evidence="ab", by="user", notes="n")
    with pytest.raises(ValueError, match="人类"):
        rp.deploy_approve(led, "H1", "agent", "ref")
    with pytest.raises(ValueError, match="ack_protected"):
        rp.deploy_approve(led, "H1", "user", "msg-1")
    rp.deploy_approve(led, "H1", "user", "msg-1", ack_protected=True)
    assert rp.load_state(led)["H1"]["stage"] == "deployed"
    assert not rp.audit(led)


def test_audit_detects_tamper(tmp_path):
    led, art = _fresh(tmp_path)
    rp.propose(led, "H1", "t1")
    rp.register(led, "H1", GOOD, "known", by="user")
    assert not rp.audit(led)
    lines = led.read_text(encoding="utf-8").splitlines()
    rec = json.loads(lines[0])
    rec["data"]["title"] = "tampered"
    lines[0] = json.dumps(rec, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"))
    led.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert any("hash" in e for e in rp.audit(led))
