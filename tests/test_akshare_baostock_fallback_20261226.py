"""日线数据源 baostock 兜底测试（2026-12-26）。

背景: 新浪 sh689009 自 2026-12-04 报 No value to decode，东财封 IP →
get_daily 双源空时改走 baostock qfq，避免每日断供。
"""
import sys
import types
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from data.source.akshare_source import AkshareSource  # noqa: E402


class _FakeRS:
    error_code = "0"
    fields = ["date", "open", "high", "low", "close", "volume", "amount",
              "pctChg", "tradestatus"]

    def __init__(self, rows):
        self._rows = rows
        self._i = -1

    def next(self):
        self._i += 1
        return self._i < len(self._rows)

    def get_row_data(self):
        return self._rows[self._i]


def _fake_bs(rows):
    mod = types.ModuleType("baostock")

    class _Login:
        error_code = "0"
        error_msg = "success"

    mod.login = lambda: _Login()
    mod.logout = lambda: None
    mod.query_history_k_data_plus = lambda *a, **k: _FakeRS(rows)
    return mod


def test_baostock_fallback_converts_units_and_filters_suspended(monkeypatch):
    rows = [
        ["2026-12-25", "34.65", "35.75", "34.37", "35.43", "12173430",
         "427302829.3", "2.2511", "1"],
        ["2026-12-24", "35.17", "35.25", "34.34", "34.65", "", "", "0", "0"],
    ]
    monkeypatch.setitem(sys.modules, "baostock", _fake_bs(rows))
    src = AkshareSource.__new__(AkshareSource)
    df = src._daily_baostock("689009", "2026-12-25", "2026-12-25")
    assert len(df) == 1
    r = df.iloc[0]
    assert list(df.columns) == ["date", "code", "open", "high", "low",
                                "close", "volume", "amount", "pct_chg"]
    assert r["date"] == "2026-12-25"
    assert r["code"] == "689009"
    assert r["close"] == 35.43
    assert r["volume"] == 1217.343   # 股 → 万股
    assert r["amount"] == 42730.28293  # 元 → 万元
    assert r["pct_chg"] == 2.2511
    assert df.attrs["source"] == "baostock_qfq"
    assert df.attrs["unit"]["amount"] == "万元"


def test_get_daily_uses_baostock_when_sina_and_em_empty(monkeypatch):
    src = AkshareSource.__new__(AkshareSource)
    src._daily_sina = lambda c, s, e: pd.DataFrame()
    src._daily_em = lambda c, s, e: pd.DataFrame()
    called = {}

    def fake_bs(code, start, end):
        called[code] = True
        return pd.DataFrame([{"date": "2026-12-25", "close": 35.43}])

    src._daily_baostock = fake_bs
    out = src.get_daily("689009", "2026-12-25", "2026-12-25")
    assert called == {"689009": True}
    assert len(out) == 1


def test_get_daily_does_not_call_baostock_when_sina_ok(monkeypatch):
    src = AkshareSource.__new__(AkshareSource)
    src._daily_sina = lambda c, s, e: pd.DataFrame([{"close": 1.0}])
    src._daily_em = lambda c, s, e: pd.DataFrame()
    called = []

    def fake_bs(code, start, end):
        called.append(code)
        return pd.DataFrame()

    src._daily_baostock = fake_bs
    out = src.get_daily("000001", "2026-12-25", "2026-12-25")
    assert len(out) == 1 and called == []
