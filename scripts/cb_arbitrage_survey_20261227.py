#!/usr/bin/env python3
# coding: utf-8
"""可转债套利方法/空间调研汇总（2026-12-27）。

输出机器可复现 JSON：reports/research/cb_arbitrage_space_20261227.json
输入：
- reports/research/cb_value_analysis_active_20261227.parquet（东财价值分析历史，
  当前301只活跃CB，2026-12-27抓取）
- akshare bond_zh_cov（2026新发/申购统计，实时抓取）
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import akshare as ak
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
VAL = ROOT / "reports" / "research" / "cb_value_analysis_active_20261227.parquet"
OUT = ROOT / "reports" / "research" / "cb_arbitrage_space_20261227.json"


def main() -> int:
    d = pd.read_parquet(VAL)
    d = d[(d["fclose"] > 0) & (d["swapvalue"] > 0) & d["swapor"].notna()].copy()
    d["date"] = pd.to_datetime(d["date"])
    d["year"] = d["date"].dt.year
    last_date = d["date"].max()
    last = d[d["date"] == last_date].copy()

    hist = {
        "rows_valid": int(len(d)), "bonds": int(d["code"].nunique()),
        "dates": int(d["date"].nunique()),
        "date_min": str(d["date"].min().date()), "date_max": str(last_date.date()),
    }
    by_year = {}
    for y, g in d.groupby("year"):
        by_year[str(int(y))] = {
            "bond_days": int(len(g)), "bonds": int(g["code"].nunique()),
            "neg_count": int((g["premium"] if "premium" in g else g["swapor"]).lt(0).sum()),
            "neg_share": float((g["swapor"] < 0).mean()),
            "lt_neg1_count": int((g["swapor"] < -1).sum()),
            "lt_neg2_count": int((g["swapor"] < -2).sum()),
            "min_premium": float(g["swapor"].min()),
            "median_premium": float(g["swapor"].median()),
        }
    thresholds = {}
    for t in [0, -0.5, -1, -2, -3, -5]:
        x = d[d["swapor"] < t]
        thresholds[str(t)] = {
            "bond_days": int(len(x)), "bonds": int(x["code"].nunique()),
            "days": int(x["date"].nunique()),
            "mean_premium": float(x["swapor"].mean()) if len(x) else None,
            "min_premium": float(x["swapor"].min()) if len(x) else None,
        }
    worst = d.sort_values("swapor").head(10)[
        ["date", "code", "name", "fclose", "swapvalue", "swapor"]].copy()
    worst["date"] = worst["date"].dt.strftime("%Y-%m-%d")

    current = {
        "date": str(last_date.date()), "bonds": int(len(last)),
        "neg_count": int((last["swapor"] < 0).sum()),
        "le_0_5_count": int((last["swapor"] <= 0.5).sum()),
        "lt_1_count": int((last["swapor"] < 1).sum()),
        "median_premium": float(last["swapor"].median()),
        "min_premium": float(last["swapor"].min()),
        "price_lt_100": int((last["fclose"] < 100).sum()),
        "price_lt_110": int((last["fclose"] < 110).sum()),
        "lowest_premium": last.sort_values("swapor").head(8)[
            ["code", "name", "fclose", "swapvalue", "swapor"]].to_dict("records"),
    }

    # 2026 新债申购（用于打新空间参考）
    cov = ak.bond_zh_cov()
    cov["申购日期"] = pd.to_datetime(cov["申购日期"], errors="coerce")
    cov["中签率"] = pd.to_numeric(cov["中签率"], errors="coerce")
    cov["发行规模"] = pd.to_numeric(cov["发行规模"], errors="coerce")
    y26 = cov[cov["申购日期"].dt.year == 2026]
    issuance = {
        "issues_2026": int(len(y26)),
        "sum_issue_size_yi": float(y26["发行规模"].sum()),
        "allotment_rate_pct_mean": float(y26["中签率"].mean()),
        "allotment_rate_pct_median": float(y26["中签率"].median()),
        "allotment_rate_pct_min": float(y26["中签率"].min()),
        "allotment_rate_pct_max": float(y26["中签率"].max()),
        "n_with_rate": int(y26["中签率"].notna().sum()),
    }

    out = {
        "as_of": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "eastmoney RPTA_WEB_KZZ_LS (cached parquet) + akshare bond_zh_cov + sina spot active list",
        "caveat": "仅当前301只活跃CB（2021-2026持续存续样本），生存者偏差；历史负溢价机会可能被低估",
        "historical": hist, "by_year": by_year, "thresholds": thresholds,
        "current": current, "worst_negative_events": worst.to_dict("records"),
        "issuance_2026": issuance,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in
                      ["current", "by_year", "thresholds", "issuance_2026"]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
