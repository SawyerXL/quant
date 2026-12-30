#!/usr/bin/env python3
# coding: utf-8
"""688795（摩尔线程）复权口径审计（2026-12-30）。

触发：健康行 qfq_drift flags=['688795'] 且 status=ok/ratios=0、basis=unknown_unaudited；
实为“口径未审”而非漂移。取证：
- 本地 688795 日线 vs baostock 原始(adjustflag=3)与后复权(adjustflag=2)
  全历史逐日比对；
- Tushare dividend 全量检查是否有实施分红/送转；
若三源一致（无除权事件）→ 登记 basis=qfq（source=no_action_audit_20261230），
备份原 registry；本脚本只在三源一致时写 registry。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
CODE = "688795"
REG = ROOT / "data_store" / "meta" / "adjust_basis_registry.parquet"
BAK = ROOT / "data_store" / "backup_adjust_basis_registry_20261230.parquet"
LOG = ROOT / "logs" / "audit_688795_basis_20261230.json"
START, END = "2025-12-05", "2026-12-30"


def main() -> int:
    import baostock as bs
    import tushare as ts

    frames = []
    for y in (2025, 2026):
        p = ROOT / "data_store" / "daily" / str(y) / f"{CODE}.parquet"
        if p.exists():
            frames.append(pd.read_parquet(p))
    loc = pd.concat(frames, ignore_index=True)
    loc["date"] = pd.to_datetime(loc["date"]).dt.strftime("%Y-%m-%d")
    loc = loc[["date", "open", "high", "low", "close"]].sort_values("date")

    login = bs.login()
    if login.error_code != "0":
        raise SystemExit("baostock login failed")
    bs_data = {}
    try:
        for adj in ("3", "2"):
            rs = bs.query_history_k_data_plus(
                "sh." + CODE, "date,open,high,low,close",
                start_date=START, end_date=END, frequency="d", adjustflag=adj)
            rows = []
            while rs.error_code == "0" and rs.next():
                rows.append(rs.get_row_data())
            d = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close"])
            for c in ["open", "high", "low", "close"]:
                d[c] = pd.to_numeric(d[c], errors="coerce")
            bs_data[adj] = d
    finally:
        bs.logout()

    checks = {}
    for adj in ("3", "2"):
        m = loc.merge(bs_data[adj], on="date", suffixes=("_loc", "_bs"))
        m = m.dropna(subset=["close_loc", "close_bs"])
        diff = (m["close_loc"] - m["close_bs"]).abs()
        checks[f"baostock_adj{adj}"] = {
            "n_common": int(len(m)),
            "max_abs_diff": float(diff.max()) if len(m) else None,
        }
    # local vs baostock raw/qfq overlap should be full history; both adj equal
    a3 = bs_data["3"].set_index("date")
    a2 = bs_data["2"].set_index("date")
    both = a3.join(a2, lsuffix="_raw", rsuffix="_qfq", how="inner").dropna()
    max_raw_qfq = float((both["close_raw"] - both["close_qfq"]).abs().max()) if len(both) else None

    load_dotenv(ROOT / ".env")
    pro = ts.pro_api(os.getenv("TUSHARE_TOKEN"))
    td = pro.dividend(ts_code=CODE + ".SH")
    implemented = td[td["div_proc"] == "实施"] if len(td) else td
    has_action = bool(len(implemented) and (
        pd.to_numeric(implemented.get("cash_div"), errors="coerce").fillna(0).gt(0).any()
        or pd.to_numeric(implemented.get("stk_div"), errors="coerce").fillna(0).gt(0).any()
        or implemented.get("ex_date").notna().any()))

    ok = (checks["baostock_adj3"]["max_abs_diff"] is not None
          and checks["baostock_adj3"]["max_abs_diff"] <= 0.01
          and checks["baostock_adj2"]["max_abs_diff"] is not None
          and checks["baostock_adj2"]["max_abs_diff"] <= 0.01
          and max_raw_qfq is not None and max_raw_qfq <= 0.01
          and not has_action)
    log = {
        "code": CODE, "as_of": "2026-12-30",
        "checks": checks,
        "baostock_raw_vs_qfq_max_abs_diff": max_raw_qfq,
        "tushare_dividend_rows": int(len(td)),
        "tushare_implemented_action": has_action,
        "decision": "set basis=qfq (no corporate action; raw==qfq; local matches)" if ok else "SKIP: source mismatch",
    }
    if not ok:
        LOG.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(log, ensure_ascii=False, indent=2))
        return 1
    reg = pd.read_parquet(REG)
    reg["code"] = reg["code"].astype(str).str.zfill(6)
    if not BAK.exists():
        shutil.copy2(REG, BAK)
    old = reg.loc[reg["code"] == CODE, ["basis", "source"]].to_dict("records")
    log["registry_before"] = old
    reg.loc[reg["code"] == CODE, "basis"] = "qfq"
    reg.loc[reg["code"] == CODE, "source"] = "no_action_audit_20261230"
    reg.to_parquet(REG, index=False)
    log["registry_after"] = {"basis": "qfq", "source": "no_action_audit_20261230"}
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(log, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
