"""分红除权日缺失分类测试（2026-12-27）。"""
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import weekly_data_quality as wq


def test_dividend_exdate_exceptions_file(monkeypatch, tmp_path):
    p = tmp_path / "dividend_exdate_exceptions.json"
    p.write_text(json.dumps({
        "cash_missing_exceptions": [
            {"code": "2192", "ann_date": "2019-10-29", "dividend": 2.87213}
        ]
    }), encoding="utf-8")
    monkeypatch.setattr(wq, "META", tmp_path)
    assert ("002192", "2019-10-29", 2.87213) in wq._dividend_exdate_exceptions()


def test_scan_dividends_classifies_zero_pay_transfer_and_cash_exception(monkeypatch):
    base = pd.DataFrame({
        "code": ["001001", "001002"],
        "公告日期": ["2025-01-01", "2025-02-01"],
        "派息": [1.0, 0.0],
        "除权除息日": pd.to_datetime([None, None]),
        "as_of": ["2026-12-27", "2026-12-27"],
    })
    monkeypatch.setattr(
        wq, "_load_meta",
        lambda name: base if name == "dividends_sina" else pd.DataFrame())
    monkeypatch.setattr(wq, "_verified_no_dividend", lambda: set())
    monkeypatch.setattr(
        wq, "_dividend_exdate_exceptions",
        lambda: {("001001", "2025-01-01", 1.0)})
    f = wq.scan_dividends([], [])
    items = {x["check"]: x for x in f["items"]}
    assert items["除权日缺失"]["ok"] is True
    assert items["非现金转增记录"]["ok"] is True

    # 未解释的正派息缺除权日 → 必须 FAIL
    bad = base.copy()
    bad.loc[len(bad)] = ["001003", "2025-03-01", 2.0, pd.NaT, "2026-12-27"]
    monkeypatch.setattr(
        wq, "_load_meta",
        lambda name: bad if name == "dividends_sina" else pd.DataFrame())
    f2 = wq.scan_dividends([], [])
    items2 = {x["check"]: x for x in f2["items"]}
    assert items2["除权日缺失"]["ok"] is False
    assert ("001003", "2025-03-01", 2.0) in items2["除权日缺失"]["unknown"]
