#!/usr/bin/env python3
# coding: utf-8
"""09:03/隔夜多特征 → 上证当日 gap 概率模型（2026-12-18 预登记）。

预登记：logs/research_registration_gap_multifeature_20261218.md
只读研究；不接策略、不下单。特征仅用 A 股开盘前可得数据：
- A50 09:00/前收（沿用 a50_gap_study_20261126.csv 历史 + futures_foreign_hist 增量）
- 上一已收盘美股交易日的 SOX/纳指/标普/SPY 收益
- FXI/KWEB/ASHR 对 SPY 的 β_252 残差
模型：L2 逻辑回归（C=1.0），IS 2016-11-30..2020-12-31，OOS 2021-01-01..as_of。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import akshare as ak
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from data.storage import load_daily  # noqa: E402

OLD_A50 = ROOT / "logs" / "a50_gap_study_20261126.csv"
OFFSHORE = ROOT / "logs" / "offshore_etf_cache.parquet"
OUT_JSON = ROOT / "logs" / "gap_multifeature_20261218.json"
OUT_MD = ROOT / "logs" / "gap_multifeature_20261218.md"
DEPLOY_JSON = ROOT / "config" / "gap_model_20261218.json"
FEATURES_ALL = ["a50_ret", "sox", "ndx", "spy",
                "fxi_resid", "kweb_resid", "ashr_resid"]
FEATURE_SETS = {
    "full": FEATURES_ALL,
    "a50_only": ["a50_ret"],
    "sox_only": ["sox"],
    "us_only": ["sox", "ndx", "spy", "fxi_resid", "kweb_resid", "ashr_resid"],
}
IS_END = "2020-12-31"
OOS_START = "2021-01-01"


def _sh(as_of: str) -> pd.DataFrame:
    d = load_daily("SH000001", "2016-01-01", as_of)
    d["date"] = pd.to_datetime(d["date"])
    d = d.sort_values("date").drop_duplicates("date").set_index("date")
    for c in ("open", "close"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d["gap"] = d["open"] / d["close"].shift(1) - 1
    return d


def _a50_ret(sh_index: pd.DatetimeIndex, as_of: str) -> pd.Series:
    old = pd.read_csv(OLD_A50, parse_dates=["date"]).set_index("date")["a50_ret"]
    a = ak.futures_foreign_hist(symbol="CHA50CFD")
    a["date"] = pd.to_datetime(a["date"])
    a = a.sort_values("date").drop_duplicates("date")
    a = a[a["date"] <= pd.Timestamp(as_of)].set_index("date")
    a["open"] = pd.to_numeric(a["open"], errors="coerce")
    a["close"] = pd.to_numeric(a["close"], errors="coerce")
    ao = a["open"].reindex(sh_index, method="ffill")
    ac = a["close"].reindex(sh_index, method="ffill")
    new = ao / ac.shift(1) - 1
    after = old.index.max()
    ext = new[new.index > after]
    return pd.concat([old, ext]).sort_index()


def _us_features(sh_index: pd.DatetimeIndex, as_of: str) -> pd.DataFrame:
    out = {}
    for sym, name in ((".SOX", "sox"), (".IXIC", "ndx"), (".INX", "spx")):
        d = ak.index_us_stock_sina(symbol=sym)
        d["date"] = pd.to_datetime(d["date"])
        d = d.sort_values("date").drop_duplicates("date").set_index("date")
        d = d[d.index <= pd.Timestamp(as_of)]
        out[name] = pd.to_numeric(d["close"], errors="coerce").pct_change(fill_method=None)
    c = pd.read_parquet(OFFSHORE)
    c.index = pd.to_datetime(c.index)
    c = c[c.index <= pd.Timestamp(as_of)]
    r = c.pct_change(fill_method=None)
    spy = r["SPY"]
    for sym in ("FXI", "KWEB", "ASHR"):
        cov = r[sym].rolling(252, min_periods=120).cov(spy)
        var = spy.rolling(252, min_periods=120).var()
        beta = cov / var
        out[f"{sym.lower()}_resid"] = r[sym] - beta * spy
    out["spy"] = spy
    us = pd.DataFrame(out)
    us.index.name = "us_date"
    return us.reset_index()


def build_panel(as_of: str) -> pd.DataFrame:
    sh = _sh(as_of)
    a50 = _a50_ret(sh.index, as_of)
    us = _us_features(sh.index, as_of)
    left = sh.reset_index()[["date", "gap"]].rename(columns={"date": "am_date"})
    left["am_date"] = pd.to_datetime(left["am_date"])
    us["us_date"] = pd.to_datetime(us["us_date"])
    # 只取严格早于 A 股日期的最近美股交易日（美股收盘在北京时间次日凌晨）
    m = pd.merge_asof(
        left.sort_values("am_date"),
        us.sort_values("us_date"),
        left_on="am_date", right_on="us_date",
        direction="backward", allow_exact_matches=False,
    )
    m["a50_ret"] = a50.reindex(pd.to_datetime(m["am_date"])).values
    m = m.dropna(subset=FEATURES_ALL + ["gap"]).copy()
    m["gap_up"] = (m["gap"] > 0).astype(int)
    m = m[(m["am_date"] <= pd.Timestamp(as_of))]
    return m.sort_values("am_date").reset_index(drop=True)


def _fit_predict(train: pd.DataFrame, test: pd.DataFrame, feats: list[str]):
    x = train[feats].to_numpy(float)
    mu = x.mean(axis=0)
    sd = x.std(axis=0)
    sd[sd == 0] = 1.0
    clf = LogisticRegression(C=1.0, solver="lbfgs", max_iter=2000)
    clf.fit((x - mu) / sd, train["gap_up"].to_numpy(int))
    xt = test[feats].to_numpy(float)
    p = clf.predict_proba((xt - mu) / sd)[:, 1]
    return p, clf, mu, sd


def _score(y, p) -> dict:
    y = np.asarray(y, float)
    p = np.asarray(p, float)
    brier = float(np.mean((p - y) ** 2))
    pc = np.clip(p, 1e-6, 1 - 1e-6)
    ll = float(-np.mean(y * np.log(pc) + (1 - y) * np.log(1 - pc)))
    hit = float(np.mean((p > 0.5) == (y > 0.5)))
    return {"n": int(len(y)), "brier": round(brier, 4),
            "logloss": round(ll, 4), "hit_rate": round(hit, 4),
            "base_rate": round(float(y.mean()), 4)}


def _diff_stats(y, p, base):
    diff = (np.asarray(p) - np.asarray(y)) ** 2 - (np.asarray(base) - np.asarray(y)) ** 2
    n = len(diff)
    se = float(np.std(diff, ddof=1) / np.sqrt(n)) if n > 1 else float("nan")
    mean = float(np.mean(diff))
    return {"n": int(n), "mean_brier_diff": round(mean, 4),
            "se": round(se, 4) if np.isfinite(se) else None,
            "ci95": [round(mean - 1.96 * se, 4), round(mean + 1.96 * se, 4)]
            if np.isfinite(se) else None,
            "mde80": round(2.802 * se, 4) if np.isfinite(se) else None}


def _cal(y, p) -> list[dict]:
    bins = [0.0, 0.4, 0.45, 0.5, 0.55, 0.6, 1.01]
    labs = ["<.40", ".40-.45", ".45-.50", ".50-.55", ".55-.60", ">=.60"]
    out = []
    s = pd.Series(np.asarray(p))
    yv = pd.Series(np.asarray(y))
    cut = pd.cut(s, bins=bins, labels=labs, right=False, include_lowest=True)
    for lab in labs:
        m = cut == lab
        if not m.any():
            out.append({"bin": lab, "n": 0, "mean_p": None, "observed": None})
        else:
            out.append({"bin": lab, "n": int(m.sum()),
                        "mean_p": round(float(s[m].mean()), 4),
                        "observed": round(float(yv[m].mean()), 4)})
    return out


def evaluate(panel: pd.DataFrame) -> dict:
    is_df = panel[panel["am_date"] <= pd.Timestamp(IS_END)].copy()
    oos_df = panel[panel["am_date"] >= pd.Timestamp(OOS_START)].copy()
    res = {
        "n": int(len(panel)),
        "period": [str(panel["am_date"].min().date()), str(panel["am_date"].max().date())],
        "is_n": int(len(is_df)), "oos_n": int(len(oos_df)),
        "is_period": [str(is_df["am_date"].min().date()), str(is_df["am_date"].max().date())],
        "oos_period": [str(oos_df["am_date"].min().date()), str(oos_df["am_date"].max().date())],
        "oos_base_rate": round(float(oos_df["gap_up"].mean()), 4),
        "models": {},
    }
    y_oos = oos_df["gap_up"].to_numpy(float)
    p_const = np.full(len(oos_df), float(is_df["gap_up"].mean()))
    p_coin = np.full(len(oos_df), 0.5)
    res["baselines_oos"] = {
        "coin_0.5": _score(y_oos, p_coin),
        "const_is_base": _score(y_oos, p_const),
    }
    for name, feats in FEATURE_SETS.items():
        p, clf, mu, sd = _fit_predict(is_df, oos_df, feats)
        # 按月滚动重拟合 OOS：训练集只含目标日前已实现的数据
        roll = []
        for dt in sorted(oos_df["am_date"].unique()):
            tr = panel[panel["am_date"] < pd.Timestamp(dt)]
            te = oos_df[oos_df["am_date"] == pd.Timestamp(dt)]
            if len(tr) < 250 or te.empty:
                continue
            pp, _, _, _ = _fit_predict(tr, te, feats)
            roll.append(pd.DataFrame({"dt": te["am_date"].values,
                                      "y": te["gap_up"].values,
                                      "p": pp}))
        if roll:
            rr = pd.concat(roll, ignore_index=True)
            roll_score = _score(rr["y"], rr["p"])
        else:
            roll_score = {"n": 0}
        res["models"][name] = {
            "features": feats,
            "fixed_oos": _score(y_oos, p),
            "rolling_oos": roll_score,
            "diff_vs_coin": _diff_stats(y_oos, p, p_coin),
            "diff_vs_const": _diff_stats(y_oos, p, p_const),
            "calibration_fixed_oos": _cal(y_oos, p),
            "coef_standardized": [round(float(c), 4) for c in clf.coef_[0]],
            "intercept": round(float(clf.intercept_[0]), 4),
        }
        if name == "full":
            res["deploy_model"] = {
                "features": feats,
                "mu": [round(float(x), 10) for x in mu],
                "sd": [round(float(x), 10) for x in sd],
                "coef": [round(float(c), 10) for c in clf.coef_[0]],
                "intercept": round(float(clf.intercept_[0]), 10),
                "fit_period": [str(is_df["am_date"].min().date()),
                               str(is_df["am_date"].max().date())],
                "fit_n": int(len(is_df)),
            }
    full = res["models"]["full"]
    c = res["baselines_oos"]["coin_0.5"]
    b = res["baselines_oos"]["const_is_base"]
    # 判据: OOS n>=200, Brier<0.25 且优于公平对照 >1SE(日差), 命中>基准+1SE
    hit_se = float(np.sqrt(max(b["hit_rate"] * (1 - b["hit_rate"]), 1e-9) / len(y_oos)))
    gate = (
        len(y_oos) >= 200
        and full["fixed_oos"]["brier"] < 0.25
        and (full["fixed_oos"]["brier"] < c["brier"])
        and full["diff_vs_coin"]["mean_brier_diff"] < -full["diff_vs_coin"]["se"]
        and full["fixed_oos"]["hit_rate"] > b["hit_rate"] + hit_se
    )
    res["gate"] = {
        "oos_n": int(len(y_oos)), "hit_se": round(hit_se, 4),
        "brier_lt_025": full["fixed_oos"]["brier"] < 0.25,
        "brier_better_coin_1se": full["diff_vs_coin"]["mean_brier_diff"] < -full["diff_vs_coin"]["se"],
        "hit_gt_base_1se": full["fixed_oos"]["hit_rate"] > b["hit_rate"] + hit_se,
        "pass": bool(gate),
        "verdict": ("PASS_DEPLOY_CANDIDATE" if gate else "FAIL_KEEP_NO_EDGE"),
    }
    return res


def _md(out: dict) -> str:
    g = out["gate"]
    lines = ["# 09:03/隔夜多特征 gap 模型（2026-12-18）", "",
             f"- 预登记：`logs/research_registration_gap_multifeature_20261218.md`；as_of={out['as_of']}",
             f"- 样本：n={out['n']}（IS {out['is_period'][0]}~{out['is_period'][1]} n={out['is_n']}；"
             f"OOS {out['oos_period'][0]}~{out['oos_period'][1]} n={out['oos_n']}）。",
             f"- OOS 上涨率：{out['oos_base_rate']:.1%}；判据：**{g['verdict']}**", "",
             "| 模型 | fixed OOS Brier | LogLoss | 命中 | 基准上涨率 | Brier vs coin (diff, t) | rolling OOS Brier |",
             "|---|---:|---:|---:|---:|---|---:|"]
    for name, m in out["models"].items():
        f = m["fixed_oos"]; d = m["diff_vs_coin"]
        t = (d["mean_brier_diff"] / d["se"]) if d.get("se") else None
        lines.append(f"| {name} | {f['brier']} | {f['logloss']} | {f['hit_rate']:.1%} | "
                     f"{f['base_rate']:.1%} | {d['mean_brier_diff']:+.4f}, t={t:.2f} | "
                     f"{m['rolling_oos'].get('brier')} |")
    bc = out["baselines_oos"]["const_is_base"]
    lines += ["", f"- coin 0.5：Brier 0.25 / 命中 50%；IS 常值基准：Brier {bc['brier']} / 命中 {bc['hit_rate']:.1%}",
              f"- full 模型固定 OOS：{out['models']['full']['fixed_oos']}",
              f"- full 模型判据明细：{json.dumps(g, ensure_ascii=False)}",
              "", "> 只用开盘前特征；不接策略、不下单。未过闸门则维持 gap 基准率 NO_EDGE。", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default=date.today().isoformat())
    ap.add_argument("--out", default=str(OUT_JSON))
    ap.add_argument("--md", default=str(OUT_MD))
    a = ap.parse_args()
    panel = build_panel(a.as_of)
    out = evaluate(panel)
    out["as_of"] = a.as_of
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                           encoding="utf-8")
    Path(a.md).write_text(_md(out), encoding="utf-8")
    if "deploy_model" in out:
        DEPLOY_JSON.write_text(json.dumps(out["deploy_model"], ensure_ascii=False, indent=1) + "\n",
                               encoding="utf-8")
    print(json.dumps({"n": out["n"], "gate": out["gate"],
                      "full": out["models"]["full"]["fixed_oos"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
