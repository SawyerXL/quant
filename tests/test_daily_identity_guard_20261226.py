"""日线身份错配闸门测试（2026-12-26）。

背景: MCP FinQuery 初始建库把别只股票历史写进 80 个代码（001257→波导股份、
002181→马应龙、603012→美股 LTRX）。新增三道闸:
  - save_daily 行内 股票代码/证券代码/币种 != 入库 code → 拒收
  - MCPSource.get_daily 返回身份不符 → 整表判空
  - weekly_data_quality.identity_issue 周检可发现
"""
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from data import storage  # noqa: E402
from data.source.mcp_source import MCPSource  # noqa: E402
import weekly_data_quality as wq  # noqa: E402
import repair_daily_identity_20261226 as repair  # noqa: E402


@pytest.fixture
def tmp_store(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_STORE", tmp_path)
    return tmp_path


@pytest.mark.parametrize("bad_ids", [
    {"股票代码": 600130.0},
    {"证券代码": "600130"},
    {"币种": "USD"},
])
def test_save_daily_rejects_identity_mismatch(tmp_store, bad_ids):
    row = {"date": "2026-01-05", "open": 10.0, "high": 10.5, "low": 9.9,
           "close": 10.2, "volume": 100.0, "amount": 1020.0, "code": "001257"}
    row.update(bad_ids)
    df = pd.DataFrame([row])
    rejected = storage.save_daily("001257", df)
    assert rejected == 1
    assert not (tmp_store / "daily" / "2026" / "001257.parquet").exists()


def test_save_daily_accepts_matching_identity(tmp_store):
    df = pd.DataFrame([{
        "date": "2026-01-05", "open": 10.0, "high": 10.5, "low": 9.9,
        "close": 10.2, "volume": 100.0, "amount": 1020.0,
        "股票代码": 1257.0, "code": "001257",
    }])
    assert storage.save_daily("001257", df) == 0
    out = pd.read_parquet(tmp_store / "daily" / "2026" / "001257.parquet")
    assert len(out) == 1 and out["close"].iloc[0] == 10.2


def test_weekly_identity_issue_detects_mismatch(tmp_path):
    p = tmp_path / "001257.parquet"
    pd.DataFrame({"date": ["2026-01-05"], "close": [10.0],
                  "股票代码": [600130.0]}).to_parquet(p, index=False)
    assert "股票代码" in wq.identity_issue(p)

    p2 = tmp_path / "603012.parquet"
    pd.DataFrame({"date": ["2026-01-05"], "close": [5.0],
                  "证券代码": ["LTRX"], "币种": ["USD"]}).to_parquet(p2, index=False)
    iss = wq.identity_issue(p2)
    assert "证券代码" in iss and "币种" in iss

    p3 = tmp_path / "000001.parquet"
    pd.DataFrame({"date": ["2026-01-05"], "close": [10.0],
                  "code": ["000001"]}).to_parquet(p3, index=False)
    assert wq.identity_issue(p3) is None


def test_mcp_get_daily_rejects_wrong_stock():
    src = MCPSource.__new__(MCPSource)
    wrong = pd.DataFrame({
        "date": ["2026-01-05"], "今开盘": [10.0], "收盘价": [10.2],
        "股票代码": ["600130.0"],
    })
    src._call = lambda tool, query, timeout=30: [{"table_markdown": "x"}]
    src._first_table = lambda results: wrong
    assert src.get_daily("001257", "2026-01-05", "2026-01-05").empty

    good = wrong.copy()
    good["股票代码"] = ["001257.0"]
    src._first_table = lambda results: good
    out = src.get_daily("001257", "2026-01-05", "2026-01-05")
    assert len(out) == 1 and out["close"].iloc[0] == 10.2
    assert out.attrs["source"] == "mcp_finquery"
    assert out.attrs["unit"]["volume"] == "万股"


def test_mcp_get_daily_rejects_non_cny():
    src = MCPSource.__new__(MCPSource)
    df = pd.DataFrame({"date": ["2026-01-05"], "close": [10.0],
                       "币种": ["USD"]})
    src._call = lambda tool, query, timeout=30: [{"table_markdown": "x"}]
    src._first_table = lambda results: df
    assert src.get_daily("603012", "2026-01-05", "2026-01-05").empty


def test_repair_clean_normalizes_units_and_orders():
    raw = pd.DataFrame({
        "date": ["2026-01-05", "2026-01-06"],
        "open": [10.0, 10.2], "high": [10.5, 10.4], "low": [9.9, 10.1],
        "close": [10.2, 10.4], "volume": [1_000_000.0, 2_000_000.0],
        "amount": [10_200_000.0, 20_800_000.0],
    })
    out = repair._clean(raw, "001257")
    assert list(out.columns) == ["date", "code", "open", "high", "low",
                                 "close", "volume", "amount", "pct_chg"]
    assert out["volume"].iloc[0] == 100.0   # 股 → 万股
    assert out["amount"].iloc[0] == 1020.0  # 元 → 万元
    assert out["pct_chg"].iloc[1] == pytest.approx(1.9608, abs=1e-4)
    assert (out["code"] == "001257").all()
