#!/usr/bin/env python3
# coding: utf-8
"""可转债下修条款事件研究（2026-12-14）。

Pre-registration: logs/research_registration_cb_clause_event_20261214.md
只研究，不接策略、不下单。
"""
from __future__ import annotations

import bisect
import json
from pathlib import Path

import numpy as np
import pandas as pd
from loguru import logger
from scipy.stats import norm

ROOT = Path(__file__).resolve().parents[1]
META = ROOT / "data_store" / "meta"
CB_DAILY = ROOT / "data_store" / "convertible_bonds" / "daily"
OUT = ROOT / "logs" / "cb_clause_event_20261214.json"
MD = ROOT / "logs" / "cb_clause_event_20261214.md"
COST = 0.001
HORIZONS = (1, 3, 5, 10)
EVENTS = {
    "proposal": "cb_clause_events_proposal.parquet",
    "trigger": "cb_clause_events_trigger.parquet",
    "not_revise": "cb_clause_events_not_revise.parquet",
}


def load_events(fname: str) -> pd.DataFrame:
    d = pd.read_parquet(META / fname)
    d["ann_date"] = pd.to_datetime(d["ann_date"])
    d = d.drop_duplicates(["code", "ann_date", "kind"]).sort_values(["code", "ann_date"])
    return d


def load_cb(code: str):
    p = CB_DAILY / f"{code}.parquet"
    if not p.exists():
        return None
    d = pd.read_parquet(p)
    d["date"] = pd.to_datetime(d["date"])
    d = d.sort_values("date").drop_duplicates("date")
    for c in ("open", "close"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    return d.dropna(subset=["open", "close"]).reset_index(drop=True)


def cluster_stats(x: pd.DataFrame, col: str) -> dict:
    """按入场日聚类：日期均值序列的 t。"""
    if x.empty:
        return {"n": 0, "n_dates": 0}
    g = x.groupby("entry_date")[col].mean()
    n = len(x)
    nd = len(g)
    mean = float(x[col].mean())
    if nd < 2:
        return {"n": n, "n_dates": nd, "mean_pct": round(mean * 100, 3),
                "t": None, "p": None}
    se = float(g.std(ddof=1) / np.sqrt(nd))
    t = mean / se if se > 0 else None
    p = float(2 * (1 - norm.cdf(abs(t)))) if t is not None else None
    return {"n": n, "n_dates": nd,
            "mean_pct": round(mean * 100, 3),
            "median_pct": round(float(x[col].median()) * 100, 3),
            "win_rate": round(float((x[col] > 0).mean()) * 100, 1),
            "t": round(float(t), 2) if t is not None else None,
            "p": round(p, 4) if p is not None else None}


def main() -> int:
    # 2026-12-14 修正：cb_index 有长缺口，改用 cb_close_panel 等权日收益
    panel = pd.read_parquet(META / "cb_close_panel.parquet")
    panel["date"] = pd.to_datetime(panel["date"])
    panel = panel.sort_values("date").set_index("date")
    bench_ret = panel.pct_change(fill_method=None).mean(axis=1).dropna()
    out = {"as_of": "2026-12-14", "cost_rt": COST,
           "entry": "T+1 open; exit T+h close; benchmark cb_close_panel equal-weight close/close",
           "events": {}, "coverage": {}}

    for kind, fname in EVENTS.items():
        ev = load_events(fname)
        rows = []
        cache = {}
        last_i = {}
        for _, r in ev.iterrows():
            code = str(r["code"]).zfill(6)
            if code not in cache:
                cache[code] = load_cb(code)
            d = cache[code]
            if d is None or len(d) < 20:
                continue
            dates = d["date"].tolist()
            ann = r["ann_date"]
            i = bisect.bisect_right(dates, ann)
            if i >= len(d):
                continue
            # 同代码 20 个交易日内只保留第一条
            if code in last_i and i - last_i[code] < 20:
                continue
            last_i[code] = i
            entry_date = dates[i]
            rec = {"code": code, "kind": kind, "ann_date": ann,
                   "entry_date": entry_date, "entry_open": float(d.loc[i, "open"])}
            for h in HORIZONS:
                j = i + h - 1
                if j >= len(d):
                    continue
                exit_date = dates[j]
                w = bench_ret.loc[entry_date:exit_date]
                if len(w) == 0:
                    continue
                bench = float((1 + w).prod() - 1)
                raw = float(d.loc[j, "close"]) / rec["entry_open"] - 1
                rec[f"raw_{h}"] = raw
                rec[f"excess_{h}"] = raw - bench
                rec[f"net_{h}"] = raw - bench - COST
                rec[f"exit_{h}"] = exit_date
            rows.append(rec)
        x = pd.DataFrame(rows)
        out["coverage"][kind] = {
            "raw_events": int(len(ev)), "used_events": int(len(x)),
            "codes": int(x["code"].nunique()) if len(x) else 0,
            "start": str(x["ann_date"].min().date()) if len(x) else None,
            "end": str(x["ann_date"].max().date()) if len(x) else None,
        }
        out["events"][kind] = {}
        for h in HORIZONS:
            col = f"net_{h}"
            if col not in x.columns:
                continue
            z = x.dropna(subset=[col])
            st = cluster_stats(z, col)
            # OOS split
            early = z[z["ann_date"] < pd.Timestamp("2024-01-01")]
            late = z[z["ann_date"] >= pd.Timestamp("2024-01-01")]
            st["early_mean_pct"] = round(float(early[col].mean()) * 100, 3) if len(early) else None
            st["late_mean_pct"] = round(float(late[col].mean()) * 100, 3) if len(late) else None
            st["early_n"] = int(len(early)); st["late_n"] = int(len(late))
            st["raw_mean_pct"] = round(float(z[f"raw_{h}"].mean()) * 100, 3)
            st["excess_mean_pct"] = round(float(z[f"excess_{h}"].mean()) * 100, 3)
            out["events"][kind][f"h{h}"] = st
        logger.info(f"{kind} used={len(x)} {out['events'][kind]}")

    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    lines = [
        "# 可转债下修条款事件研究（2026-12-14）", "",
        "- 预登记：`logs/research_registration_cb_clause_event_20261214.md`；"
        "T+1 开盘入场，T+h 收盘退出；基准 cb_close_panel 等权；成本往返 10bp。",
        "- 数据修正：cb_index 有长缺口，原基准结果作废；本表用等权 CB 面板。",
        "- 同代码 20 个交易日内只保留第一条；按入场日聚类 t。", "",
        "## 覆盖", "",
        "| 事件 | 原始 | 使用 | 代码 | 区间 |",
        "|---|---:|---:|---:|---|",
    ]
    for k, c in out["coverage"].items():
        lines.append(f"| {k} | {c['raw_events']} | {c['used_events']} | "
                     f"{c['codes']} | {c['start']}~{c['end']} |")
    lines += ["", "## 结果（净超额，扣 10bp）", "",
              "| 事件 | h | n | 日期 | 净超额均值 | 中位 | 胜率 | t | p | 早期/晚期 |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for kind, hs in out["events"].items():
        for h, s in hs.items():
            if not s.get("n"):
                continue
            lines.append(
                f"| {kind} | {h} | {s['n']} | {s['n_dates']} | {s['mean_pct']}% | "
                f"{s.get('median_pct','-')}% | {s.get('win_rate','-')}% | "
                f"{s.get('t','-')} | {s.get('p','-')} | "
                f"{s.get('early_mean_pct','-')}%/{s.get('late_mean_pct','-')}% |"
            )
    lines += [
        "", "## 判读（按预登记）", "",
        "- proposal h=5 需净超额>0、日期聚类 t≥2、2024-2026 同号；否则 FAIL。",
        "- trigger h=5 需净超额>0、t≥2；否则只作描述。",
        "- not_revise h=5 需净超额<0、t≤−2；否则只作描述。",
        "- 12 个主检验，累计约 111 次；不校正；不接策略、不下单。",
    ]
    MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info(f"-> {OUT}\n-> {MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
