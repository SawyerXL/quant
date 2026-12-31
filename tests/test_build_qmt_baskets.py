# coding: utf-8
"""Tests for the signal JSON -> QMT basket CSV bridge."""
import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "build_baskets", str(ROOT / "scripts" / "build_qmt_baskets.py"))
bb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bb)


def _write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _stock(date_s, group, holdings, shares, capital=200000, regime="bull"):
    return {
        "signal_date": date_s, "strategy": "A-v2-grouped", "group": group,
        "regime": regime, "holdings": holdings, "shares": shares,
        "effective_capital": capital,
    }


def _signals(tmp_path, g0=None, g1=None, cb=None):
    _write(tmp_path / "signal_a_g0.json", g0 or _stock(
        "2026-11-06", "g0", [], {}, capital=0, regime="bear"))
    _write(tmp_path / "signal_a_g1.json", g1 or _stock(
        "2026-11-06", "g1", ["600000"], {"600000": 100}))
    _write(tmp_path / "signal_cb_latest.json", cb or {
        "signal_date": "2026-11-06", "capital": 600000,
        "holdings": ["110085", "123107"],
        "shares": {"110085": 220, "123107": 210},
    })


def test_bear_stock_basket_is_sentinel_only(tmp_path):
    sig = tmp_path / "sig"
    out = tmp_path / "out"
    sig.mkdir()
    _signals(sig)
    manifest = bb.build(sig, out, date(2026, 11, 6), 3)
    text = (out / "target_a_g0.csv").read_text(encoding="ascii").strip()
    assert text == "511990.SH,1,511991.SH,20261106,"
    assert manifest["baskets"]["target_a_g0.csv"]["empty_target"] is True
    assert manifest["baskets"]["target_a_g0.csv"]["complete"] is True


def test_non_empty_baskets_keep_sentinel_and_targets(tmp_path):
    sig = tmp_path / "sig"
    out = tmp_path / "out"
    sig.mkdir()
    _signals(sig)
    bb.build(sig, out, date(2026, 11, 6), 3)
    g1 = (out / "target_a_g1.csv").read_text(encoding="ascii")
    assert g1.startswith("511990.SH,2,")
    assert "600000.SH,100," in g1
    cb = (out / "target_cb.csv").read_text(encoding="ascii")
    assert cb.startswith("511990.SH,3,")
    assert "110085.SH,220," in cb
    assert "123107.SZ,210," in cb


def test_empty_stock_with_capital_is_rejected(tmp_path):
    sig = tmp_path / "sig"
    sig.mkdir()
    _signals(sig, g0=_stock("2026-11-06", "g0", [], {}, capital=200000,
                            regime="bear"))
    with pytest.raises(bb.BasketError, match="effective_capital"):
        bb.build(sig, tmp_path / "out", date(2026, 11, 6), 3)


def test_missing_shares_is_rejected(tmp_path):
    sig = tmp_path / "sig"
    sig.mkdir()
    _signals(sig, g1=_stock("2026-11-06", "g1", ["600000"], {}))
    with pytest.raises(bb.BasketError, match="shares"):
        bb.build(sig, tmp_path / "out", date(2026, 11, 6), 3)


def test_cb_non_lot_is_rejected(tmp_path):
    sig = tmp_path / "sig"
    sig.mkdir()
    _signals(sig, cb={
        "signal_date": "2026-11-06", "capital": 600000,
        "holdings": ["110085"], "shares": {"110085": 225},
    })
    with pytest.raises(bb.BasketError, match="multiple"):
        bb.build(sig, tmp_path / "out", date(2026, 11, 6), 3)


def test_stale_signal_is_rejected(tmp_path):
    sig = tmp_path / "sig"
    sig.mkdir()
    _signals(sig, g0=_stock("2026-10-01", "g0", [], {}, capital=0,
                            regime="bear"))
    with pytest.raises(bb.BasketError, match="days old"):
        bb.build(sig, tmp_path / "out", date(2026, 11, 6), 3)


def test_check_only_detects_fresh_then_stale(tmp_path):
    sig = tmp_path / "sig"
    out = tmp_path / "out"
    sig.mkdir()
    _signals(sig)
    bb.build(sig, out, date(2026, 11, 6), 3)
    assert bb.check_existing(sig, out, date(2026, 11, 6), 3)["ok"] is True
    _signals(sig, g1=_stock("2026-11-06", "g1", ["600000"],
                            {"600000": 200}))
    result = bb.check_existing(sig, out, date(2026, 11, 6), 3)
    assert result["ok"] is False
    assert result["reason"].startswith("csv_diff") or \
        result["reason"].startswith("basket_diff")


def test_different_signal_dates_are_rejected(tmp_path):
    sig = tmp_path / "sig"
    sig.mkdir()
    _signals(sig, g0=_stock("2026-11-05", "g0", [], {}, capital=0,
                            regime="bear"))
    with pytest.raises(bb.BasketError, match="dates differ"):
        bb.build(sig, tmp_path / "out", date(2026, 11, 6), 3)
