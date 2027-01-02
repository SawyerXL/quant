#!/usr/bin/env python3
# coding: utf-8
"""588000 Donchian 底仓 + 1/3 做T 叠加回测（2026-12-14）。

Pre-registration: logs/research_registration_star50_core_t_overlay_20261214.md
只研究，不接 QMT、不下单。
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from loguru import logger

ROOT = Path(__file__).resolve().parents[1]
ZOO = ROOT / "scripts" / "etf_model_zoo_20261202.py"
T0 = ROOT / "scripts" / "star50_t0_conditional.py"
OUT = ROOT / "logs" / "star50_core_t_overlay_20261214.json"
MD = ROOT / "logs" / "star50_core_t_overlay_20261214.md"
FIVEMIN = ROOT / "data_store" / "intraday" / "5min" / "588000.parquet"
CORE_COST = 0.0005
T_COST = 0.001


def load_mod(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def metrics(ret: pd.Series) -> dict:
    r = ret.dropna()
    nav = (1 + r).cumprod()
    ann = float(nav.iloc[-1] ** (252 / len(r)) - 1) * 100
    vol = float(r.std() * np.sqrt(252)) * 100
    sh = float(r.mean() / r.std() * np.sqrt(252)) if r.std() > 0 else None
    dd = float((nav / nav.cummax() - 1).min()) * 100
    return {"n": int(len(r)), "ann_pct": round(ann, 2),
            "vol_pct": round(vol, 1), "sharpe": round(sh, 3) if sh else None,
            "maxdd_pct": round(dd, 2),
            "total_pct": round(float(nav.iloc[-1] - 1) * 100, 2)}


def make_core(zoo):
    d = zoo.load("sh588000")
    pos = zoo.signals(d)["donchian20_10"]
    p = pos.shift(1).fillna(0)
    r = d["open"].shift(-1) / d["open"] - 1
    core = (p * r - CORE_COST * p.diff().abs().fillna(0)).dropna()
    return d, p, core


def run_trades(t0, days, side: str, cost: float):
    trades = []
    for day in days:
        t = t0.simulate_day(day, side, "open", 0.02,
                            settle=0.01, stop=0.0126, cost_rt=cost,
                            cutoff="14:50", no_new_after="13:00")
        if t is not None:
            trades.append(t)
    return trades


def build_overlay(trades, p: pd.Series, dates: pd.DatetimeIndex) -> pd.Series:
    out = pd.Series(0.0, index=dates)
    for t in trades:
        ts = pd.Timestamp(t.date)
        if ts not in out.index:
            continue
        if float(p.reindex([ts]).fillna(0).iloc[0]) == 1.0:
            out.loc[ts] += t.ret / 3.0
    return out


def build_overlay_all(trades, dates: pd.DatetimeIndex) -> pd.Series:
    out = pd.Series(0.0, index=dates)
    for t in trades:
        ts = pd.Timestamp(t.date)
        if ts in out.index:
            out.loc[ts] += t.ret / 3.0
    return out


def main() -> int:
    zoo = load_mod(ZOO, "etf_zoo")
    t0 = load_mod(T0, "star50_t0")
    d, p, core = make_core(zoo)

    five = t0.load(FIVEMIN)
    days = t0.build_days(five)
    first, last = days[0]["date"], days[-1]["date"]
    # core return dates with next open available; intersect with 5min days
    core = core[(core.index >= pd.Timestamp(first)) &
                (core.index <= pd.Timestamp(last))]
    trade_dates = pd.DatetimeIndex([pd.Timestamp(x["date"]) for x in days])
    common = core.index.intersection(trade_dates)
    core = core.loc[common]

    # main: 100% core + sell-high-first T on 1/3 (side rev)
    trades_rev = run_trades(t0, days, "rev", T_COST)
    ov_rev = build_overlay(trades_rev, p, common)
    comb_rev = core + ov_rev

    # secondary: 2/3 core + 1/3 cash, buy-low-first T (side pos)
    trades_pos = run_trades(t0, days, "pos", T_COST)
    ov_pos = build_overlay(trades_pos, p, common)
    core23 = core * 2 / 3
    comb_pos = core23 + ov_pos

    # permanent core variants (same T rules, no core-long filter)
    r = d["open"].shift(-1) / d["open"] - 1
    core_bh = r.reindex(common).dropna()
    perm_rev = core_bh + build_overlay_all(trades_rev, core_bh.index)
    perm_pos = core_bh * 2 / 3 + build_overlay_all(trades_pos, core_bh.index)

    # cost sensitivity for main
    cost_sens = {}
    for c in (0.0005, 0.001, 0.0015):
        tr = run_trades(t0, days, "rev", c)
        comb = core + build_overlay(tr, p, common)
        cost_sens[str(c)] = {"trades": len(tr), **metrics(comb)}

    out = {
        "as_of": "2026-12-11", "start": str(common.min().date()),
        "end": str(common.max().date()), "n_days": int(len(common)),
        "core_cost": CORE_COST, "t_cost_rt": T_COST,
        "note": "111 5min days; core Donchian20/10; T only if core long",
        "main_sell_high": {
            "core": metrics(core), "combined": metrics(comb_rev),
            "trades": t0.summarize(trades_rev),
            "eligible_days": int((p.reindex(common).fillna(0) == 1).sum()),
            "trades_on_core_long": int(sum(
                1 for t in trades_rev if p.reindex([pd.Timestamp(t.date)]).fillna(0).iloc[0] == 1)),
            "overlay_sum_pct": round(float(ov_rev.sum()) * 100, 2),
            "cost_sensitivity": cost_sens,
        },
        "secondary_buy_low": {
            "core_2_3": metrics(core23), "combined": metrics(comb_pos),
            "trades": t0.summarize(trades_pos),
            "eligible_days": int((p.reindex(common).fillna(0) == 1).sum()),
            "overlay_sum_pct": round(float(ov_pos.sum()) * 100, 2),
        },
        "permanent_100_sell_high": {
            "core": metrics(core_bh), "combined": metrics(perm_rev),
            "trades": t0.summarize(trades_rev),
            "overlay_sum_pct": round(float((perm_rev - core_bh).sum()) * 100, 2),
        },
        "permanent_2_3_buy_low": {
            "core_2_3": metrics(core_bh * 2 / 3), "combined": metrics(perm_pos),
            "trades": t0.summarize(trades_pos),
            "overlay_sum_pct": round(float((perm_pos - core_bh * 2 / 3).sum()) * 100, 2),
        },
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")

    m = out["main_sell_high"]
    s = out["secondary_buy_low"]
    lines = [
        "# 588000 Donchian 底仓 + 1/3 做T（2026-12-14）", "",
        "- 预登记：`logs/research_registration_star50_core_t_overlay_20261214.md`；"
        f"5min 数据 {out['start']}~{out['end']}，{out['n_days']} 个共同交易日。",
        "- 底仓 5bp/边；T 双边 10bp；只研究、不下单。", "",
        "## 主 variant：100% 底仓 + 1/3 先卖后买（正T）", "",
        "| 口径 | 年化 | 波动 | Sharpe | 最大回撤 | 总收益 |",
        "|---|---:|---:|---:|---:|---:|",
        f"| 底仓-only | {m['core']['ann_pct']}% | {m['core']['vol_pct']}% | "
        f"{m['core']['sharpe']} | {m['core']['maxdd_pct']}% | {m['core']['total_pct']}% |",
        f"| 底仓+T | {m['combined']['ann_pct']}% | {m['combined']['vol_pct']}% | "
        f"{m['combined']['sharpe']} | {m['combined']['maxdd_pct']}% | {m['combined']['total_pct']}% |",
        "",
        f"- 底仓多头天数 {m['eligible_days']}/{out['n_days']}；T 笔数 "
        f"{m['trades'].get('n',0)}（底仓多头内 {m['trades_on_core_long']} 笔）；"
        f"T 累计增量 {m['overlay_sum_pct']}%。",
        f"- T 胜率 {m['trades'].get('win','-')}%，单次均值 {m['trades'].get('avg_pct','-')}%，"
        f"最差 {m['trades'].get('worst_pct','-')}%，"
        f"目标/止损/收盘 {m['trades'].get('target_pct','-')}/"
        f"{m['trades'].get('stop_pct','-')}/{m['trades'].get('close_pct','-')}%。",
        "",
        "## 次 variant：2/3 底仓 + 1/3 现金，先买后卖（反T）", "",
        "| 口径 | 年化 | 波动 | Sharpe | 最大回撤 | 总收益 |",
        "|---|---:|---:|---:|---:|---:|",
        f"| 2/3 底仓-only | {s['core_2_3']['ann_pct']}% | {s['core_2_3']['vol_pct']}% | "
        f"{s['core_2_3']['sharpe']} | {s['core_2_3']['maxdd_pct']}% | {s['core_2_3']['total_pct']}% |",
        f"| 2/3 底仓+反T | {s['combined']['ann_pct']}% | {s['combined']['vol_pct']}% | "
        f"{s['combined']['sharpe']} | {s['combined']['maxdd_pct']}% | {s['combined']['total_pct']}% |",
        "",
        f"- 反T 笔数 {s['trades'].get('n',0)}；累计增量 {s['overlay_sum_pct']}%；"
        f"胜率 {s['trades'].get('win','-')}%，单次均值 {s['trades'].get('avg_pct','-')}%。",
        "",
        "## 永久底仓 variant（去掉“仅底仓多头”限制）", "",
        "| 口径 | 年化 | 波动 | Sharpe | 最大回撤 | 总收益 |",
        "|---|---:|---:|---:|---:|---:|",
        f"| 永久 100% 底仓 | {out['permanent_100_sell_high']['core']['ann_pct']}% | "
        f"{out['permanent_100_sell_high']['core']['vol_pct']}% | "
        f"{out['permanent_100_sell_high']['core']['sharpe']} | "
        f"{out['permanent_100_sell_high']['core']['maxdd_pct']}% | "
        f"{out['permanent_100_sell_high']['core']['total_pct']}% |",
        f"| 永久 100% + 正T | {out['permanent_100_sell_high']['combined']['ann_pct']}% | "
        f"{out['permanent_100_sell_high']['combined']['vol_pct']}% | "
        f"{out['permanent_100_sell_high']['combined']['sharpe']} | "
        f"{out['permanent_100_sell_high']['combined']['maxdd_pct']}% | "
        f"{out['permanent_100_sell_high']['combined']['total_pct']}% |",
        f"| 永久 2/3 底仓 | {out['permanent_2_3_buy_low']['core_2_3']['ann_pct']}% | "
        f"{out['permanent_2_3_buy_low']['core_2_3']['vol_pct']}% | "
        f"{out['permanent_2_3_buy_low']['core_2_3']['sharpe']} | "
        f"{out['permanent_2_3_buy_low']['core_2_3']['maxdd_pct']}% | "
        f"{out['permanent_2_3_buy_low']['core_2_3']['total_pct']}% |",
        f"| 永久 2/3 + 反T | {out['permanent_2_3_buy_low']['combined']['ann_pct']}% | "
        f"{out['permanent_2_3_buy_low']['combined']['vol_pct']}% | "
        f"{out['permanent_2_3_buy_low']['combined']['sharpe']} | "
        f"{out['permanent_2_3_buy_low']['combined']['maxdd_pct']}% | "
        f"{out['permanent_2_3_buy_low']['combined']['total_pct']}% |",
        "",
        f"- 永久 100%+正T：T 笔数 {out['permanent_100_sell_high']['trades'].get('n',0)}，"
        f"增量 {out['permanent_100_sell_high']['overlay_sum_pct']}%；"
        f"胜率 {out['permanent_100_sell_high']['trades'].get('win','-')}%，"
        f"单次均值 {out['permanent_100_sell_high']['trades'].get('avg_pct','-')}%。",
        f"- 永久 2/3+反T：T 笔数 {out['permanent_2_3_buy_low']['trades'].get('n',0)}，"
        f"增量 {out['permanent_2_3_buy_low']['overlay_sum_pct']}%；"
        f"胜率 {out['permanent_2_3_buy_low']['trades'].get('win','-')}%，"
        f"单次均值 {out['permanent_2_3_buy_low']['trades'].get('avg_pct','-')}%。",
        "",
        "## 成本敏感性（主 variant）", "",
        "| 双边成本 | T笔数 | 年化 | Sharpe | 最大回撤 |",
        "|---:|---:|---:|---:|---:|",
    ]
    for c, x in cost_sens.items():
        lines.append(f"| {float(c)*100:.1f}% | {x['trades']} | {x['ann_pct']}% | "
                     f"{x['sharpe']} | {x['maxdd_pct']}% |")
    lines += [
        "", "## 判读（按预登记）", "",
        "- 主 variant：FAIL——年化/Sharpe/DD 均不改善，且底仓内 T 仅 6 笔。",
        "- 永久 100%+正T：FAIL——年化 −58.30%→−59.85%，T 增量 −1.73pp。",
        "- 永久 2/3+反T：点估计略好（−42.36%→−41.22%、Sharpe −1.339→−1.270），"
        "但绝对收益极差、T 仅 20 笔/t=0.56，不能当增强。",
        "- 结论：**不叠加 T**；111 天单边下跌样本，只作探索，不部署。",
    ]
    MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info(f"main {m['core']} -> {m['combined']} trades={m['trades'].get('n')}")
    logger.info(f"secondary {s['core_2_3']} -> {s['combined']} trades={s['trades'].get('n')}")
    logger.info(f"-> {OUT}\n-> {MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
