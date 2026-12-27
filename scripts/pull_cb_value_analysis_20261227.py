#!/usr/bin/env python3
# coding: utf-8
"""拉取当前活跃可转债的东方财富价值分析历史（仅供折价套利研究，2026-12-27）。

来源：东方财富 RPTA_WEB_KZZ_LS（日期/转股价值/纯债价值/转股溢价率/收盘价/转股价）。
宇宙：新浪沪深可转债实时（2026-12-25/27 有成交的活跃券）。
输出：reports/research/cb_value_analysis_active_20261227.parquet + _meta.json。
用途：只做研究数据；不写入 CB 生产信号链，不改 CB 腿数据口径。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import akshare as ak
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "reports" / "research" / "cb_value_analysis_active_20261227.parquet"
META = ROOT / "reports" / "research" / "cb_value_analysis_active_20261227_meta.json"
URL = "https://datacenter-web.eastmoney.com/api/data/get"
TOKEN = "894050c76af8597a853f5b408b759f5d"


def main() -> int:
    spot = ak.bond_zh_hs_cov_spot()
    spot["code"] = spot["code"].astype(str).str.zfill(6)
    for c in ["trade", "volume"]:
        spot[c] = pd.to_numeric(spot[c], errors="coerce")
    active = spot[(spot["trade"] > 0) & (spot["volume"] > 0)]
    codes = sorted(active["code"].unique())
    session = requests.Session()
    rows = []
    missing = []
    for i, code in enumerate(codes):
        params = {
            "sty": "ALL", "token": TOKEN, "st": "date", "sr": "1",
            "source": "WEB", "type": "RPTA_WEB_KZZ_LS",
            "filter": f'(zcode="{code}")', "p": "1", "ps": "8000",
        }
        try:
            r = session.get(URL, params=params, timeout=20)
            data = r.json().get("result", {}).get("data") or []
        except Exception as e:  # noqa: BLE001
            data = []
            missing.append({"code": code, "error": type(e).__name__})
        if not data:
            missing.append({"code": code, "error": "empty"})
        for x in data:
            rows.append({
                "code": code, "date": str(x.get("DATE", ""))[:10],
                "swapvalue": x.get("SWAPVALUE"),
                "purebondvalue": x.get("PUREBONDVALUE"),
                "purebondor": x.get("PUREBONDOR"),
                "swapor": x.get("SWAPOR"),
                "fclose": x.get("FCLOSE"),
                "swapprice": x.get("SWAPPRICE"),
                "name": x.get("BOND_NAME_ABBR"),
            })
        if (i + 1) % 50 == 0:
            print(f"{i + 1}/{len(codes)} rows={len(rows)}", flush=True)
        time.sleep(0.03)
    d = pd.DataFrame(rows)
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    for c in ["swapvalue", "purebondvalue", "purebondor", "swapor", "fclose", "swapprice"]:
        d[c] = pd.to_numeric(d[c], errors="coerce")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    d.to_parquet(OUT, index=False)
    meta = {
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "eastmoney RPTA_WEB_KZZ_LS + sina bond_zh_hs_cov_spot active list",
        "active_codes": len(codes), "rows": int(len(d)), "missing": missing,
        "date_min": str(d["date"].min()), "date_max": str(d["date"].max()),
        "path": str(OUT.relative_to(ROOT)),
    }
    META.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
