# coding: utf-8
"""Tests for pre-trade risk precheck."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "risk_precheck_test", str(ROOT / "scripts" / "risk_precheck.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_risk_precheck_flags_single_and_industry_caps(tmp_path, monkeypatch):
    mod = _load()
    (tmp_path / "logs").mkdir(parents=True)
    meta = tmp_path / "data_store" / "meta"
    meta.mkdir(parents=True)
    payload = {
        "parsed_at": "2026-12-31T15:05:00", "source_log": "x",
        "snapshot": {
            "ts": "2026-12-31 15:04:53",
            "account": {"cash": 0, "market": 0, "total": 0},
            "positions": {"600000": [0, 0, 0, 0, 100.0]},
            "orders": [],
        },
    }
    (tmp_path / "logs" / "qmt_snapshot_latest.json").write_text(
        json.dumps(payload), encoding="utf-8")
    (meta / "signal_a_g0.json").write_text(json.dumps({
        "signal_date": "2026-12-31", "holdings": ["600000"],
        "shares": {"600000": 1000}}), encoding="utf-8")
    (meta / "signal_a_g1.json").write_text(json.dumps({
        "signal_date": "2026-12-31", "holdings": [], "shares": {}}),
        encoding="utf-8")
    (meta / "signal_cb_latest.json").write_text(json.dumps({
        "signal_date": "2026-12-31", "holdings": [], "shares": {}}),
        encoding="utf-8")
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    rep = mod.build()
    codes = {f["code"] for f in rep["findings"]}
    assert "stock_target_single_cap" in codes
    assert "stock_industry_cap" in codes
    assert "config_capital_drift" not in codes
    assert rep["ok"] is False


def test_risk_precheck_blocks_on_capital_drift(tmp_path, monkeypatch):
    mod = _load()
    (tmp_path / "logs").mkdir(parents=True)
    meta = tmp_path / "data_store" / "meta"
    meta.mkdir(parents=True)
    payload = {
        "parsed_at": "2026-12-31T15:05:00", "source_log": "x",
        "snapshot": {
            "ts": "2026-12-31 15:04:53",
            "account": {"cash": 0, "market": 0, "total": 0},
            "positions": {},
            "orders": [],
        },
    }
    (tmp_path / "logs" / "qmt_snapshot_latest.json").write_text(
        json.dumps(payload), encoding="utf-8")
    for name in ("signal_a_g0.json", "signal_a_g1.json"):
        (meta / name).write_text(json.dumps({
            "signal_date": "2026-12-31", "holdings": [], "shares": {}}),
            encoding="utf-8")
    (meta / "signal_cb_latest.json").write_text(json.dumps({
        "signal_date": "2026-12-31", "holdings": [], "shares": {}}),
        encoding="utf-8")
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "_capital_config_issues",
                        lambda: ["stock plan mismatch: actual=500000 plan=300000"])
    rep = mod.build()
    flags = [f for f in rep["findings"] if f["code"] == "config_capital_drift"]
    assert len(flags) == 1 and flags[0]["severity"] == "high"
    assert rep["ok"] is False
