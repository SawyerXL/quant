#!/usr/bin/env python3
# coding: utf-8
"""当前 CSI800 历史（2019-2025）日线缺口扫描（2026-12-27）。

对象：当前官方 CSI800（csi800_members_official as_of 2026-12-21）的
2019-01-02~2025-12-31 日线；本地首末 bar 之间相对交易日历的缺失日期，
逐只向 baostock 查询 `tradestatus`：0=停牌（已核验），1=交易日洞，
缺失行=其他/未覆盖。只读扫描，不写数据。
输出：logs/current800_history_gap_scan_20261227.json。
需在 `.venv` 运行（baostock 安装在 .venv）。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "logs" / "current800_history_gap_scan_20261227.json"
START, END = "2019-01-02", "2025-12-31"


def bs_symbol(code: str) -> str:
    if code.startswith(("6", "9")):
        return "sh." + code
    if code.startswith(("4", "8", "920")):
        return "bj." + code
    return "sz." + code


def main() -> int:
    import baostock as bs

    off = pd.read_parquet(ROOT / "data_store" / "meta" / "csi800_members_official.parquet")
    codes = sorted(set(off["code"].astype(str).str.zfill(6)))
    cal_df = pd.read_parquet(ROOT / "data_store" / "meta" / "trade_calendar.parquet")
    cal = pd.to_datetime(cal_df["trade_date"]).dt.strftime("%Y-%m-%d")
    cal = [d for d in cal if START <= d <= END]
    cal_set = set(cal)

    missing_map = {}
    for code in codes:
        parts = []
        for y in range(2019, 2026):
            p = ROOT / "data_store" / "daily" / str(y) / f"{code}.parquet"
            if p.exists():
                d = pd.read_parquet(p, columns=["date"])
                d["date"] = pd.to_datetime(d["date"]).dt.strftime("%Y-%m-%d")
                parts.append(d)
        if not parts:
            continue
        ds = set(pd.concat(parts)["date"])
        ds = {x for x in ds if x in cal_set}
        if not ds:
            continue
        first, last = min(ds), max(ds)
        miss = [d for d in cal if first <= d <= last and d not in ds]
        if miss:
            missing_map[code] = miss
    print(f"current800 with local gaps 2019-2025: {len(missing_map)}", flush=True)

    login = bs.login()
    if login.error_code != "0":
        raise SystemExit(f"baostock login failed: {login.error_code}")
    res = {}
    t0 = time.time()
    try:
        for i, code in enumerate(sorted(missing_map)):
            rs = bs.query_history_k_data_plus(
                bs_symbol(code), "date,tradestatus",
                start_date=START, end_date=END, frequency="d", adjustflag="3")
            m = {}
            while rs.error_code == "0" and rs.next():
                r = rs.get_row_data()
                m[r[0]] = r[1]
            miss = missing_map[code]
            trading = [d for d in miss if m.get(d) == "1"]
            susp = [d for d in miss if m.get(d) == "0"]
            other = [d for d in miss if d not in m]
            res[code] = {
                "miss": len(miss), "trading": trading,
                "susp": len(susp), "other": other,
            }
            if (i + 1) % 50 == 0:
                print(f"progress {i+1}/{len(missing_map)} t={time.time()-t0:.1f}s", flush=True)
    finally:
        bs.logout()

    tot_miss = sum(v["miss"] for v in res.values())
    tot_tr = sum(len(v["trading"]) for v in res.values())
    tot_susp = sum(v["susp"] for v in res.values())
    tot_oth = sum(len(v["other"]) for v in res.values())
    out = {
        "as_of": "2026-12-27", "window": f"{START}..{END}",
        "universe": "current official CSI800 (as_of 2026-12-21)",
        "source": "local daily vs trade_calendar; baostock tradestatus",
        "codes_with_gaps": len(res), "total_missing": tot_miss,
        "trading_gap_rows": tot_tr, "susp_rows": tot_susp, "other_rows": tot_oth,
        "codes_with_trading_gaps": sorted(
            c for c, v in res.items() if v["trading"]),
        "records": {
            c: {"miss": v["miss"], "trading": len(v["trading"]),
                "susp": v["susp"], "other": len(v["other"]),
                "trading_dates": v["trading"][:20],
                "other_dates": v["other"][:20]}
            for c, v in res.items()
        },
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in
                      ["codes_with_gaps", "total_missing", "trading_gap_rows",
                       "susp_rows", "other_rows", "codes_with_trading_gaps"]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
