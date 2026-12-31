# coding: utf-8
"""Tests for built-in QMT snapshot artifact consumers (health/reconcile)."""
import importlib.util
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, str(ROOT / rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bs = _load("builtin_snapshot_mod", "scripts/builtin_snapshot.py")
rec = _load("reconcile_mod", "scripts/reconcile.py")


def _write_builtin(path: Path, ts: str = "2026-12-31 10:20:23",
                   positions=None, account=None):
    payload = {
        "parsed_at": "2026-12-31T10:22:00",
        "source_log": "F:\\sim\\userdata\\log\\XtClient_FormulaOutput_20261231.log",
        "snapshot": {
            "ts": ts,
            "account": account or {"cash": 9405133.31, "market": 563879.32,
                                   "total": 9969015.07},
            "positions": positions or {
                "600000": [100, 100, 10.2403, 1156.0, 11.56],
                "110092": [330, 330, 70.7939, 31080.06, 94.182],
            },
            "orders": [],
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_valid_snapshot_normalizes_rows_and_negative_positions(tmp_path):
    p = tmp_path / "builtin.json"
    _write_builtin(p, positions={
        "600000": [100, 100, 10.2403, 1156.0, 11.56],
        "002028": [-399, -399, 0, 0, 0],
        "110092.SH": [330, 330, 70.7939, 31080.06, 94.182],
    })
    out = bs.load_builtin_snapshot(p, expected_date="2026-12-31",
                                   now=datetime(2026, 12, 31, 12, 0, 0))
    assert out["status"] == "ok" and out["fresh"] is True
    assert out["positions_count"] == 3
    assert out["positions"]["600000"]["volume"] == 100
    assert out["positions"]["600000"]["cost_price"] == 10.2403
    assert out["positions"]["110092"]["market_value"] == 31080.06
    assert out["negative_positions"] == {"002028": -399}
    assert out["account"] == {"total_assets": 9969015.07,
                              "cash": 9405133.31, "market_value": 563879.32}
    assert bs.freshness_alert(out) is None


def test_stale_missing_and_error_alerts(tmp_path):
    p = tmp_path / "builtin.json"
    _write_builtin(p, ts="2026-12-30 15:00:00")
    stale = bs.load_builtin_snapshot(p, expected_date="2026-12-31",
                                     now=datetime(2026, 12, 31, 12, 0, 0))
    assert stale["status"] == "stale" and stale["fresh"] is False
    assert "陈旧" in bs.freshness_alert(stale)

    missing = bs.load_builtin_snapshot(tmp_path / "absent.json")
    assert missing["status"] == "missing"
    assert "缺失" in bs.freshness_alert(missing)

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    err = bs.load_builtin_snapshot(bad)
    assert err["status"] == "error"
    assert "异常" in bs.freshness_alert(err)

    no_ts = tmp_path / "no_ts.json"
    no_ts.write_text(json.dumps({"snapshot": {"positions": {}}}),
                     encoding="utf-8")
    assert bs.load_builtin_snapshot(no_ts)["status"] == "error"


def test_reconcile_prefers_builtin_snapshot_and_isolates_negative(tmp_path,
                                                                  monkeypatch):
    builtin = tmp_path / "builtin.json"
    legacy = tmp_path / "legacy.json"
    _write_builtin(builtin, positions={
        "600000": [100, 100, 10.2403, 1156.0, 11.56],
        "002028": [-399, -399, 0, 0, 0],
    })
    legacy.write_text(json.dumps({
        "exported_at": "2026-10-27T15:05:08",
        "account": {"total_assets": 47529341.17, "cash": 47529341.17,
                    "market_value": 0.0},
        "positions": {"110092": {"volume": 330, "cost_price": 73.5,
                                 "market_value": 23808.84}},
    }), encoding="utf-8")
    monkeypatch.setattr(rec, "BUILTIN_SNAPSHOT_FILE", builtin)
    monkeypatch.setattr(rec, "QMT_POS_FILE", legacy)
    import execution.qmt_client as qc
    monkeypatch.setattr(qc, "QMT_AVAILABLE", False)

    pos, acct, source = rec.load_actual_positions()
    assert source.startswith("内置快照(")
    assert set(pos) == {"600000"}          # negative 002028 isolated out
    assert pos["600000"]["cost_price"] == 10.2403
    assert acct["total_assets"] == 9969015.07


def test_reconcile_falls_back_to_legacy_when_builtin_invalid(tmp_path,
                                                             monkeypatch):
    builtin = tmp_path / "builtin.json"
    legacy = tmp_path / "legacy.json"
    builtin.write_text("{bad", encoding="utf-8")
    legacy.write_text(json.dumps({
        "exported_at": "2026-10-27T15:05:08",
        "account": {"total_assets": 1.0, "cash": 1.0, "market_value": 0.0},
        "positions": {"110092": {"volume": 330, "cost_price": 73.5,
                                 "market_value": 23808.84}},
    }), encoding="utf-8")
    monkeypatch.setattr(rec, "BUILTIN_SNAPSHOT_FILE", builtin)
    monkeypatch.setattr(rec, "QMT_POS_FILE", legacy)
    import execution.qmt_client as qc
    monkeypatch.setattr(qc, "QMT_AVAILABLE", False)

    pos, _acct, source = rec.load_actual_positions()
    assert source.startswith("离线快照(")
    assert set(pos) == {"110092"}
