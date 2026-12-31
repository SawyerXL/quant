# coding: utf-8
"""预测登记前置检查：预检必须存在且早于人工登记。"""
import csv
import json
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import prediction_preflight as pp


def _write_precheck(tmp_path, stamp="20261101", **overrides):
    data = {
        "no_data": False,
        "feed_stale": False,
        "material": [],
        "policy_hits": [],
    }
    data.update(overrides)
    p = tmp_path / ("news_precheck_%s.json" % stamp)
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


def _set_mtime(path, dt):
    ts = dt.timestamp()
    os.utime(path, (ts, ts))


def _write_ledger(tmp_path, rows):
    p = tmp_path / "prediction_ledger.csv"
    fields = ["registered_at", "market_date", "features", "p_up", "direction"]
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})
    return p


def test_missing_precheck_fails(tmp_path):
    res = pp.check("2026-11-02", logs_dir=tmp_path)
    assert res["status"] == "fail"
    assert any("缺少预检" in x for x in res["fails"])


def test_precheck_after_manual_registration_fails(tmp_path):
    p = _write_precheck(tmp_path)
    _set_mtime(p, datetime(2026, 11, 1, 19, 52))
    _write_ledger(tmp_path, [{
        "registered_at": "2026-11-01T19:37:10",
        "market_date": "2026-11-02",
        "features": "US_NDX=-2.86",
        "p_up": "0.45",
        "direction": "flat",
    }])
    res = pp.check("2026-11-02", logs_dir=tmp_path,
                   now=datetime(2026, 11, 2, 20, 0))
    assert res["status"] == "fail"
    assert any("晚于预测登记" in x for x in res["fails"])


def test_later_precheck_does_not_invalidate_newer_confirmation(tmp_path):
    p = _write_precheck(tmp_path)
    _set_mtime(p, datetime(2026, 11, 1, 22, 48))
    _write_ledger(tmp_path, [
        {"registered_at": "2026-11-01T21:38:19", "market_date": "2026-11-02",
         "features": "manual", "p_up": "0.5", "direction": "flat"},
        {"registered_at": "2026-11-02T09:05:02", "market_date": "2026-11-02",
         "features": "preopen_confirm", "p_up": "0.5", "direction": "flat"},
    ])
    res = pp.check("2026-11-02", logs_dir=tmp_path)
    assert res["status"] == "pass", res
    assert res["preopen_confirmed"] is True


def test_precheck_before_registration_passes(tmp_path):
    p = _write_precheck(tmp_path)
    _set_mtime(p, datetime(2026, 11, 1, 15, 0))
    _write_ledger(tmp_path, [{
        "registered_at": "2026-11-01T19:37:10",
        "market_date": "2026-11-02",
        "features": "US_NDX=-2.86",
        "p_up": "0.45",
        "direction": "flat",
    }])
    res = pp.check("2026-11-02", logs_dir=tmp_path)
    assert res["status"] == "pass", res


def test_auto_base_not_required_to_wait_for_precheck(tmp_path):
    p = _write_precheck(tmp_path)
    _set_mtime(p, datetime(2026, 11, 1, 15, 0))
    _write_ledger(tmp_path, [{
        "registered_at": "2026-10-30T18:25:02",
        "market_date": "2026-11-02",
        "features": "ma200_dist=-9.88;auto=base",
        "p_up": "0.535",
        "direction": "up",
    }])
    res = pp.check("2026-11-02", logs_dir=tmp_path)
    assert res["status"] == "pass", res


def test_feed_stale_and_no_data_fail(tmp_path):
    p = _write_precheck(tmp_path, feed_stale=True, no_data=True)
    _set_mtime(p, datetime(2026, 11, 1, 15, 0))
    res = pp.check("2026-11-02", logs_dir=tmp_path)
    assert res["status"] == "fail"
    text = " ".join(res["fails"])
    assert "NO_DATA" in text and "FEED_STALE" in text


def test_preopen_unconfirmed_warns(tmp_path):
    p = _write_precheck(tmp_path)
    _set_mtime(p, datetime(2026, 11, 1, 15, 0))
    _write_ledger(tmp_path, [{
        "registered_at": "2026-11-01T19:37:10",
        "market_date": "2026-11-02",
        "features": "US_NDX=-2.86",
        "p_up": "0.45",
        "direction": "flat",
    }])
    res = pp.check("2026-11-02", logs_dir=tmp_path)
    assert res["preopen_confirmed"] is False
    assert any("preopen_unconfirmed" in x for x in res["warns"])


def test_preopen_after_0900_confirmed(tmp_path):
    p = _write_precheck(tmp_path)
    _set_mtime(p, datetime(2026, 11, 1, 15, 0))
    _write_ledger(tmp_path, [{
        "registered_at": "2026-11-02T09:15:00",
        "market_date": "2026-11-02",
        "features": "preopen_confirm",
        "p_up": "0.45",
        "direction": "flat",
    }])
    res = pp.check("2026-11-02", logs_dir=tmp_path)
    assert res["preopen_confirmed"] is True
    assert not any("preopen_unconfirmed" in x for x in res["warns"])


def test_material_and_policy_are_warnings(tmp_path):
    p = _write_precheck(
        tmp_path,
        material=[{"title": "央行、证监会座谈会", "pub_time": "2026-11-01 15:12"}],
        policy_hits=[{"title": "央行、证监会座谈会", "material": 0,
                      "pub_time": "2026-11-01 15:12"}],
    )
    _set_mtime(p, datetime(2026, 11, 1, 15, 0))
    res = pp.check("2026-11-02", logs_dir=tmp_path)
    assert res["status"] == "pass", res
    assert res["n_material"] == 1
    assert res["n_policy_hit"] == 1
    assert any("material" in x for x in res["warns"])
    assert any("policy_hit" in x for x in res["warns"])
    out = tmp_path / "prediction_preflight_20261102.json"
    assert out.exists()
