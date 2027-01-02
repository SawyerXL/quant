"""Active daily consumers must use the built-in snapshot, not frozen legacy positions."""
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import data_quality_check as dq
import verify_cb_monthly_rebalance as vc


def _write_snapshot(path: Path, ts: str, positions: dict, total=1000000.0,
                    market=100000.0):
    payload = {"parsed_at": ts, "source_log": "x",
               "snapshot": {"ts": ts,
                            "account": {"total": total, "cash": total - market,
                                        "market": market},
                            "positions": positions, "orders": []}}
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_data_quality_uses_builtin_snapshot(tmp_path):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    snap = tmp_path / "latest.json"
    positions = {f"1100{i:02d}": [100, 100, 100.0, 10000.0, 100.0]
                 for i in range(12)}
    _write_snapshot(snap, ts, positions)
    ok, msg = dq.check_qmt_snapshot(snap)
    assert ok is True
    assert "内置QMT快照 OK: 12 pos" in msg


def test_data_quality_rejects_too_few_positions(tmp_path):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    snap = tmp_path / "latest.json"
    _write_snapshot(snap, ts, {"110001": [100, 100, 100.0, 10000.0, 100.0]})
    ok, msg = dq.check_qmt_snapshot(snap)
    assert ok is False and "too few" in msg


def test_cb_monthly_verify_reads_builtin_positions(tmp_path, monkeypatch):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    snap = tmp_path / "latest.json"
    positions = {f"1100{i:02d}": [100, 100, 100.0, 10000.0, 100.0]
                 for i in range(25)}
    positions["600000"] = [100, 100, 10.0, 1000.0, 10.0]
    _write_snapshot(snap, ts, positions)
    monkeypatch.setattr(vc, "BUILTIN_POSITIONS", snap)
    fails, warns, n = vc.check_positions(datetime.now().strftime("%Y-%m-%d"))
    assert fails == [] and warns == [] and n == 25


def test_cb_rebalance_preview_reads_builtin_positions(tmp_path, monkeypatch):
    import cb_rebalance_preview as crp
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    snap = tmp_path / "latest.json"
    _write_snapshot(snap, ts, {
        "110085": [220, 220, 108.5, 21333.6, 96.9],
        "600000": [100, 100, 10.2, 1158.0, 11.58],
    })
    monkeypatch.setattr(crp, "BUILTIN_POS", snap)
    positions, pos_ts = crp.load_positions()
    assert positions["110085"] == 220 and positions["600000"] == 100
    assert pos_ts == ts
    assert crp.CB_CAPITAL == 700_000
