# coding: utf-8
"""Tests for industry basket generation and the Windows basket sync script."""
import hashlib
import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, str(ROOT / rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bb = _load("build_baskets_mod", "scripts/build_qmt_baskets.py")
sync = _load("sync_baskets_mod", "scripts/sync_p3_baskets.py")


def _write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _signals(tmp_path):
    _write(tmp_path / "signal_a_g0.json", {
        "signal_date": "2026-12-31", "group": "g0", "regime": "bear",
        "holdings": [], "shares": {}, "effective_capital": 0})
    _write(tmp_path / "signal_a_g1.json", {
        "signal_date": "2026-12-31", "group": "g1", "regime": "bull",
        "holdings": ["600000"], "shares": {"600000": 100},
        "effective_capital": 200000})
    _write(tmp_path / "signal_cb_latest.json", {
        "signal_date": "2026-12-31", "capital": 700000,
        "holdings": ["110085"], "shares": {"110085": 220}})


def test_capital_config_blocked_fail_closed(tmp_path, monkeypatch):
    assert sync.capital_config_blocked([]) is None
    assert "drift" in sync.capital_config_blocked(["stock plan mismatch"])
    monkeypatch.setattr(sync, "is_trading_day",
                        lambda d, cal_path=None: True)
    monkeypatch.setattr(sync, "capital_config_blocked",
                        lambda issues=None: "capital config drift: injected")
    monkeypatch.setattr(sys, "argv",
                        ["sync", "--state", str(tmp_path / "state.json"),
                         "--as-of", "2026-12-31"])
    assert sync.main() == 2
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["ok"] is False
    assert "capital config drift" in state["error"]


def test_build_writes_industry_code_basket_and_manifest(tmp_path):
    sig = tmp_path / "sig"
    out = tmp_path / "out"
    sig.mkdir()
    _signals(sig)
    manifest = bb.build(sig, out, date(2026, 12, 31), 3)
    ind = (out / "industry_code.csv").read_text(encoding="ascii")
    assert ind.startswith("511990.SH,1,")
    assert "600000.SH," in ind
    assert manifest["industry"]["file"] == "industry_code.csv"
    assert manifest["industry"]["sha256"] == hashlib.sha256(
        ind.encode("ascii")).hexdigest()
    assert bb.check_existing(sig, out, date(2026, 12, 31), 3)["ok"] is True


def test_validate_manifest_rejects_stale_and_tampered(tmp_path):
    sig = tmp_path / "sig"
    out = tmp_path / "out"
    sig.mkdir()
    _signals(sig)
    bb.build(sig, out, date(2026, 12, 31), 3)
    assert sync.validate_manifest(out, require_date="2026-12-31")[
        "signal_dates"] == {"g0": "2026-12-31", "g1": "2026-12-31",
                            "cb": "2026-12-31"}
    with pytest.raises(sync.SyncError, match="stale signal date"):
        sync.validate_manifest(out, require_date="2027-01-04")
    (out / "target_cb.csv").write_text("511990.SH,1,\n", encoding="ascii")
    with pytest.raises(sync.SyncError, match="sha mismatch"):
        sync.validate_manifest(out, require_date="2026-12-31")


def test_plan_uploads_targets_sim_dirs_only(tmp_path):
    staging = tmp_path / "staging"
    staging.mkdir()
    plan = sync.plan_uploads(staging)
    remotes = {name: remote for name, _, remote in plan}
    assert remotes["target_a_g0.csv"].startswith("C:/quant_sim/p3_stock_baskets/")
    assert remotes["target_cb.csv"] == "C:/quant_sim/p1_baskets/target_cb.csv"
    assert any(name == "p3_stock_plan.py" for name, _, _ in plan)
    assert all("quant_live" not in r for r in remotes.values())


def test_upload_bytes_verifies_remote_sha(tmp_path, monkeypatch):
    data = b"511990.SH,1,\n"
    digest = hashlib.sha256(data).hexdigest()

    class R:
        returncode = 0
        stdout = (digest + "\n").encode()
        stderr = b""

    calls = {}

    def fake_run(cmd, **kwargs):
        calls["cmd"] = cmd
        calls["input"] = kwargs.get("input")
        return R()

    monkeypatch.setattr(sync.subprocess, "run", fake_run)
    got = sync.upload_bytes("C:/quant_sim/p3_stock_baskets/x.csv", data,
                            "127.0.0.1", 2222, "Administrator", "/k")
    assert got == digest
    assert "Move-Item -Force" in " ".join(calls["cmd"])
    import base64
    import gzip
    assert calls["input"] == base64.b64encode(gzip.compress(data))
    assert "GZipStream" in " ".join(calls["cmd"])


def test_is_trading_day_reads_calendar(tmp_path):
    cal = tmp_path / "cal.parquet"
    pd.DataFrame({"trade_date": ["2026-12-31", "2027-01-04"]}).to_parquet(cal)
    assert sync.is_trading_day(date(2026, 12, 31), cal) is True
    assert sync.is_trading_day(date(2027, 1, 1), cal) is False


def test_blacklist_and_st_targets_rejected(tmp_path):
    sig = tmp_path / "sig"
    out = tmp_path / "out"
    sig.mkdir()
    _signals(sig)
    _write(sig / "signal_a_g1.json", {
        "signal_date": "2026-12-31", "group": "g1", "regime": "bull",
        "holdings": ["000670"], "shares": {"000670": 100},
        "effective_capital": 200000})
    with pytest.raises(bb.BasketError, match="price_blacklist"):
        bb.build(sig, out, date(2026, 12, 31), 3)
    assert sync.manual_lock_blocked(False, "NO_LOCK") is None
    assert "local" in sync.manual_lock_blocked(True, "NO_LOCK")
    assert "windows" in sync.manual_lock_blocked(False, "LOCK")
    assert "unreadable" in sync.manual_lock_blocked(False, "UNKNOWN")
