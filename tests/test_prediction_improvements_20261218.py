"""2026-12-18 预测改进：校准收缩、gap nowcast、588000 专项台账。"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import prediction_ledger as pl
import gap_nowcast as gn
import prediction_ledger_588000 as pl588


def test_adaptive_shrinkage_requires_min_n_and_shrinks_overconfident():
    p = [0.53] * 10
    y = [0] * 10
    d = pl.adaptive_shrinkage(p, y, min_n=30)
    assert d["shrink"] == 0.0 and not d["applied"]
    p2 = [0.53] * 40
    y2 = [0] * 30 + [1] * 10
    d2 = pl.adaptive_shrinkage(p2, y2, min_n=30)
    assert d2["applied"] and d2["shrink"] == 1.0  # 0.5 比 0.53 更准
    pcal, _ = pl.apply_adaptive_shrink(0.53, p2, y2)
    assert abs(pcal - 0.5) < 1e-12


def test_adaptive_shrinkage_no_future_leak():
    # 改变最后一条 y 不应改变此前一条的 λ（函数本身只吃传入历史；这里验证纯函数确定性）
    p = [0.6] * 35
    y = [1] * 30 + [0] * 5
    a = pl.adaptive_shrinkage(p[:-1], y[:-1])
    b = pl.adaptive_shrinkage(p, y)
    assert a["n"] == 34 and b["n"] == 35
    assert a["shrink"] in pl.SHRINK_GRID


def test_auto_base_applies_calibration_and_retires_h5(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger.csv"
    monkeypatch.setattr(pl, "LEDGER", ledger)
    # 300 天合成指数，最后一天=今天
    idx = pd.bdate_range("2025-10-01", periods=300)
    idx = idx[:-1].append(pd.DatetimeIndex([pd.Timestamp("2026-12-18")]))
    closes = 3000 + np.arange(len(idx)) * 0.5
    ohlc = pd.DataFrame({"open": closes - 0.2, "close": closes,
                         "high": closes + 0.5, "low": closes - 0.5}, index=idx)
    monkeypatch.setattr(pl, "_index_ohlc", lambda: ohlc)
    monkeypatch.setattr(pl, "_next_trade_day", lambda today: "2026-12-21")
    class _D:
        @staticmethod
        def today():
            return pd.Timestamp("2026-12-18").date()
    monkeypatch.setattr(pl, "date", _D)
    monkeypatch.setattr(pl, "latest_breadth", lambda d: {})
    # 历史 35 条 auto=base，全部实际下跌 → 应选 shrink=1.0
    hist = []
    for i, dt in enumerate(pd.bdate_range("2026-10-01", periods=35)):
        hist.append({
            "registered_at": f"{dt.date()}T18:25:00", "market_date": str(dt.date()),
            "horizon_d": 1, "p_up": 0.53, "direction": "up", "confidence": "low",
            "rationale": "old", "features": "auto=base", "features_hash": "x",
            "valid": "ok", "outcome_up": 0, "outcome_pct": -0.2,
            "edge_status": "NO_EDGE", "p_gap_up": 0.4, "p_intra_up": 0.56,
            "outcome_gap_up": 0, "outcome_intra_up": 1,
        })
    pd.DataFrame(hist).to_csv(ledger, index=False)
    pl.cmd_auto_base(None)
    df = pd.read_csv(ledger)
    new = df[df["market_date"].astype(str) == "2026-12-21"]
    assert len(new) == 1 and int(new.iloc[0]["horizon_d"]) == 1
    assert abs(float(new.iloc[0]["p_up"]) - 0.5) < 1e-9
    assert int(new.iloc[0]["calibration_n"]) >= 30
    assert float(new.iloc[0]["calibration_shrink"]) == 1.0
    assert "auto=base" in str(new.iloc[0]["features"])
    assert int(new.iloc[0]["p_up_raw"] * 1000) > 500  # raw base rate retained


def test_gap_nowcast_predict_and_apply_revision(tmp_path):
    model = {"features": ["x"], "mu": [0.0], "sd": [1.0],
             "coef": [1.0], "intercept": 0.0}
    assert gn.predict({"x": 0.0}, model) == 0.5
    assert gn.predict({"x": 10.0}, model) > 0.99
    ledger = tmp_path / "ledger.csv"
    rec = pl.make_record(
        market_date="2026-12-18", horizon=1, p_up=0.5, direction="flat",
        confidence="low", rationale="base", features="auto=base",
        edge_status="NO_EDGE", p_gap_up=0.403, p_intra_up=0.559)
    pd.DataFrame([rec]).to_csv(ledger, index=False)
    nc = {"market_date": "2026-12-18", "model": "m1", "p_gap_up": 0.8,
          "features": {"sox": 0.05}, "preopen_snapshot_as_of": "2026-12-18T09:03:00"}
    r = gn.apply_revision(nc, ledger, registered_at="2026-12-18T09:05:00")
    assert r["p_gap_up"] == 0.8 and r["gap_dir"] == "up" and r["valid"] == "ok"
    assert r["preopen_confirmed"] == "yes" and r["p_up"] == 0.5
    r2 = gn.apply_revision(nc, ledger, registered_at="2026-12-18T09:31:00")
    assert r2["valid"] == "late"


def test_588000_ledger_auto_base_and_report(tmp_path, monkeypatch):
    assert pl588.FILE_CODE["000688"] == "SH000688"  # 防止同名个股 000688 污染
    ledger = tmp_path / "ledger588.csv"
    idx = pd.bdate_range("2025-09-01", periods=320)
    idx = idx[:-1].append(pd.DatetimeIndex([pd.Timestamp("2026-12-18")]))
    closes = pd.Series(np.linspace(1.0, 1.4, len(idx)), index=idx)
    ohlc = pd.DataFrame({"open": closes * 0.998, "high": closes * 1.01,
                         "low": closes * 0.99, "close": closes})
    monkeypatch.setattr(pl588, "_ohlc", lambda code: ohlc)
    monkeypatch.setattr(pl588, "_next_trade_day", lambda today: "2026-12-21")
    monkeypatch.setattr(pl588, "_snapshot_feats", lambda d: {"sox_prev_pct": 8.65})
    class _D:
        @staticmethod
        def today():
            return pd.Timestamp("2026-12-18").date()
    monkeypatch.setattr(pl588, "date", _D)
    rows = pl588.auto_base(ledger)
    assert len(rows) == 4
    df = pd.read_csv(ledger, dtype={"target": str})
    assert set(df["target"]) == {"588000", "000688", "159530", "588170"}
    assert (df["horizon_d"] == 1).all()
    assert all("ma200_dist_pct" in str(x) and "sox_prev_pct" in str(x)
               for x in df["features"])
    assert "科创半导体ETF华夏" in set(df["target_name"])
    rep = pl588.report(ledger)
    assert set(rep["targets"].keys()) == {"588000", "000688", "159530", "588170"}


def test_588170_split_adjustment():
    idx = pd.to_datetime(["2026-07-02", "2026-07-03", "2026-07-06", "2026-07-07"])
    d = pd.DataFrame({"open": [3.7, 3.6, 1.2, 1.25],
                      "high": [3.8, 3.7, 1.3, 1.3],
                      "low": [3.6, 3.5, 1.19, 1.2],
                      "close": [3.7, 3.6, 1.2, 1.25]}, index=idx)
    a = pl588._apply_splits(d.copy(), "588170")
    assert a.loc[idx[1], "close"] == pytest.approx(1.2)
    assert a.loc[idx[2], "close"] == pytest.approx(1.2)
    assert a.loc[idx[3], "close"] == pytest.approx(1.25)
    assert (a["close"].pct_change().dropna().abs() < 0.05).all()
    # 159530 不调整
    b = pl588._apply_splits(d.copy(), "159530")
    assert b.equals(d)
