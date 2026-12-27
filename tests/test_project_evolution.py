"""工程自进化闭环测试（2026-12-27）。"""
import json
from pathlib import Path

import pytest

from scripts import project_evolution as pe


def _logs(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "daily_health_line.json").write_text(json.dumps({
        "alerts": ["今日快照 6 次尝试全败, 持仓不可观测",
                   "tick新鲜度状态异常: ssh refused"]}, ensure_ascii=False),
        encoding="utf-8")
    (logs / "weekly_data_quality_20261226.json").write_text(json.dumps({
        "domains": [{"domain": "行情", "items": [
            {"check": "量价比值", "ok": False, "detail": "59只偏离"},
            {"check": "OHLC一致性", "ok": True, "detail": "0只"}]}]},
        ensure_ascii=False), encoding="utf-8")
    (logs / "conclusion_review_state.json").write_text(json.dumps({
        "x": {"needs_review": True}, "y": {"needs_review": False}}),
        encoding="utf-8")
    (logs / "strategy_guard_state.json").write_text(json.dumps({
        "strategies": {"combo_30_70": {"status": "unknown"}}}),
        encoding="utf-8")
    return logs


def test_scan_idempotent_and_dedupe(tmp_path):
    logs = _logs(tmp_path)
    led = tmp_path / "ev.jsonl"
    r1 = pe.scan(led, logs_dir=logs)
    assert r1["n_new"] == 5
    assert pe.audit(led) == []
    r2 = pe.scan(led, logs_dir=logs)
    assert r2["n_new"] == 0
    # 数字变化仍应命中同一语义 key（去重）
    (logs / "daily_health_line.json").write_text(json.dumps({
        "alerts": ["今日快照 1 次尝试全败, 持仓不可观测"]},
        ensure_ascii=False), encoding="utf-8")
    r3 = pe.scan(led, logs_dir=logs)
    assert r3["n_new"] == 0
    assert len(pe.load_state(led)) == 5


def test_lifecycle_requires_human_and_verified(tmp_path):
    logs = _logs(tmp_path)
    led = tmp_path / "ev.jsonl"
    art = tmp_path / "runbook.md"
    art.write_text("# runbook", encoding="utf-8")
    rec = pe.add_candidate(led, "manual idea", "ops", "improvement",
                           ["evidence"], "do something")
    cid = rec["candidate_id"]
    with pytest.raises(ValueError, match="先 accepted"):
        pe.implement(led, cid, "user", ["a.py"], "n")
    with pytest.raises(ValueError, match="人类"):
        pe.accept(led, cid, "agent", "n")
    pe.accept(led, cid, "user", "ok", owner="alice", priority="P1")
    with pytest.raises(ValueError, match="in_progress"):
        pe.verify(led, cid, "user", "ev")
    pe.implement(led, cid, "user", ["a.py"], "fixed", commit="abc")
    with pytest.raises(ValueError, match="tests_passed"):
        pe.verify(led, cid, "user", "ev", passed=True, tests_passed=False)
    v = pe.verify(led, cid, "user", "pytest 532 passed", passed=True,
                  tests_passed=True)
    assert v["event"] == "verified"
    with pytest.raises(ValueError, match="人类"):
        pe.promote(led, cid, "agent", "runbook", str(art), "n")
    pe.promote(led, cid, "user", "runbook", str(art), "沉淀")
    h = pe.load_state(led)[cid]
    assert h["stage"] == "promoted"
    assert h["promoted"]["artifact_sha256"]
    assert pe.audit(led) == []
    out = tmp_path / "report.md"
    pe.write_report(led, out)
    assert "manual idea" in out.read_text(encoding="utf-8")


def test_verify_failed_keeps_in_progress_and_reject(tmp_path):
    led = tmp_path / "ev.jsonl"
    rec = pe.add_candidate(led, "idea2", "data", "incident", "ev", "fix")
    cid = rec["candidate_id"]
    pe.accept(led, cid, "user", "ok")
    pe.implement(led, cid, "user", ["x.py"], "wip")
    pe.verify(led, cid, "user", "failed test", passed=False,
              tests_passed=False)
    assert pe.load_state(led)[cid]["stage"] == "in_progress"
    pe.reject(led, cid, "user", "not worth it")
    assert pe.load_state(led)[cid]["stage"] == "rejected"
    assert pe.audit(led) == []


def test_audit_detects_tamper(tmp_path):
    led = tmp_path / "ev.jsonl"
    pe.add_candidate(led, "idea3", "ops", "incident", "ev", "fix")
    lines = led.read_text(encoding="utf-8").splitlines()
    rec = json.loads(lines[0])
    rec["data"]["title"] = "changed"
    lines[0] = json.dumps(rec, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"))
    led.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert any("hash" in e for e in pe.audit(led))
