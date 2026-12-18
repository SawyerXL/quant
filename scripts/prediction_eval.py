#!/usr/bin/env python3
# coding: utf-8
"""每日预测评估框架（2026-11-14，研究基础设施；不接策略）。

目标：把“预测准不准”从单一命中率升级为可检验的技能评估：
- 去重口径与 prediction_ledger.score 一致；
- 基准：0.5、常值基准率、扩展窗口基准率、MA200条件基准率、always-up；
- 指标：Brier / Brier skill / log loss / 命中 / 校准分箱；
- 不确定性：按市场日聚类的 SE/MDE + 5日块 bootstrap CI；
- 分期：按市场日中位数切 early/late（不是独立 OOS，只作稳定性）；
- 状态事件：state_forecast_ledger 的 abs_ret 事件单独评估。

本脚本只读台账/指数，不登记预测、不改策略、不下单。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from loguru import logger

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from prediction_ledger import (
    CALIB_MIN_N, LEDGER, _index_series, adaptive_shrinkage, base_rate, leg_stats,
)  # noqa: E402

STATE_LEDGER = ROOT / "logs" / "state_forecast_ledger.csv"
OUT = ROOT / "logs" / "prediction_eval_20261114.json"
MD = ROOT / "logs" / "prediction_eval_20261114.md"


def load_direction(path: Path = LEDGER) -> pd.DataFrame:
    df = pd.read_csv(path)
    for c in ("p_up", "outcome_up", "p_gap_up", "outcome_gap_up",
              "p_intra_up", "outcome_intra_up", "outcome_csi800_up"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    d = df[(df["valid"] == "ok") & df["outcome_up"].notna()].copy()
    d["registered_at"] = pd.to_datetime(d["registered_at"])
    d = (d.sort_values("registered_at")
           .drop_duplicates(["market_date", "horizon_d"], keep="last"))
    d["market_date"] = pd.to_datetime(d["market_date"])
    d["y"] = d["outcome_up"].astype(int)
    d["p"] = d["p_up"].astype(float)
    return d.sort_values(["market_date", "horizon_d"]).reset_index(drop=True)


def _score(y: pd.Series, p: pd.Series) -> dict:
    y = y.astype(float); p = p.astype(float)
    brier = float(((p - y) ** 2).mean())
    pc = p.clip(1e-6, 1 - 1e-6)
    logloss = float(-(y * np.log(pc) + (1 - y) * np.log(1 - pc)).mean())
    hit = float(((p > 0.5).astype(int) == y).mean())
    return {"n": int(len(y)), "brier": round(brier, 4),
            "logloss": round(logloss, 4), "hit_rate": round(hit, 4),
            "base_rate": round(float(y.mean()), 4)}


def expanding_base(d: pd.DataFrame) -> pd.Series:
    """按 horizon 分组，p=此前已结算样本的 Laplace 平滑上涨率。

    首样本 0.5；之后 (up+1)/(n+2)，避免小样本 0/1 概率把 logloss
    推到无穷。严格只用该行之前的 outcome。
    """
    out = pd.Series(0.5, index=d.index, dtype=float)
    for h, g in d.groupby("horizon_d"):
        ys = []
        for i, r in g.sort_values("market_date").iterrows():
            out.loc[i] = (float(np.sum(ys)) + 1.0) / (len(ys) + 2.0)
            ys.append(float(r["y"]))
    return out


def ma200_base(d: pd.DataFrame, s: pd.Series) -> pd.Series:
    """T-1 之前、MA200同侧的 h 日上涨率；严格只用预测时可见数据。"""
    out = pd.Series(0.5, index=d.index, dtype=float)
    for i, r in d.iterrows():
        t = pd.Timestamp(r["market_date"])
        prev = s.index[s.index < t]
        if len(prev) == 0:
            continue
        prev = prev[-1]
        hist = s.loc[:prev]
        if len(hist) < 200:
            continue
        ma200 = hist.rolling(200).mean()
        dist = hist / ma200 - 1
        below = bool(dist.iloc[-1] < 0)
        p, n = base_rate(hist, dist, int(r["horizon_d"]), below)
        if p is not None:
            out.loc[i] = float(p)
    return out


def adaptive_shrink_wf(d: pd.DataFrame) -> pd.Series:
    """Walk-forward 自适应收缩基线：只用此前已结算样本选择 λ。

    与普通 expanding_base 不同，这里收缩的是模型自己的 p_up；样本不足
    CALIB_MIN_N 时保留原 p。无前视。
    """
    out = pd.Series(np.nan, index=d.index, dtype=float)
    for _h, g in d.groupby("horizon_d"):
        g = g.sort_values("market_date")
        ps, ys = [], []
        for i, r in g.iterrows():
            if len(ps) >= CALIB_MIN_N:
                lam = adaptive_shrinkage(ps, ys)["shrink"]
                out.loc[i] = 0.5 + (1.0 - lam) * (float(r["p"]) - 0.5)
            else:
                out.loc[i] = float(r["p"])
            ps.append(float(r["p"]))
            ys.append(float(r["y"]))
    return out


def calibration_table(y: pd.Series, p: pd.Series) -> list[dict]:
    bins = [0.0, 0.45, 0.50, 0.55, 0.60, 1.01]
    labels = ["<.45", ".45-.50", ".50-.55", ".55-.60", ">=.60"]
    cut = pd.cut(p, bins=bins, labels=labels, right=False, include_lowest=True)
    rows = []
    for lab in labels:
        mask = cut == lab
        n = int(mask.sum())
        if n == 0:
            rows.append({"bin": lab, "n": 0, "mean_p": None,
                         "observed": None, "gap": None})
            continue
        mp = float(p[mask].mean()); ob = float(y[mask].mean())
        rows.append({"bin": lab, "n": n, "mean_p": round(mp, 4),
                     "observed": round(ob, 4), "gap": round(mp - ob, 4)})
    return rows


def _cluster_diff(y: pd.Series, p_model: pd.Series, p_base: pd.Series,
                  dates: pd.Series) -> dict:
    diff = (p_model - y) ** 2 - (p_base - y) ** 2
    g = pd.DataFrame({"date": dates.values, "diff": diff.values}).groupby("date")["diff"].mean()
    n = len(g)
    if n < 2:
        return {"n_dates": int(n), "mean_brier_diff": round(float(diff.mean()), 4)}
    se = float(g.std(ddof=1) / np.sqrt(n))
    mean = float(g.mean())
    return {"n_dates": int(n),
            "mean_brier_diff": round(mean, 4),
            "se": round(se, 4),
            "ci95": [round(mean - 1.96 * se, 4), round(mean + 1.96 * se, 4)],
            "mde80": round(2.802 * se, 4)}


def block_bootstrap(y: pd.Series, p_model: pd.Series, p_base: pd.Series,
                    dates: pd.Series, block: int = 5,
                    n_boot: int = 2000, seed: int = 42) -> dict:
    rng = np.random.default_rng(seed)
    df = pd.DataFrame({"date": dates.values, "y": y.values,
                       "m": p_model.values, "b": p_base.values})
    uniq = sorted(df["date"].unique())
    by_date = {d: g for d, g in df.groupby("date")}
    n_dates = len(uniq)
    if n_dates < 2:
        return {"n_dates": n_dates, "note": "insufficient dates"}
    vals = []
    for _ in range(n_boot):
        picked = []
        while len(picked) < n_dates:
            start = int(rng.integers(0, n_dates))
            picked.extend(uniq[start:start + block])
        picked = picked[:n_dates]
        x = pd.concat([by_date[d] for d in picked], ignore_index=True)
        diff = float((((x["m"] - x["y"]) ** 2) - ((x["b"] - x["y"]) ** 2)).mean())
        vals.append(diff)
    a = np.array(vals)
    return {"n_dates": n_dates, "block": block, "n_boot": n_boot,
            "mean_brier_diff": round(float(a.mean()), 4),
            "ci95": [round(float(np.percentile(a, 2.5)), 4),
                     round(float(np.percentile(a, 97.5)), 4)],
            "mde80": round(float(2.802 * a.std(ddof=1)), 4)}


def eval_direction(d: pd.DataFrame, s: pd.Series) -> dict:
    baselines = {
        "coin_0.5": pd.Series(0.5, index=d.index),
        "const_base": pd.Series(float(d["y"].mean()), index=d.index),
        "expanding_base": expanding_base(d),
        "adaptive_shrink_wf": adaptive_shrink_wf(d),
        "ma200_base": ma200_base(d, s),
        "always_up": pd.Series(1.0, index=d.index),
    }
    model = _score(d["y"], d["p"])
    base_scores = {k: _score(d["y"], v) for k, v in baselines.items()}
    best_name = min(base_scores, key=lambda k: base_scores[k]["brier"])
    best_brier = base_scores[best_name]["brier"]
    fair_names = ("coin_0.5", "expanding_base", "adaptive_shrink_wf", "ma200_base")
    best_fair_name = min(fair_names, key=lambda k: base_scores[k]["brier"])
    best_fair_brier = base_scores[best_fair_name]["brier"]
    model["brier_skill_vs_const"] = round(
        1 - model["brier"] / base_scores["const_base"]["brier"], 4)
    model["brier_skill_vs_best_baseline"] = round(
        1 - model["brier"] / best_brier, 4)
    model["brier_skill_vs_best_fair"] = round(
        1 - model["brier"] / best_fair_brier, 4)
    model["best_baseline"] = best_name
    model["best_fair_baseline"] = best_fair_name
    model["status"] = ("NO_SKILL" if model["brier"] >= best_fair_brier
                       else "PROMISING_NOT_STRATEGY_READY")

    # 分期：按市场日中位数，两半各算模型/最佳基准
    dates = sorted(d["market_date"].unique())
    mid = dates[len(dates) // 2]
    periods = {}
    for lab, mask in (("early", d["market_date"] < mid),
                      ("late", d["market_date"] >= mid)):
        x = d[mask]
        if len(x) < 2:
            continue
        b = baselines[best_fair_name][mask]
        periods[lab] = {"model": _score(x["y"], x["p"]),
                        "best_baseline": _score(x["y"], b),
                        "dates": [str(x.market_date.min().date()),
                                  str(x.market_date.max().date())]}

    # 按 horizon 拆
    by_h = {}
    for h, x in d.groupby("horizon_d"):
        b = baselines[best_fair_name][x.index]
        by_h[str(h)] = {"model": _score(x["y"], x["p"]),
                        "best_baseline": _score(x["y"], b)}

    legs = {
        "close": leg_stats(d, "p_up", "outcome_up"),
        "gap": leg_stats(d, "p_gap_up", "outcome_gap_up"),
        "intra": leg_stats(d, "p_intra_up", "outcome_intra_up"),
    }
    return {
        "n_targets": int(len(d)),
        "n_unique_dates": int(d["market_date"].nunique()),
        "period": [str(d.market_date.min().date()), str(d.market_date.max().date())],
        "model": model,
        "baselines": base_scores,
        "by_horizon": by_h,
        "periods": periods,
        "legs": legs,
        "sample_gate": {
            "required": 60,
            "close_n": legs["close"].get("n", 0),
            "passed": bool(legs["close"].get("skill_claim_allowed")),
        },
        "calibration": calibration_table(d["y"], d["p"]),
        "cluster_diff_vs_best_fair": _cluster_diff(
            d["y"], d["p"], baselines[best_fair_name], d["market_date"]),
        "bootstrap_diff_vs_best_fair": block_bootstrap(
            d["y"], d["p"], baselines[best_fair_name], d["market_date"]),
    }


def eval_state(path: Path = STATE_LEDGER) -> dict:
    df = pd.read_csv(path)
    df["p_event"] = pd.to_numeric(df["p_event"], errors="coerce")
    df["outcome_event"] = pd.to_numeric(df["outcome_event"], errors="coerce")
    d = df[(df["valid"] == "ok") & df["outcome_event"].notna()].copy()
    out = {"n_rows": int(len(d)), "by_event": {}}
    for ev, x in d.groupby("event"):
        model = _score(x["outcome_event"], x["p_event"])
        b = _score(x["outcome_event"], x["base_rate"].astype(float))
        model["base_brier"] = b["brier"]
        model["brier_skill_vs_base"] = round(1 - model["brier"] / b["brier"], 4) if b["brier"] else None
        model["mean_p"] = round(float(x["p_event"].mean()), 4)
        model["event_rate"] = round(float(x["outcome_event"].mean()), 4)
        model["status"] = ("NO_SKILL" if model["brier"] >= b["brier"]
                           else "PROMISING_NOT_STRATEGY_READY")
        out["by_event"][ev] = model
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default=str(LEDGER))
    ap.add_argument("--state-ledger", default=str(STATE_LEDGER))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--md", default=str(MD))
    args = ap.parse_args()
    s = _index_series()
    d = load_direction(Path(args.ledger))
    out = {"as_of": date.today().isoformat(),
           "ledger": str(args.ledger),
           "method": "dedupe (market_date,horizon_d) keep last registered_at; valid=ok only",
           "direction": eval_direction(d, s) if len(d) else {"n_targets": 0},
           "state_forecast": eval_state(Path(args.state_ledger))}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                              encoding="utf-8")

    lines = [f"# 每日预测评估框架结果（{date.today().isoformat()}）", "",
             f"- 台账：`{args.ledger}`；只读，不接策略",
             f"- 方向样本：{out['direction'].get('n_targets', 0)} 个目标 / "
             f"{out['direction'].get('n_unique_dates', 0)} 个市场日", ""]
    if out["direction"].get("n_targets"):
        m = out["direction"]["model"]
        lines += ["## 方向预测", "",
                  "| 口径 | Brier | LogLoss | 命中率 | 基准上涨率 |",
                  "|---|---:|---:|---:|---:|"]
        lines.append(f"| 模型 | {m['brier']} | {m['logloss']} | {m['hit_rate']:.1%} | {m['base_rate']:.1%} |")
        for name, b in out["direction"]["baselines"].items():
            lines.append(f"| {name} | {b['brier']} | {b['logloss']} | {b['hit_rate']:.1%} | {b['base_rate']:.1%} |")
        lines += ["", f"- 最佳基准（含诊断）：**{m['best_baseline']}**（Brier {out['direction']['baselines'][m['best_baseline']]['brier']}）",
                  f"- 最佳公平基准（coin/扩展/自适应收缩/MA200）：**{m['best_fair_baseline']}**（Brier {out['direction']['baselines'][m['best_fair_baseline']]['brier']}）",
                  f"- 模型 Brier skill vs 最佳公平基准：**{m['brier_skill_vs_best_fair']:+.3f}**",
                  f"- 状态：**{m['status']}**",
                  f"- 聚类差（模型−最佳公平基准）：{out['direction']['cluster_diff_vs_best_fair']}",
                  f"- 5日块 bootstrap：{out['direction']['bootstrap_diff_vs_best_fair']}", ""]
        sg = out["direction"].get("sample_gate", {})
        lines += ["### 三腿拆分（close / gap / intraday）", "",
                  "| 腿 | n | 基准率 | Brier | 硬币 | 命中 | 技能 vs 硬币 | 状态 |",
                  "|---|---:|---:|---:|---:|---:|---:|---|"]
        for name, x in out["direction"].get("legs", {}).items():
            if not x.get("n"):
                lines.append(f"| {name} | 0 | - | - | - | - | - | {x.get('status','NO_DATA')} |")
                continue
            lines.append(f"| {name} | {x['n']} | {x['base_rate']:.1%} | {x['brier']} | "
                         f"{x['brier_5050']} | {x['hit_rate']:.1%} | "
                         f"{x['brier_improve_vs_coin']:+.4f} | {x['status']} |")
        lines += ["", f"- 样本门槛：n≥{sg.get('required', 60)} 且 Brier 优于基线 >1×SE；"
                  f"close n={sg.get('close_n', 0)} → "
                  f"**{'PASS' if sg.get('passed') else 'NOT_PASSED'}**", ""]
        lines += ["### 校准", "", "| bin | n | mean_p | observed | gap |", "|---|---:|---:|---:|---:|"]
        for r in out["direction"]["calibration"]:
            lines.append(f"| {r['bin']} | {r['n']} | {r['mean_p']} | {r['observed']} | {r['gap']} |")
        lines += ["", "### 分期（按市场日中位数；不是独立 OOS）", "",
                  "| 期 | 模型 Brier | 基准 Brier | 模型命中 | 基准命中 |",
                  "|---|---:|---:|---:|---:|"]
        for lab, x in out["direction"]["periods"].items():
            lines.append(f"| {lab} | {x['model']['brier']} | {x['best_baseline']['brier']} | "
                         f"{x['model']['hit_rate']:.1%} | {x['best_baseline']['hit_rate']:.1%} |")
        lines += ["", "### 按 horizon", ""]
        for h, x in out["direction"]["by_horizon"].items():
            lines.append(f"- h={h}d：模型 Brier {x['model']['brier']} vs 基准 {x['best_baseline']['brier']}；"
                         f"命中 {x['model']['hit_rate']:.1%} vs 基准 {x['best_baseline']['hit_rate']:.1%}")
    lines += ["", "## 状态/波动事件", ""]
    for ev, x in out["state_forecast"]["by_event"].items():
        lines.append(f"- `{ev}`：n={x['n']}，模型 Brier {x['brier']} vs 基准 {x['base_brier']}，"
                     f"skill {x['brier_skill_vs_base']:+.3f}，预测均值 {x['mean_p']:.1%} vs 事件率 {x['event_rate']:.1%}，{x['status']}")
    lines += ["", "> 只做评估；任何模型要接策略，先过 Brier 技能、校准、MDE/OOS，再过经济价值/成本/可执行门。", ""]
    Path(args.md).write_text("\n".join(lines), encoding="utf-8")
    logger.info(json.dumps({"direction_status": out["direction"].get("model", {}).get("status"),
                            "n": out["direction"].get("n_targets", 0)},
                           ensure_ascii=False))
    logger.info(f"-> {args.out}\n-> {args.md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
