"""Tick auto-retry pause flag test (does not touch SSH or Windows)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import check_tick_freshness as ctf


def test_tick_pause_flag_reads_reason(tmp_path):
    p = tmp_path / "status.json"
    p.write_text(json.dumps({"paused": True, "reason": "no xtdata permission"}),
                 encoding="utf-8")
    assert ctf._load_pause(p) == "no xtdata permission"


def test_tick_pause_flag_default_not_paused(tmp_path):
    p = tmp_path / "status.json"
    p.write_text(json.dumps({"paused": False}), encoding="utf-8")
    assert ctf._load_pause(p) is None
    assert ctf._load_pause(tmp_path / "missing.json") is None
