# coding: utf-8
"""Tests for daily reconciliation and TCA scripts."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, str(ROOT / rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rec = _load("desk_recon_test", "scripts/desk_daily_recon.py")
tca = _load("desk_tca_test", "scripts/desk_tca.py")


def _snap(tmp_path, orders=None):
    logs = tmp_path / "logs"
    logs.mkdir(parents=True)
    payload = {
        "parsed_at": "2026-12-31T15:05:00",
        "source_log": "x",
        "snapshot": {
            "ts": "2026-12-31 15:04:53",
            "account": {"cash": 1000.0, "market": 500.0, "total": 1510.0},
            "positions": {
                "110085": [10, 10, 40.0, 500.0, 50.0],
                "600000": [100, 100, 10.0, 1000.0, 10.0],
            },
            "orders": orders or [],
        },
    }
    (logs / "qmt_snapshot_latest.json").write_text(
        json.dumps(payload), encoding="utf-8")
    return payload


def test_daily_recon_detects_arithmetic_break(tmp_path, monkeypatch):
    _snap(tmp_path)
    monkeypatch.setattr(rec, "ROOT", tmp_path)
    monkeypatch.setattr(rec, "ARCHIVE_DIR", tmp_path / "logs" / "arch")
    rep = rec.build()
    assert rep["snapshot_date"] == "2026-12-31"
    # position mv sum 1500 != account.market 500 and cash+market 1500 != total 1510
    assert any("position_mv_sum" in x for x in rep["breaks"])
    assert any("cash+market" in x for x in rep["breaks"])
    assert rep["unrealized_pnl_sum"] == 100.0
    assert rep["stock_extra"] == ["600000"]
    assert rep["account_recon_fields"] == {}


def test_daily_recon_ok_when_consistent(tmp_path, monkeypatch):
    logs = tmp_path / "logs"
    logs.mkdir(parents=True)
    payload = {
        "parsed_at": "2026-12-31T15:05:00", "source_log": "x",
        "snapshot": {
            "ts": "2026-12-31 15:04:53",
            "account": {"cash": 500.0, "market": 1000.0, "total": 1500.0},
            "positions": {"600000": [100, 100, 9.0, 1000.0, 10.0]},
            "orders": [],
        },
    }
    (logs / "qmt_snapshot_latest.json").write_text(
        json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(rec, "ROOT", tmp_path)
    monkeypatch.setattr(rec, "ARCHIVE_DIR", tmp_path / "logs" / "arch")
    rep = rec.build()
    assert rep["breaks"] == []
    assert rep["ok"] is True


def test_tca_no_orders_does_not_report_zero_slippage(tmp_path, monkeypatch):
    _snap(tmp_path)
    monkeypatch.setattr(tca, "ROOT", tmp_path)
    rep = tca.build()
    assert rep["status"] == "no_orders"
    assert rep["weighted_slippage_bp"] == {
        "prev_close": None, "open": None, "close": None, "vwap": None}
    assert tca._slip_bp("BUY", 10.1, 10.0) == 100.0
    assert tca._slip_bp("SELL", 9.9, 10.0) == 100.0


def test_daily_recon_uses_qmt_curr_margin_identity(tmp_path, monkeypatch):
    logs = tmp_path / "logs"
    logs.mkdir(parents=True)
    payload = {
        "parsed_at": "2027-01-02T10:00:00", "source_log": "x",
        "snapshot": {
            "ts": "2027-01-02 10:00:00",
            "account": {"cash": 1000.0, "market": 500.0, "total": 1450.0,
                        "curr_margin": 450.0},
            "positions": {"600000": [100, 100, 9.0, 500.0, 10.0]},
            "orders": [],
        },
    }
    (logs / "qmt_snapshot_latest.json").write_text(
        json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(rec, "ROOT", tmp_path)
    monkeypatch.setattr(rec, "ARCHIVE_DIR", tmp_path / "logs" / "arch")
    rep = rec.build()
    assert rep["breaks"] == []
    assert rep["ok"] is True
    assert rep["market_vs_margin_gap"] == 50.0
