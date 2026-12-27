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


def test_ratio_bad_recent_ignores_historical_qfq_mismatch():
    import numpy as np
    import pandas as pd
    n = 80
    df = pd.DataFrame({
        "date": pd.bdate_range("2026-01-01", periods=n),
        "open": [10.0] * n, "high": [10.1] * n, "low": [9.9] * n,
        "close": [10.0] * n,
    })
    # 历史段 qfq 价 10、未复权成交额/量 14（×1.4 因子）
    df["volume"] = 100.0
    df["amount"] = [1400.0] * 20 + [1000.0] * (n - 20)
    assert wq.ratio_bad_recent(df, 60) == 0
    # 最近一行量额单位错 100 倍 → 必须抓到
    df.loc[df.index[-1], "amount"] = 100000.0
    assert wq.ratio_bad_recent(df, 60) == 1


def test_weekly_verified_no_dividend_set(monkeypatch):
    df = pd.DataFrame({"code": ["001248"]})
    monkeypatch.setattr(wq, "_load_meta", lambda name: df)
    assert wq._verified_no_dividend() == {"001248"}
    monkeypatch.setattr(wq, "_load_meta", lambda name: pd.DataFrame())
    assert wq._verified_no_dividend() == set()
