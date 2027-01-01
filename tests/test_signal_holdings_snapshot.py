import json

from scripts import cb_signal, daily_signal_a_v2


def _w(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _builtin(path, ts, positions):
    _w(path, {"snapshot": {"ts": ts, "positions": positions,
                           "account": {}, "orders": []}})


def _legacy(path, exported, positions):
    _w(path, {"exported_at": exported, "positions": positions})


def test_signal_loaders_prefer_fresh_builtin_snapshot(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _builtin(tmp_path / "logs" / "qmt_snapshot_latest.json",
             "2026-12-31 15:04:53",
             {"600000": [100, 100, 10.24, 1158.0, 11.58],
              "110085": [220, 220, 108.5, 21333.6, 96.9]})
    _legacy(tmp_path / "logs" / "qmt_positions_latest.json",
            "2026-12-31T15:00:00",
            {"511360": {"volume": 6100, "market_value": 696064.9},
             "110085": {"volume": 220, "market_value": 21333.6}})

    cal = ["2026-12-31", "2027-01-04"]
    assert daily_signal_a_v2._load_actual_qmt_holdings(
        cal, today="2027-01-04") == ["600000"]
    assert cb_signal._load_actual_cb(cal=cal, today="2027-01-04") == {"110085"}


def test_signal_loaders_fallback_when_builtin_stale(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _builtin(tmp_path / "logs" / "qmt_snapshot_latest.json",
             "2026-12-30 15:04:53",
             {"600000": [100, 100, 10.24, 1158.0, 11.58],
              "110085": [220, 220, 108.5, 21333.6, 96.9]})
    _legacy(tmp_path / "logs" / "qmt_positions_latest.json",
            "2026-12-31T15:00:00",
            {"511360": {"volume": 6100, "market_value": 696064.9},
             "110085": {"volume": 220, "market_value": 21333.6}})

    cal = ["2026-12-31", "2027-01-04"]
    assert daily_signal_a_v2._load_actual_qmt_holdings(
        cal, today="2027-01-04") == ["511360"]
    assert cb_signal._load_actual_cb(cal=cal, today="2027-01-04") == {"110085"}
