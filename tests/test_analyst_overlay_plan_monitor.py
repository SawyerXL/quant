"""Tests for analyst overlay plan-only monitor (no production signal change)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import analyst_overlay_plan_monitor as apm


def test_plan_monitor_non_trading_day(tmp_path, monkeypatch):
    monkeypatch.setattr(apm, "_calendar", lambda: ["2026-12-31", "2027-01-04"])
    out = apm.collect("2027-01-02")
    assert out["status"] == "non_trading_day"


def test_plan_monitor_logs_overlap_and_is_idempotent(tmp_path, monkeypatch):
    sig = tmp_path / "meta"
    sig.mkdir()
    (sig / "signal_a_g0.json").write_text(
        json.dumps({"signal_date": "2027-01-04", "holdings": ["600000"]}),
        encoding="utf-8")
    (sig / "signal_a_g1.json").write_text(
        json.dumps({"signal_date": "2027-01-04", "holdings": ["000001"]}),
        encoding="utf-8")
    monkeypatch.setattr(apm, "SIGNAL_DIR", sig)
    monkeypatch.setattr(apm, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(apm, "JSONL", tmp_path / "log.jsonl")
    monkeypatch.setattr(apm, "_calendar", lambda: ["2026-12-31", "2027-01-04"])
    monkeypatch.setattr(apm.analyst_avoid, "data_freshness",
                        lambda *a, **k: {"ok": True, "reason": "fresh"})
    monkeypatch.setattr(apm.analyst_avoid, "blacklist",
                        lambda *a, **k: {"600000"})
    out = apm.collect("2027-01-04")
    assert out["blacklist_n"] == 1
    assert out["overlap_total"] == 1
    assert out["groups"]["g0"]["overlap_codes"] == ["600000"]
    assert out["is_new"] is True
    assert (tmp_path / "state.json").exists()
    assert len((tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    out2 = apm.collect("2027-01-04")
    assert out2["is_new"] is False
    assert len((tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    st = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert st["summary"]["n_obs"] == 1
