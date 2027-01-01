# coding: utf-8
"""Tests for builtin snapshot archive support in NAV tracking."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "nav_archive_test", str(ROOT / "scripts" / "qmt_nav_track.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_load_snapshots_merges_builtin_archive_and_detects_gap(tmp_path,
                                                               monkeypatch):
    mod = _load()
    logs = tmp_path / "logs"
    arch = logs / "qmt_snapshot_archive"
    arch.mkdir(parents=True)
    (logs / "qmt_positions_20261027.json").write_text(json.dumps({
        "exported_at": "2026-10-27T15:05:08",
        "positions": {"110085": {"volume": 220, "market_value": 21152.78}},
    }), encoding="utf-8")
    (arch / "snapshot_20261231.json").write_text(json.dumps({
        "parsed_at": "2026-12-31T15:05:02",
        "source_log": "x",
        "snapshot": {
            "ts": "2026-12-31 15:04:53",
            "positions": {"110085": [220, 220, 108.5, 21152.78, 96.149]},
            "orders": [],
        },
    }), encoding="utf-8")
    monkeypatch.setattr(mod, "SNAP_DIR", logs)
    monkeypatch.setattr(mod, "BUILTIN_ARCHIVE_DIR", arch)
    snaps = mod.load_snapshots()
    assert set(snaps) == {"2026-10-27", "2026-12-31"}
    assert snaps["2026-12-31"]["110085"] == {"vol": 220, "mv": 21152.78}
    gaps = mod.detect_gaps(snaps)
    assert gaps and gaps[0][0] == "2026-10-27" and gaps[0][1] == "2026-12-31"
    times = mod.load_snapshot_times()
    assert times["2026-12-31"] == "15:04:53"
    assert times["2026-10-27"] == "15:05:08"
