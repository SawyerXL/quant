#!/usr/bin/env python3
# coding: utf-8
"""真双低 vs 价格单因子 A/B（2026-12-14）。

Pre-registration: logs/research_registration_cb_true_doublelow_20261214.md
Tushare cb_daily cb_over_rate 提供历史转股溢价率。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from loguru import logger

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from data.cb_select import _strip_rating_suffix  # noqa: E402
from three_piece_40_60 import combo, metrics_ret  # noqa: E402

META = ROOT / "data_store" / "meta"
STOCK_NAV = ROOT / "logs" / "alloc_30_70_stock_nav_20261113.csv"
PREM_PANEL = ROOT / "logs" / "cb_premium_snapshot_panel_20261214.parquet"
OUT = ROOT / "logs" / "cb_true_doublelow_ab_20261214.json"
MD = ROOT / "logs" / "cb_true_doublelow_ab_20261214.md"
COST = 0.001
RATING = {"AAA": 0, "AA+": 1, "AA": 2, "AA-": 3, "A+": 4, "A": 5, "A-": 6}


def token():
    for line in (ROOT / ".env").read_text().splitlines():
        if line.startswith("TUSHARE_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError("TUSHARE_TOKEN missing")


def build_premium_panel(snaps):
    cache = PREM_PANEL
    if cache.exists():
        return pd.read_parquet(cache)
    import tushare as ts
    pro = ts.pro_api(token())
    cal = pd.read_parquet(META / "trade_calendar.parquet")
    cal["trade_date"] = pd.to_datetime(cal["trade_date"])
    cal = sorted(cal["trade_date"])
    rows = []
    for s in sorted(snaps["snap_date"].unique()):
        d = [x for x in cal if x <= s]
        if not d:
            continue
        td = d[-1]
        try:
            x = pro.cb_daily(trade_date=td.strftime("%Y%m%d"),
                             fields="ts_code,trade_date,close,cb_value,cb_over_rate")
            if len(x):
                x["code"] = x["ts_code"].str.split(".").str[0]
                x["snap_date"] = s
                rows.append(x[["code", "snap_date", "close", "cb_value", "cb_over_rate"]])
            time.sleep(0.05)
        except Exception as e:
            logger.warning(f"cb_daily {td.date()} failed: {e}")
    out = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
    if len(out):
        out.to_parquet(cache, index=False)
    return out


EXCLUDE: set[str] = set()


def select(snap: pd.DataFrame, prem: pd.DataFrame, mode: str) -> list[str]:
    df = snap.copy()
    if EXCLUDE:
        df = df[~df["code"].isin(EXCLUDE)]
    df["code"] = df["code"].astype(str).str.zfill(6)
    df = df.merge(prem[["code", "cb_over_rate"]], on="code", how="left")
    df = df[~df["code"].str.startswith("404")]
    df["rating"] = df["rating"].apply(_strip_rating_suffix)
    df["rn"] = df["rating"].map(RATING).fillna(99)
    df = df[df["rn"] <= 6]
    df = df[pd.to_numeric(df["size"], errors="coerce") >= 0.5]
    price = pd.to_numeric(df["price"], errors="coerce")
    prem = pd.to_numeric(df["cb_over_rate"], errors="coerce")
    df = df[~( (price > 130) & (prem < 5) )]
    df["price"] = price
    df["prem"] = prem
    df["dblow"] = price if mode == "A" else price + prem
    df = df.dropna(subset=["dblow"])
    return df.sort_values("dblow")["code"].tolist()[:25]


def cb_leg(snaps, panel, prem_panel, mode):
    dates = sorted(snaps["snap_date"].unique())
    out = []
    for i, s in enumerate(dates):
        nxt = dates[i + 1] if i + 1 < len(dates) else panel.index.max()
        p = prem_panel[prem_panel["snap_date"] == s]
        top = select(snaps[snaps["snap_date"] == s], p, mode)
        cols = [c for c in top if c in panel.columns]
        days = panel.index[(panel.index > s) & (panel.index <= nxt)]
        if not cols or len(days) == 0:
            continue
        r = panel[cols].pct_change(fill_method=None).loc[days].mean(axis=1)
        r.iloc[0] -= COST
        out.append(r)
    x = pd.concat(out).sort_index()
    return x[~x.index.duplicated()]


def paired(a, b):
    ra, rb = a.pct_change().dropna(), b.pct_change().dropna()
    x = pd.concat([ra.rename("a"), rb.rename("b")], axis=1, join="inner").dropna()
    ma = (1 + x.a).resample("ME").prod() - 1
    mb = (1 + x.b).resample("ME").prod() - 1
    d = (mb - ma).dropna()
    n = len(d); mean = float(d.mean()); se = float(d.std(ddof=1) / np.sqrt(n))
    ann = mean * 12 * 100; se_ann = se * 12 * 100
    return {"ann_delta_pp": round(ann, 3), "t": round(mean / se, 3) if se else None,
            "ci95_pp": [round(ann - 1.96 * se_ann, 3), round(ann + 1.96 * se_ann, 3)],
            "mde80_pp": round(2.802 * se_ann, 3), "n_months": int(n)}


def main() -> int:
    snaps = pd.read_parquet(META / "cb_snapshots.parquet")
    snaps["snap_date"] = pd.to_datetime(snaps["snap_date"])
    snaps["code"] = snaps["code"].astype(str).str.zfill(6)
    global EXCLUDE
    red = pd.read_parquet(META / "cb_redemptions.parquet") if (META / "cb_redemptions.parquet").exists() else pd.DataFrame()
    ew = pd.read_parquet(META / "cb_expiry_watch.parquet") if (META / "cb_expiry_watch.parquet").exists() else pd.DataFrame()
    exclude = set()
    if len(red): exclude |= set(red["code"].astype(str).str.zfill(6))
    if len(ew):
        st = ew.get("强赎状态", pd.Series(dtype=str)).astype(str)
        exclude |= set(ew.loc[st.str.contains("强赎|临近到期", na=False), "代码"].astype(str).str.zfill(6))
    EXCLUDE = exclude
    logger.info(f"exclude redemption/expiry codes {len(EXCLUDE)}")
    prem_panel = build_premium_panel(snaps)
    panel = pd.read_parquet(META / "cb_close_panel.parquet")
    panel["date"] = pd.to_datetime(panel["date"])
    panel = panel.sort_values("date").set_index("date")
    panel.columns = [str(c).zfill(6) for c in panel.columns]
    stock = pd.read_csv(STOCK_NAV, index_col=0, parse_dates=True)["2x15_30_70"].pct_change().dropna()

    import three_piece_40_60 as tpc
    tpc.W_STOCK, tpc.W_CB = 0.30, 0.70
    arms = {}
    for mode, label in (("A", "A_price"), ("B", "B_true_doublelow")):
        cb = cb_leg(snaps, panel, prem_panel, mode)
        legs = pd.concat([stock.rename("s"), cb.rename("cb")], axis=1, join="inner").dropna()
        nav, trig, dh = combo(legs, halt=(-0.15, 0.02))
        arms[label] = {"nav": nav, "metrics": metrics_ret(nav.pct_change().fillna(0)),
                       "cb": metrics_ret(cb), "trig": trig, "dh": dh, "n": len(legs)}
    out = {"as_of": "2026-09-30", "premium_rows": int(len(prem_panel)),
           "premium_dates": int(prem_panel["snap_date"].nunique()) if len(prem_panel) else 0,
           "arms": {k: {x: v[x] for x in ("metrics", "cb", "trig", "dh", "n")}
                    for k, v in arms.items()},
           "paired": paired(arms["A_price"]["nav"], arms["B_true_doublelow"]["nav"])}
    for k in arms:
        sub = arms[k]["nav"]
        out.setdefault("oos", {})[k] = metrics_ret(
            sub[sub.index >= "2024-01-01"].pct_change().fillna(0))
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    lines = ["# 真双低 vs 价格单因子（2026-12-14）", "",
             "- 预登记：`logs/research_registration_cb_true_doublelow_20261214.md`；"
             f"Tushare premium {out['premium_dates']} 个快照日 / {out['premium_rows']} 行。",
             "- A=price-only；B=price+cb_over_rate；同过滤/top25/月度/30/70。", "",
             "| 组合 | 年化 | Sharpe | 最大回撤 | CB腿年化 | CB腿DD |",
             "|---|---:|---:|---:|---:|---:|"]
    for k in ("A_price", "B_true_doublelow"):
        x = out["arms"][k]
        lines.append(f"| {k} | {x['metrics']['ann_pct']}% | {x['metrics']['sharpe']} | "
                     f"{x['metrics']['dd_pct']}% | {x['cb']['ann_pct']}% | {x['cb']['dd_pct']}% |")
    lines += ["", f"- 配对 B−A：{out['paired']}", "",
              "## OOS 2024+", "",
              "| 组合 | 年化 | Sharpe | 最大回撤 |", "|---|---:|---:|---:|"]
    for k, x in out["oos"].items():
        lines.append(f"| {k} | {x['ann_pct']}% | {x['sharpe']} | {x['dd_pct']}% |")
    lines += ["", "## 判读（按预登记）", "",
              "- B 需年化≥A+0.5pp、Sharpe≥A、DD不差、OOS≥A；否则 FAIL/仅风险 overlay。",
              "- 不调 topN/其他过滤；累计约 116 次检验；不接策略、不下单。"]
    MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info(f"A {arms['A_price']['metrics']} B {arms['B_true_doublelow']['metrics']}")
    logger.info(f"paired {out['paired']} premium rows {len(prem_panel)}")
    logger.info(f"-> {OUT}\n-> {MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
