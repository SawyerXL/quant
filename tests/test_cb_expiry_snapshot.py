"""CB expiry alert must read live built-in snapshot, not frozen legacy positions."""
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import cb_expiry_alert as ce


def _write_builtin(path: Path, ts: str, positions: dict):
    payload = {"parsed_at": ts, "source_log": "x",
               "snapshot": {"ts": ts, "account": {}, "positions": positions,
                            "orders": []}}
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_cb_expiry_prefers_builtin_snapshot(tmp_path, monkeypatch):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    snap = tmp_path / "latest.json"
    legacy = tmp_path / "legacy.json"
    _write_builtin(snap, ts, {
        "110085": [220, 220, 108.5, 21333.6, 96.9],
        "600000": [100, 100, 10.2, 1158.0, 11.58],
    })
    legacy.write_text(json.dumps({
        "exported_at": "2026-10-27T15:05:08",
        "positions": {"123107": {"volume": 163}}}), encoding="utf-8")
    monkeypatch.setattr(ce, "BUILTIN_SNAP", snap)
    monkeypatch.setattr(ce, "POS_FILE", legacy)
    monkeypatch.setattr(ce, "_prev_trading_day", lambda day: "2026-12-31")
    held, pos_ts = ce.load_held()
    assert held == {"110085"}
    assert pos_ts == ts


def test_cb_expiry_stale_builtin_falls_back_with_warning(tmp_path, monkeypatch):
    snap = tmp_path / "latest.json"
    legacy = tmp_path / "legacy.json"
    _write_builtin(snap, "2026-10-27 15:05:08", {
        "110085": [220, 220, 108.5, 21333.6, 96.9]})
    legacy.write_text(json.dumps({
        "exported_at": "2026-10-27T15:05:08",
        "positions": {"123107": {"volume": 163}}}), encoding="utf-8")
    monkeypatch.setattr(ce, "BUILTIN_SNAP", snap)
    monkeypatch.setattr(ce, "POS_FILE", legacy)
    monkeypatch.setattr(ce, "_prev_trading_day", lambda day: "2026-12-31")
    held, pos_ts = ce.load_held()
    assert held == {"123107"}
    assert pos_ts == "2026-10-27T15:05:08"


def test_cb_expiry_missing_builtin_uses_legacy(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({
        "exported_at": "2026-10-27T15:05:08",
        "positions": {"123107": {"volume": 163}}}), encoding="utf-8")
    monkeypatch.setattr(ce, "BUILTIN_SNAP", tmp_path / "missing.json")
    monkeypatch.setattr(ce, "POS_FILE", legacy)
    monkeypatch.setattr(ce, "_prev_trading_day", lambda day: "2026-12-31")
    held, pos_ts = ce.load_held()
    assert held == {"123107"}
    assert pos_ts == "2026-10-27T15:05:08"
