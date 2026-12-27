#!/usr/bin/env python3
# coding: utf-8
"""用 baostock tradestatus=0 核验宇宙近期缺失交易日是否停牌（2026-12-27）。

背景：周检把日线缺失一律当缺口（只能推断停牌）；301611 2026-12-11~12-24
经三源确认停牌仍被标 FAIL。本脚本只对"近期有缺失的宇宙代码"查 baostock
历史 K 线 tradestatus：=0 记为独立源核验停牌（verified_suspensions），
=tradestatus1/无记录则保留为数据缺口（不豁免）。
产物：data_store/meta/verified_suspensions.parquet
      logs/verify_suspensions_20261227.json
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import baostock as bs
import pandas as pd

ROOT = Path(__file__).parent.parent
DATA = ROOT / "data_store"
META = DATA / "meta"
OUT = META / "verified_suspensions.parquet"
LOG = ROOT / "logs" / "verify_suspensions_20261227.json"
BAK = DATA / "backup_verified_suspensions_20261227" / "verified_suspensions.parquet"
AS_OF = "2026-12-27"


def _bs_code(code: str) -> str:
    prefix = "sh" if code.startswith("6") else (
        "bj" if code[:1] in "489" else "sz")
    return f"{prefix}.{code}"


def classify_gaps(missing_dates: list[str], rows: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    """rows=(date,tradestatus) -> (verified_suspended_dates, unverified_gap_dates)."""
    status = {str(d)[:10]: str(ts) for d, ts in rows}
    verified, unverified = [], []
    for d in missing_dates:
        if status.get(d) == "0":
            verified.append(d)
        else:
            unverified.append(d)
    return verified, unverified


def _fetch_status(code: str, start: str, end: str) -> list[tuple[str, str]]:
    rows = []
    rs = bs.query_history_k_data_plus(
        _bs_code(code), "date,tradestatus",
        start_date=start, end_date=end, frequency="d", adjustflag="3")
    while getattr(rs, "error_code", "0") == "0" and rs.next():
        r = rs.get_row_data()
        rows.append((r[0], r[1]))
    return rows


def main():
    cal = pd.read_parquet(META / "trade_calendar.parquet")
    cal["d"] = pd.to_datetime(cal["trade_date"]).dt.strftime("%Y-%m-%d")
    upto = "2026-12-25"          # as_of freeze: last completed trading day
    recent = [d for d in sorted(cal["d"]) if d <= upto][-120:]
    uni = pd.read_parquet(META / "csi800_members_official.parquet")
    codes = sorted(uni["code"].astype(str).str.zfill(6).unique())
    missing_by_code = {}
    for code in codes:
        have = set()
        for yr in (2025, 2026):
            p = DATA / "daily" / str(yr) / f"{code}.parquet"
            if p.exists():
                try:
                    d = pd.read_parquet(p, columns=["date"])
                    have.update(pd.to_datetime(d["date"]).dt.strftime("%Y-%m-%d"))
                except Exception:
                    pass
        miss = [x for x in recent if x not in have]
        if miss:
            missing_by_code[code] = miss
    print(f"missing codes: {len(missing_by_code)}", flush=True)
    verified_rows, gap_rows = [], []
    if missing_by_code:
        lg = bs.login()
        if getattr(lg, "error_code", "0") != "0":
            raise SystemExit(f"baostock login failed: {lg.error_msg}")
        for code, miss in missing_by_code.items():
            rows = _fetch_status(code, miss[0], miss[-1])
            ver, unver = classify_gaps(miss, rows)
            for d in ver:
                verified_rows.append({"code": code, "date": d,
                                      "source": "baostock_tradestatus0",
                                      "checked_at": AS_OF})
            for d in unver:
                gap_rows.append({"code": code, "date": d})
            print(f"{code}: missing {len(miss)} verified_susp {len(ver)} gap {len(unver)}", flush=True)
        bs.logout()
    vdf = pd.DataFrame(verified_rows, columns=["code", "date", "source", "checked_at"])
    if vdf.empty and OUT.exists():
        vdf = pd.read_parquet(OUT)
    if not vdf.empty:
        META.mkdir(parents=True, exist_ok=True)
        if OUT.exists():
            BAK.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(OUT, BAK)
        vdf = vdf.drop_duplicates(["code", "date"]).sort_values(["code", "date"])
        vdf.to_parquet(OUT, index=False)
    LOG.write_text(json.dumps({
        "as_of": AS_OF, "universe_missing_codes": len(missing_by_code),
        "verified_suspensions": len(vdf),
        "unverified_gap_rows": gap_rows[:200],
        "out": str(OUT),
    }, ensure_ascii=False, indent=2))
    print(f"verified rows={len(vdf)} unverified gaps={len(gap_rows)} -> {OUT}")


if __name__ == "__main__":
    main()
