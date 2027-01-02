#!/usr/bin/env python3
# coding: utf-8
"""CB PIT 行业/ST 过滤 A/B（2026-12-14）。

Pre-registration: logs/research_registration_cb_pit_industry_ab_20261214.md
只研究，不改配置、不下单。
"""
from __future__ import annotations

import json
import sys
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
OUT = ROOT / "logs" / "cb_pit_industry_ab_20261214.json"
MD = ROOT / "logs" / "cb_pit_industry_ab_20261214.md"
COST = 0.001
RATING = {"AAA": 0, "AA+": 1, "AA": 2, "AA-": 3, "A+": 4, "A": 5, "A-": 6}


def ts_code(stock: str) -> str:
    c = str(stock).zfill(6)
    if c.startswith(("600", "601", "603", "605", "688", "689")):
        return c + ".SH"
    if c.startswith(("000", "001", "002", "003", "300", "301", "302")):
        return c + ".SZ"
    if c.startswith(("4", "8", "92")):
        return c + ".BJ"
    return c + ".SZ"


def load_pit():
    ind = pd.read_parquet(META / "stock_industry_history_tushare.parquet")
    nm = pd.read_parquet(META / "stock_name_history_tushare.parquet")
    ind["in_date"] = pd.to_datetime(ind["in_date"])
    ind["out_date"] = pd.to_datetime(ind["out_date"])
    nm["start_date"] = pd.to_datetime(nm["start_date"])
    nm["end_date"] = pd.to_datetime(nm["end_date"])
    return ind, nm


def industry_at(ind, ts: str, dt: pd.Timestamp):
    d = ind[(ind.ts_code == ts) & (ind.in_date <= dt) &
            (ind.out_date.isna() | (ind.out_date > dt))]
    if d.empty:
        return None
    return str(d.sort_values("in_date").iloc[-1]["l1_name"])


def st_at(nm, ts: str, dt: pd.Timestamp):
    d = nm[(nm.ts_code == ts) & (nm.start_date <= dt) &
           (nm.end_date.isna() | (nm.end_date >= dt))]
    if d.empty:
        return False
    name = str(d.sort_values("start_date").iloc[-1]["name"])
    return "ST" in name.upper()


def rank_base(snap: pd.DataFrame) -> list[str]:
    df = snap.copy()
    df["code"] = df["code"].astype(str).str.zfill(6)
    df = df[~df["code"].str.startswith("404")]
    df["rating"] = df["rating"].apply(_strip_rating_suffix)
    df["rn"] = df["rating"].map(RATING).fillna(99)
    df = df[df["rn"] <= 6]
    df = df[pd.to_numeric(df["size"], errors="coerce") >= 0.5]
    p = pd.to_numeric(df["price"], errors="coerce")
    pr = pd.to_numeric(df["premium"], errors="coerce")
    df = df[~((p > 130) & (pr < 5))]
    df["dblow"] = pd.to_numeric(df["dblow"], errors="coerce")
    return df.dropna(subset=["dblow"]).sort_values("dblow")["code"].tolist()


def select(snap: pd.DataFrame, mode: str, ind, nm, uni, dt: pd.Timestamp):
    ranked = rank_base(snap)
    out, counts = [], {}
    for c in ranked:
        tsr = uni.get(c)
        if tsr is None:
            if mode == "A":
                out.append(c)
            continue
        if mode != "A" and st_at(nm, tsr, dt):
            continue
        if mode in ("C", "D"):
            industry = industry_at(ind, tsr, dt)
            if industry is None:
                continue
            if counts.get(industry, 0) >= 5:
                continue
            counts[industry] = counts.get(industry, 0) + 1
        out.append(c)
        if len(out) >= 25:
            break
    return out


def cb_leg(snaps, panel, mode, ind, nm, uni):
    dates = sorted(snaps["snap_date"].unique())
    out = []
    for i, s in enumerate(dates):
        nxt = dates[i + 1] if i + 1 < len(dates) else panel.index.max()
        top = select(snaps[snaps["snap_date"] == s], mode, ind, nm, uni, s)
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
    panel = pd.read_parquet(META / "cb_close_panel.parquet")
    panel["date"] = pd.to_datetime(panel["date"])
    panel = panel.sort_values("date").set_index("date")
    panel.columns = [str(c).zfill(6) for c in panel.columns]
    ind, nm = load_pit()
    uni_df = pd.read_parquet(META / "cb_universe.parquet")
    uni_df["code"] = uni_df["code"].astype(str).str.zfill(6)
    uni_df["stock_code"] = uni_df["stock_code"].astype(str).str.zfill(6)
    uni = {r.code: ts_code(r.stock_code) for r in uni_df.itertuples()}

    stock = pd.read_csv(STOCK_NAV, index_col=0, parse_dates=True)["2x15_30_70"].pct_change().dropna()
    import three_piece_40_60 as tpc
    tpc.W_STOCK, tpc.W_CB = 0.30, 0.70

    arms = {}
    for mode, label in (("A", "A_baseline"), ("B", "B_st"), ("C", "C_industry"),
                        ("D", "D_st_industry")):
        cb = cb_leg(snaps, panel, mode, ind, nm, uni)
        legs = pd.concat([stock.rename("s"), cb.rename("cb")], axis=1, join="inner").dropna()
        nav, trig, dh = combo(legs, halt=(-0.15, 0.02))
        arms[label] = {"nav": nav, "metrics": metrics_ret(nav.pct_change().fillna(0)),
                       "cb": metrics_ret(cb), "trig": trig, "dh": dh, "n": len(legs)}
    out = {"as_of": "2026-09-30", "cost_cb": COST,
           "arms": {k: {x: v[x] for x in ("metrics", "cb", "trig", "dh", "n")}
                    for k, v in arms.items()},
           "paired_vs_A": {}}
    for k in ("B_st", "C_industry", "D_st_industry"):
        out["paired_vs_A"][k] = paired(arms["A_baseline"]["nav"], arms[k]["nav"])
        sub = arms[k]["nav"]
        out.setdefault("oos", {})[k] = metrics_ret(sub[sub.index >= "2024-01-01"].pct_change().fillna(0))
    out["oos"]["A_baseline"] = metrics_ret(
        arms["A_baseline"]["nav"][arms["A_baseline"]["nav"].index >= "2024-01-01"].pct_change().fillna(0))
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    lines = ["# CB PIT 行业/ST 过滤 A/B（2026-12-14）", "",
             "- 预登记：`logs/research_registration_cb_pit_industry_ab_20261214.md`；"
             "PIT=Tushare SW L1 + namechange；CB 10bp/月；30/70；股票腿 A3。", "",
             "| 组合 | 年化 | Sharpe | 最大回撤 | CB腿年化 | CB腿DD | 熔断/暂停 |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for k in ("A_baseline", "B_st", "C_industry", "D_st_industry"):
        x = out["arms"][k]
        lines.append(f"| {k} | {x['metrics']['ann_pct']}% | {x['metrics']['sharpe']} | "
                     f"{x['metrics']['dd_pct']}% | {x['cb']['ann_pct']}% | "
                     f"{x['cb']['dd_pct']}% | {x['trig']}/{x['dh']} |")
    lines += ["", "## 配对（vs A）", "",
              "| 组合 | 年化差 | t | 95%CI | MDE80 |",
              "|---|---:|---:|---|---:|"]
    for k, x in out["paired_vs_A"].items():
        lines.append(f"| {k} | {x['ann_delta_pp']}pp | {x['t']} | "
                     f"{x['ci95_pp']} | {x['mde80_pp']}pp |")
    lines += ["", "## OOS 2024+", "",
              "| 组合 | 年化 | Sharpe | 最大回撤 |", "|---|---:|---:|---:|"]
    for k, x in out["oos"].items():
        lines.append(f"| {k} | {x['ann_pct']}% | {x['sharpe']} | {x['dd_pct']}% |")
    lines += ["", "## 判读（按预登记）", "",
              "- D 需年化≥A−0.5pp、Sharpe≥A、DD不差、OOS≥A；否则 FAIL/仅风险 overlay。",
              "- B/C 只描述；不调其他过滤；累计约 115 次检验；不接策略、不下单。"]
    MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for k in arms:
        logger.info(f"{k} {out['arms'][k]['metrics']} CB {out['arms'][k]['cb']}")
    logger.info(f"paired {out['paired_vs_A']}")
    logger.info(f"-> {OUT}\n-> {MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
