#!/usr/bin/env python3
# coding: utf-8
"""30/70 股票腿 TOP30 vs 宽基 ETF A/B（2026-12-14）。

Pre-registration: logs/research_registration_stock_leg_index_20261214.md
只研究，不改配置、不下单。
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import akshare as ak
import numpy as np
import pandas as pd
from loguru import logger

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from three_piece_40_60 import combo, metrics_ret  # noqa: E402

A_NAV = ROOT / "logs" / "alloc_30_70_combo_nav_20261113.csv"
CB_NAV = ROOT / "logs" / "cb_live_alignment_snapdelay_nav.csv"
OUT = ROOT / "logs" / "stock_leg_index_ab_20261214.json"
MD = ROOT / "logs" / "stock_leg_index_ab_20261214.md"
START = "2019-01-01"
END = "2026-10-19"
Z975, Z80 = 1.959964, 0.841621
ETFS = {"510300": "sh510300", "510500": "sh510500", "512100": "sh512100"}


def etf_returns(sym: str) -> pd.DataFrame:
    d = ak.fund_etf_hist_sina(symbol=sym)
    d["date"] = pd.to_datetime(d["date"])
    d = d.sort_values("date").set_index("date")
    d["close"] = pd.to_numeric(d["close"], errors="coerce")
    d = d.dropna(subset=["close"])
    r = d["close"].pct_change()
    ma200 = d["close"].rolling(200).mean()
    pos = (d["close"] > ma200).shift(1).fillna(0).astype(float)
    rt = pos * r - 0.0005 * pos.diff().abs().fillna(0)

    # A3 同款五档：ratio=close/MA200-0.03；30/50/70/85/100%
    ratio = (d["close"] / ma200 - 0.03).shift(1)
    def tier(x):
        if pd.isna(x):
            return 0.0
        if x >= 1.05:
            return 1.00
        if x >= 1.02:
            return 0.85
        if x >= 0.98:
            return 0.70
        if x >= 0.95:
            return 0.50
        return 0.30
    pos_t = ratio.map(tier).astype(float)
    rt_t = pos_t * r - 0.0005 * pos_t.diff().abs().fillna(0)
    return pd.DataFrame({"bh": r, "timing": rt, "tiered": rt_t})


def paired(nav_a: pd.Series, nav_b: pd.Series) -> dict:
    ra = nav_a.pct_change().dropna()
    rb = nav_b.pct_change().dropna()
    x = pd.concat([ra.rename("a"), rb.rename("b")], axis=1, join="inner").dropna()
    ma = (1 + x["a"]).resample("ME").prod() - 1
    mb = (1 + x["b"]).resample("ME").prod() - 1
    d = (mb - ma).dropna()
    n = len(d)
    mean = float(d.mean())
    se = float(d.std(ddof=1) / np.sqrt(n))
    ann = mean * 12 * 100
    se_ann = se * 12 * 100
    return {"ann_delta_pp": round(ann, 3),
            "t": round(mean / se, 3) if se > 0 else None,
            "ci95_pp": [round(ann - Z975 * se_ann, 3),
                        round(ann + Z975 * se_ann, 3)],
            "mde80_pp": round((Z975 + Z80) * se_ann, 3),
            "n_months": int(n)}


def section(nav: pd.Series, lo: str, hi: str) -> dict:
    return metrics_ret(nav.loc[(nav.index >= lo) & (nav.index <= hi)].pct_change().fillna(0))


def main() -> int:
    a = pd.read_csv(A_NAV, index_col=0, parse_dates=True)["2x15_30_70"].dropna()
    a = a[(a.index >= START) & (a.index <= END)]
    m_a = metrics_ret(a.pct_change().fillna(0))
    assert abs(m_a["ann_pct"] - 10.61) < 0.1, m_a

    cb = pd.read_csv(CB_NAV, index_col=0, parse_dates=True)["B_par"].pct_change().dropna()
    legs_base = pd.concat([a.pct_change().rename("s"), cb.rename("cb")],
                          axis=1, join="inner").dropna()
    # use CB returns directly; stock leg replaced below
    ers = {k: etf_returns(v) for k, v in ETFS.items()}
    bh = pd.DataFrame({k: v["bh"] for k, v in ers.items()})
    tm = pd.DataFrame({k: v["timing"] for k, v in ers.items()})
    tt = pd.DataFrame({k: v["tiered"] for k, v in ers.items()})
    s_bh = bh.mean(axis=1)
    s_tm = tm.mean(axis=1)
    s_tt = tt.mean(axis=1)

    import three_piece_40_60 as tpc
    tpc.W_STOCK, tpc.W_CB = 0.30, 0.70

    out = {"as_of": "2026-10-19", "start": START, "end": END,
           "cost": "stock ETF 5bp/side on timing switches; CB leg unchanged",
           "note": "A=TOP30 A3; B=equal-weight 510300/510500/512100 BH; C=B+MA200",
           "arms": {}, "paired": {}}
    navs = {"A_top30": a}
    for label, sr in (("B_index_bh", s_bh), ("C_index_ma200", s_tm),
                      ("D_index_tier", s_tt)):
        legs = pd.concat([sr.rename("s"), cb.rename("cb")],
                         axis=1, join="inner").dropna()
        legs = legs[(legs.index >= START) & (legs.index <= END)]
        cnav, trig, dh = combo(legs, halt=(-0.15, 0.02))
        navs[label] = cnav
        out["arms"][label] = {**metrics_ret(cnav.pct_change().fillna(0)),
                              "triggers": trig, "days_halted": dh,
                              "n": len(legs)}

    # align all NAVs on common dates
    common = None
    for n in navs.values():
        common = n.index if common is None else common.intersection(n.index)
    common = common[(common >= START) & (common <= END)]
    navs = {k: v.reindex(common).ffill() for k, v in navs.items()}
    out["arms"]["A_top30"] = {**metrics_ret(navs["A_top30"].pct_change().fillna(0)),
                              "triggers": None, "days_halted": None,
                              "n": len(common)}

    for label in ("B_index_bh", "C_index_ma200", "D_index_tier"):
        out["paired"][f"{label}_minus_A"] = paired(navs["A_top30"], navs[label])
    for wname, (lo, hi) in (("full", (START, END)),
                            ("IS_2019_2022", (START, "2022-12-31")),
                            ("OOS_2023_2026", ("2023-01-01", END))):
        out.setdefault("windows", {})[wname] = {}
        for label, nav in navs.items():
            out["windows"][wname][label] = section(nav, lo, hi)

    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    lines = [
        "# 30/70 股票腿：TOP30 vs 宽基 ETF（2026-12-14）", "",
        "- 预登记：`logs/research_registration_stock_leg_index_20261214.md`；"
        f"{START}~{END}；5bp/边（ETF 腿）；CB 腿不变。",
        "- A=TOP30 A3；B=510300/510500/512100 等权买入持有；"
        "C=B+二值MA200；D=B+A3同款五档MA200（主对照）。", "",
        "## 全样本", "",
        "| 组合 | 年化 | Sharpe | 最大回撤 | 总收益 | 熔断/暂停日 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for label in ("A_top30", "B_index_bh", "C_index_ma200", "D_index_tier"):
        x = out["arms"][label]
        lines.append(f"| {label} | {x['ann_pct']}% | {x['sharpe']} | "
                     f"{x['dd_pct']}% | {x.get('total_pct','-')}% | "
                     f"{x.get('triggers','-')}/{x.get('days_halted','-')} |")
    lines += ["", "## 配对月频（vs A）", "",
              "| 组合 | 年化差 | t | 95%CI | MDE80 | 月数 |",
              "|---|---:|---:|---|---:|---:|"]
    for k, x in out["paired"].items():
        lines.append(f"| {k} | {x['ann_delta_pp']}pp | {x['t']} | "
                     f"{x['ci95_pp']} | {x['mde80_pp']}pp | {x['n_months']} |")
    lines += ["", "## 分段", "",
              "| 窗口 | 组合 | 年化 | Sharpe | 最大回撤 |",
              "|---|---|---:|---:|---:|"]
    for w, arms in out["windows"].items():
        for label, x in arms.items():
            lines.append(f"| {w} | {label} | {x['ann_pct']}% | {x['sharpe']} | "
                         f"{x['dd_pct']}% |")
    lines += ["", "## 判读（按预登记）", "",
              "- 主对照 D（同款五档）需全样本年化>A、Sharpe≥A−0.05、"
              "DD不差于−15%、OOS>A，且配对 MDE/CI 过线；否则 FAIL。",
              "- B/C 只作描述；不选单只 ETF、不调 MA200、不改 30/70；"
              "累计约 99 次检验；不部署。"]
    MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info(f"A {out['arms']['A_top30']}")
    logger.info(f"B {out['arms']['B_index_bh']} C {out['arms']['C_index_ma200']} "
                f"D {out['arms']['D_index_tier']}")
    logger.info(f"paired {out['paired']}")
    logger.info(f"-> {OUT}\n-> {MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
