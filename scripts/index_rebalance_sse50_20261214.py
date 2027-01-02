#!/usr/bin/env python3
# coding: utf-8
"""上证50指数调样事件研究（2026-12-14）。

Pre-registration: logs/research_registration_index_rebalance_sse50_20261214.md
只研究，不接策略、不下单。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import akshare as ak
import numpy as np
import pandas as pd
from loguru import logger
from scipy.stats import norm

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from data.storage import load_daily, load_meta  # noqa: E402

META = ROOT / "data_store" / "meta"
OUT = ROOT / "logs" / "index_rebalance_sse50_20261214.json"
MD = ROOT / "logs" / "index_rebalance_sse50_20261214.md"
COST = 0.001
HS = (5, 10, 20)


def token():
    for line in (ROOT / ".env").read_text().splitlines():
        if line.startswith("TUSHARE_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError("TUSHARE_TOKEN missing")


def second_friday(year: int, month: int) -> pd.Timestamp:
    days = pd.date_range(f"{year}-{month:02d}-01", periods=31, freq="D")
    fridays = [d for d in days if d.month == month and d.weekday() == 4]
    return fridays[1]


def main() -> int:
    import tushare as ts
    pro = ts.pro_api(token())
    w = pro.index_weight(index_code="000016.SH", start_date="20150101",
                         end_date="20261214")
    w["trade_date"] = pd.to_datetime(w["trade_date"])
    w["code"] = w["con_code"].str.split(".").str[0].str.zfill(6)
    sets = {d: set(g["code"]) for d, g in w.groupby("trade_date")}
    wd = sorted(sets)

    cal = pd.read_parquet(META / "trade_calendar.parquet")
    cal["trade_date"] = pd.to_datetime(cal["trade_date"])
    cal = sorted(cal["trade_date"])

    idx = ak.stock_zh_index_daily(symbol="sh000016")
    idx["date"] = pd.to_datetime(idx["date"])
    idx = idx.sort_values("date").set_index("date")["close"].astype(float)

    events = []
    for y in range(2015, 2027):
        for m in (6, 12):
            sf = second_friday(y, m)
            eff = [d for d in cal if d > sf]
            if not eff:
                continue
            eff = eff[0]
            pre = [d for d in wd if d < eff]
            post = [d for d in wd if d > eff]
            if not pre or not post:
                continue
            pre, post = pre[-1], post[0]
            add = sorted(sets[post] - sets[pre])
            dele = sorted(sets[pre] - sets[post])
            if add or dele:
                events.append({"effective": eff, "pre": pre, "post": post,
                               "add": add, "dele": dele})
    logger.info(f"events {len(events)}")

    rows = []
    for ev in events:
        eff = ev["effective"]
        for kind, codes in (("add", ev["add"]), ("del", ev["dele"])):
            for c in codes:
                d = load_daily(c, "2015-01-01", "2026-12-14")
                if d.empty:
                    continue
                d["date"] = pd.to_datetime(d["date"])
                d = d.sort_values("date").reset_index(drop=True)
                i = d["date"].searchsorted(eff, side="right")
                if i >= len(d):
                    continue
                entry_date = d.loc[i, "date"]
                entry = float(d.loc[i, "open"])
                for h in HS:
                    j = i + h - 1
                    if j >= len(d):
                        continue
                    exit_date = d.loc[j, "date"]
                    exitp = float(d.loc[j, "close"])
                    b0 = idx.reindex([entry_date], method="ffill").iloc[0]
                    b1 = idx.reindex([exit_date], method="ffill").iloc[0]
                    if not np.isfinite(b0) or not np.isfinite(b1) or entry <= 0:
                        continue
                    raw = exitp / entry - 1
                    bench = b1 / b0 - 1
                    rows.append({"effective": eff, "kind": kind, "code": c,
                                 "h": h, "raw": raw, "excess": raw - bench,
                                 "net": raw - bench - COST})
    x = pd.DataFrame(rows)
    out = {"as_of": "2026-12-14", "events": len(events),
           "coverage": {"weights": int(len(w)), "event_dates": int(len(events))},
           "results": {}}
    for kind in ("add", "del"):
        out["results"][kind] = {}
        for h in HS:
            z = x[(x.kind == kind) & (x.h == h)]
            if z.empty:
                continue
            g = z.groupby("effective")["net"].mean()
            mean = float(z["net"].mean())
            se = float(g.std(ddof=1) / np.sqrt(len(g))) if len(g) > 1 else np.nan
            t = mean / se if se and se > 0 else None
            p = 2 * (1 - norm.cdf(abs(t))) if t is not None else None
            early = z[z.effective < pd.Timestamp("2021-01-01")]
            late = z[z.effective >= pd.Timestamp("2021-01-01")]
            out["results"][kind][f"h{h}"] = {
                "n": int(len(z)), "n_events": int(len(g)),
                "mean_pct": round(mean * 100, 3),
                "median_pct": round(float(z.net.median()) * 100, 3),
                "win_rate": round(float((z.net > 0).mean()) * 100, 1),
                "t": round(float(t), 2) if t is not None else None,
                "p": round(p, 4) if p is not None else None,
                "early_pct": round(float(early.net.mean()) * 100, 3) if len(early) else None,
                "late_pct": round(float(late.net.mean()) * 100, 3) if len(late) else None,
                "early_n": int(len(early)), "late_n": int(len(late))}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    lines = ["# 上证50调样事件研究（2026-12-14）", "",
             f"- 事件 {len(events)} 次；权重快照 {len(w)} 行；"
             "T+1 开盘入场，T+h 收盘退出；基准 000016；成本 10bp。", "",
             "| 类型 | h | n | 事件数 | 净超额 | 中位 | 胜率 | t | p | 15-20/21-26 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for kind, hs in out["results"].items():
        for h, s in hs.items():
            lines.append(f"| {kind} | {h} | {s['n']} | {s['n_events']} | "
                         f"{s['mean_pct']}% | {s['median_pct']}% | {s['win_rate']}% | "
                         f"{s['t']} | {s['p']} | {s['early_pct']}%/{s['late_pct']}% |")
    lines += ["", "## 判读（按预登记）", "",
              "- additions h10 需净超额>0、日期聚类 t≥2、两段同号；否则 FAIL。",
              "- deletions h10 需净超额<0、t≤−2；否则只作描述。",
              "- 不调参数；不接策略、不下单；累计约 122 次检验。"]
    MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info(f"-> {OUT}\n-> {MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
