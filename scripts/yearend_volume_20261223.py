#!/usr/bin/env python3
# coding: utf-8
"""年底量能影响（2026-12-23；二次描述性分析，预登记见
logs/research_registration_yearend_volume_20261223.md）。只读研究。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from data.storage import load_daily  # noqa: E402

OUT_JSON = ROOT / "logs" / "yearend_volume_20261223.json"
OUT_MD = ROOT / "logs" / "yearend_volume_20261223.md"


def stats(x):
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    if not len(x):
        return {"n": 0}
    m, sd = float(x.mean()), float(x.std(ddof=1)) if len(x) > 1 else float("nan")
    t = m / (sd / np.sqrt(len(x))) if len(x) > 1 and sd > 0 else None
    return {"n": int(len(x)), "mean_pct": round(m * 100, 2),
            "median_pct": round(float(np.median(x)) * 100, 2),
            "win_rate": round(float((x > 0).mean()) * 100, 1),
            "std_pct": round(sd * 100, 2) if np.isfinite(sd) else None,
            "t": round(float(t), 2) if t is not None else None,
            "mde80_pct": round(2.802 * sd / np.sqrt(len(x)) * 100, 2) if np.isfinite(sd) else None}


def load_sh(as_of: str) -> pd.DataFrame:
    d = load_daily("SH000001", "1990-01-01", as_of)
    d["date"] = pd.to_datetime(d["date"])
    d = d.sort_values("date").drop_duplicates("date").set_index("date")
    for c in ("open", "high", "low", "close", "volume"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    return d.dropna(subset=["close", "volume"])


def window_rows(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for y in range(1991, 2026):
        yd = d[d.index.year == y]
        if len(yd) < 40:
            continue
        w = yd.tail(10)
        prior20 = yd.iloc[-30:-10]
        prior60 = yd.iloc[-70:-10]
        p0 = yd.index.get_loc(w.index[0])
        if p0 < 1:
            continue
        prev_close = float(yd["close"].iloc[p0 - 1])
        ret = float(yd["close"].iloc[-1] / prev_close - 1)
        vol_w = float(w["volume"].mean())
        vol_p = float(prior20["volume"].mean())
        pre10 = float(yd.iloc[-20:-10]["volume"].mean())
        rng = float((w["high"] / w["low"] - 1).mean())
        rows.append({
            "year": y, "ye10": ret,
            "vol_ratio_window": vol_w / vol_p if vol_p > 0 else np.nan,
            "vol_vs60": vol_w / float(prior60["volume"].mean()) if len(prior60) and prior60["volume"].mean() > 0 else np.nan,
            "vol_ratio_pre": pre10 / vol_p if vol_p > 0 else np.nan,
            "range_ye10": rng,
        })
    return pd.DataFrame(rows)


def current(d: pd.DataFrame) -> dict:
    yd = d[d.index.year == 2026]
    if len(yd) < 30:
        return {}
    w = yd.tail(10)
    p20 = yd.iloc[-30:-10]
    p60 = yd.iloc[-70:-10]
    return {
        "as_of_bar": str(yd.index[-1].date()),
        "last10_mean_vol_bn": round(float(w["volume"].mean()) / 1e9, 2),
        "prior20_mean_vol_bn": round(float(p20["volume"].mean()) / 1e9, 2),
        "vol_ratio_window": round(float(w["volume"].mean() / p20["volume"].mean()), 3),
        "vol_vs60": round(float(w["volume"].mean() / p60["volume"].mean()), 3) if len(p60) else None,
        "latest_daily_vol_bn": round(float(yd["volume"].iloc[-1]) / 1e9, 2),
        "recent12_vol_bn": [round(float(x) / 1e9, 1) for x in yd.tail(12)["volume"]],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default="2026-12-22")
    a = ap.parse_args()
    d = load_sh(a.as_of)
    z = window_rows(d)
    out = {"as_of": a.as_of, "n_years": int(len(z)),
           "registration": "logs/research_registration_yearend_volume_20261223.md"}
    out["distribution"] = {
        "vol_ratio_window_mean": round(float(z["vol_ratio_window"].mean()), 3),
        "vol_ratio_window_median": round(float(z["vol_ratio_window"].median()), 3),
        "pct_shrink": round(float((z["vol_ratio_window"] < 1).mean()) * 100, 1),
    }
    out["correlations"] = {}
    for c in ("vol_ratio_window", "vol_vs60", "vol_ratio_pre"):
        m = z[c].notna()
        out["correlations"][c] = {
            "n": int(m.sum()),
            "pearson_ret": round(float(z.loc[m, c].corr(z.loc[m, "ye10"])), 3),
            "spearman_ret": round(float(z.loc[m, c].corr(z.loc[m, "ye10"], method="spearman")), 3),
            "pearson_range": round(float(z.loc[m, c].corr(z.loc[m, "range_ye10"])), 3),
        }
    out["groups"] = {
        "shrink": {**stats(z.loc[z["vol_ratio_window"] < 1, "ye10"]),
                   "n": int((z["vol_ratio_window"] < 1).sum())},
        "expand": {**stats(z.loc[z["vol_ratio_window"] >= 1, "ye10"]),
                   "n": int((z["vol_ratio_window"] >= 1).sum())},
    }
    med = float(z["vol_ratio_window"].median())
    out["groups"]["low_half"] = stats(z.loc[z["vol_ratio_window"] < med, "ye10"])
    out["groups"]["high_half"] = stats(z.loc[z["vol_ratio_window"] >= med, "ye10"])
    out["yearly"] = z.to_dict(orient="records")
    out["current_2026"] = current(d)
    Path(OUT_JSON).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    lines = ["# 年底量能影响（2026-12-23）", "",
             f"- 预登记：`{out['registration']}`；as_of={a.as_of}；n_years={out['n_years']}",
             f"- 年末10日/前20日量比：均值 {out['distribution']['vol_ratio_window_mean']}，"
             f"中位 {out['distribution']['vol_ratio_window_median']}，缩量年份占比 {out['distribution']['pct_shrink']}%",
             f"- 相关性：{json.dumps(out['correlations'], ensure_ascii=False)}",
             f"- 缩量 vs 放量：{json.dumps(out['groups'], ensure_ascii=False)}",
             f"- 当前 2026（截至 {out['current_2026'].get('as_of_bar')}）：{json.dumps(out['current_2026'], ensure_ascii=False)}",
             "", "> 量价同周期相关，不能推断因果；年度样本小，仅作背景，不接策略。", ""]
    Path(OUT_MD).write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"out": str(OUT_JSON), "dist": out["distribution"],
                      "groups": out["groups"], "current": out["current_2026"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
