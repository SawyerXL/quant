# coding: utf-8
"""Test snapshot model extra raw account fields for reconciliation."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, str(ROOT / rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


snap = _load("snapshot_model_fields_test",
             "qmt_builtin/model_p2_snapshot_ready.py")


def test_account_includes_raw_reconciliation_fields(monkeypatch):
    class A:
        m_dBalance = 1000.0
        m_dAvailable = 900.0
        m_dInstrumentValue = 100.0
        m_dAssetBalance = 999.0
        m_dFrozenCash = 5.0
        m_dFrozenCommission = 1.5
        m_dPositionProfit = 12.0

    monkeypatch.setattr(snap, "get_trade_detail_data",
                        lambda *a, **k: [A()], raising=False)
    acct = snap._account()
    assert acct["total"] == 1000.0
    assert acct["cash"] == 900.0
    assert acct["market"] == 100.0
    assert acct["asset_balance"] == 999.0
    assert acct["balance"] == 1000.0
    assert acct["frozen_cash"] == 5.0
    assert acct["frozen_commission"] == 1.5
    assert acct["position_profit"] == 12.0
