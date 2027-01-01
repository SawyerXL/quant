import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from scripts import desk_calendar_check, desk_open_brief


def _w(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _cal(root, days):
    p = root / "data_store" / "meta" / "trade_calendar.parquet"
    p.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"trade_date": days}).to_parquet(p, index=False)


def test_open_brief_skips_non_trading_day(tmp_path):
    _cal(tmp_path, ["2026-12-31", "2027-01-04"])
    b = desk_open_brief.build(tmp_path, "2027-01-01",
                              now=datetime(2027, 1, 1, 9, 20))
    assert b["skipped"] == "non_trading_day"
    assert "跳过" in desk_open_brief.render_md(b)


def test_open_brief_trading_day_reads_preopen_and_news(tmp_path):
    _cal(tmp_path, ["2026-12-31", "2027-01-04"])
    _w(tmp_path / "logs" / "preopen_snapshot_20270104.json", {
        "as_of": "2027-01-04T09:03:05", "trade_date": "2027-01-04",
        "errors": [], "a50": {"chg_pct": -0.42},
        "spx": {"chg_pct": -0.84}, "nasdaq": {"chg_pct": -0.83},
        "dow": {"chg_pct": -0.98}, "sox": {"chg_pct": -1.49},
        "wti": {"chg_pct": 0.41}, "gold": {"chg_pct": -0.48},
        "usdcnh": {"last": 6.66},
        "china_etf": {"summary": {"expectation": "高开预期"}},
        "gap_hint": {"a50_chg_pct": -0.42},
    })
    _w(tmp_path / "logs" / "news_precheck_20270103.json", {
        "n_material": 1, "n_policy_hit": 1,
        "material": [{"title": "material x"}],
        "policy_hits": [{"title": "policy y"}],
    })
    (tmp_path / "logs" / "market_daily_study.csv").write_text(
        "date,sh000001_close,sh000001_pct,sh000001_ma200_dist_pct,"
        "sh000001_vol20_ann,sh000001_ret5,sh000001_ret20,csi800_close,"
        "csi800_pct,csi800_ma200_dist_pct,star50_close,star50_pct,"
        "star50_ma200_dist_pct,breadth_up_pct,breadth_median_pct,"
        "breadth_lt_neg1_pct,up_limit,down_limit,up_limit_nonst,"
        "down_limit_nonst\n"
        "2026-12-31,3610.97,0.76,-7.04,8.9,0.76,-1.45,4403.66,1.2,"
        "-12.47,1238.45,1.69,-19.99,85.2,1.61,6.4,89,38,77,16\n",
        encoding="utf-8")
    _w(tmp_path / "logs" / "daily_health_line.json",
       {"ts": "2026-12-31 18:40:00", "alerts": []})
    _w(tmp_path / "data_store" / "meta" / "signal_a_g0.json",
       {"signal_date": "2026-12-31", "holdings": [], "buy": [], "sell": []})
    _w(tmp_path / "data_store" / "meta" / "signal_a_g1.json",
       {"signal_date": "2026-12-31", "holdings": [], "buy": [], "sell": []})
    _w(tmp_path / "data_store" / "meta" / "signal_cb_latest.json",
       {"signal_date": "2026-12-31", "holdings": ["110085"], "buy": [], "sell": []})
    b = desk_open_brief.build(tmp_path, "2027-01-04",
                              now=datetime(2027, 1, 4, 9, 20))
    assert b["preopen"]["a50"]["chg_pct"] == -0.42
    assert b["news_precheck"]["n_material"] == 1
    assert b["previous_close"]["sh000001_close"] == 3610.97
    md = desk_open_brief.render_md(b)
    assert "A50 -0.42%" in md and "policy y" in md
    assert "09:03 preopen snapshot" in md


def test_calendar_check_matches_time_and_script(tmp_path):
    cal = tmp_path / "cal.json"
    _w(cal, {"version": "t", "checkpoints": [
        {"time": "09:20", "days": "trading",
         "script": "scripts/desk_open_brief.py", "role": "HoD"},
        {"time": "14:29", "days": "trading",
         "script": "scripts/risk_precheck.py", "role": "Risk"}]})
    cron = tmp_path / "cron"
    cron.write_text(
        "20 9 * * 1-5 cd /root/quant && python scripts/desk_open_brief.py\n",
        encoding="utf-8")
    res = desk_calendar_check.check(cal, cron)
    assert res["ok"] is False
    assert res["missing"] == ["14:29 scripts/risk_precheck.py"]
    cron.write_text(
        "20 9 * * 1-5 cd /root/quant && python scripts/desk_open_brief.py\n"
        "29 14 * * 1-5 cd /root/quant && python scripts/risk_precheck.py && "
        "python scripts/sync_p3_baskets.py --build\n",
        encoding="utf-8")
    assert desk_calendar_check.check(cal, cron)["ok"] is True
