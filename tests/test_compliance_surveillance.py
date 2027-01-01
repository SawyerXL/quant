# coding: utf-8
"""Tests for compliance/surveillance scanner."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "compliance_test", str(ROOT / "scripts" / "compliance_surveillance.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_compliance_findings(tmp_path, monkeypatch):
    mod = _load()
    (tmp_path / "logs").mkdir(parents=True)
    meta = tmp_path / "data_store" / "meta"
    meta.mkdir(parents=True)
    (meta / "price_blacklist.json").write_text(
        json.dumps({"codes": ["000670"]}), encoding="utf-8")
    payload = {
        "parsed_at": "2026-12-31T15:05:00", "source_log": "x",
        "snapshot": {
            "ts": "2026-12-31 15:04:53",
            "account": {"cash": 0, "market": 0, "total": 0},
            "positions": {
                "000670": [100, 100, 10, 1000, 10],
                "002028": [-399, -399, 0, 0, 0],
            },
            "orders": [
                ["110085", 56, 10, 10, 100.0005, 100.0, 48, "u1"],
                ["110085", 56, 10, 10, 100.0005, 100.0, 48, "u1"],
                ["600000", 57, 100000, 0, 9.0, 0, 48, "u2"],
                ["600002", 57, 100, 0, 9.0, 0, 49, "u3"],
                ["600003", 57, 100, 0, 9.0, 0, 49, "u4"],
            ],
        },
    }
    (tmp_path / "logs" / "qmt_snapshot_latest.json").write_text(
        json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    rep = mod.build()
    codes = {f["code"] for f in rep["findings"]}
    assert "blacklist_holding" in codes
    assert "negative_position" in codes
    assert "non_tick_price" in codes
    assert "duplicate_order_signature" in codes
    assert "high_reject_ratio" in codes
    assert rep["ok"] is False
