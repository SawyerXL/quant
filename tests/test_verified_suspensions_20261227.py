"""停牌独立源核验与周检豁免测试（2026-12-27）。"""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from scripts.verify_suspensions_baostock_20261227 import classify_gaps
import weekly_data_quality as wq


def test_classify_gaps_baostock_tradestatus():
    rows = [("2026-12-11", "0"), ("2026-12-14", "1"),
            ("2026-12-15", "0")]
    ver, unver = classify_gaps(
        ["2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16"], rows)
    assert ver == ["2026-12-11", "2026-12-15"]
    assert unver == ["2026-12-14", "2026-12-16"]


def test_weekly_verified_suspension_set(monkeypatch):
    df = pd.DataFrame({"code": ["301611", "301611"],
                       "date": ["2026-12-11", "2026-12-24"]})
    monkeypatch.setattr(wq, "_load_meta", lambda name: df)
    s = wq._verified_suspensions()
    assert ("301611", "2026-12-11") in s
    assert ("301611", "2026-12-24") in s
    monkeypatch.setattr(wq, "_load_meta", lambda name: pd.DataFrame())
    assert wq._verified_suspensions() == set()
