#!/usr/bin/env python3
# coding: utf-8
"""可转债折价转股套利回测（H20261227_cb_conversion_arb, N=123）。

预注册：docs/research_registration_cb_conversion_arb_20261227.json/.md
规则（出数前锁定）：
- 宇宙：东方财富价值分析覆盖的当前活跃301只CB（2026-12-25新浪有成交），
  上市满180自然日（以价值分析首个fclose日保守近似）；
- 信号 T 收盘：swapor <= -1.0%（CB相对转股价值折价>=1%）；
- 入场：T+1开盘买CB（本地CB日线open）；
- 出场：T+1转股申报，T+2收盘按转股价值卖正股（东财 swapvalue 代理）；
- 成本：往返20bp（压力30bp）；
- IS 2021-02-10~2023-12-31；OOS 2024-01-01~2026-12-25只用一次。
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
VAL = ROOT / "reports" / "research" / "cb_value_analysis_active_20261227.parquet"
CB_DAILY = ROOT / "data_store" / "convertible_bonds" / "daily"
CAL_PATH = ROOT / "data_store" / "meta" / "trade_calendar.parquet"
START = "2021-02-10"
IS_END = "2023-12-31"
OOS_START = "2024-01-01"
END = "2026-12-25"
PREMIUM_THRESH = -1.0
COST = 0.0020
COST_STRESS = 0.0030
LISTING_DAYS = 180
MIN_EVENTS = 100
MIN_DAYS = 50


def _load_calendar() -> list[str]:
    d = pd.read_parquet(CAL_PATH)
    col = "trade_date" if "trade_date" in d.columns else d.columns[0]
    s = pd.to_datetime(d[col]).dt.strftime("%Y-%m-%d")
    return sorted(x for x in s.unique() if START <= x <= END)


def _load_cb_open(code: str) -> pd.DataFrame:
    p = CB_DAILY / f"{code}.parquet"
    if not p.exists():
        return pd.DataFrame()
    d = pd.read_parquet(p)
    if "date" not in d.columns or "open" not in d.columns:
        return pd.DataFrame()
    d["date"] = pd.to_datetime(d["date"]).dt.strftime("%Y-%m-%d")
    d["open"] = pd.to_numeric(d["open"], errors="coerce")
    d = d.drop_duplicates("date", keep="last").sort_values("date")
    return d[["date", "open"]]


def _stats(ev: pd.DataFrame, cost: float = COST) -> dict:
    if ev.empty:
        return {"n": 0, "n_days": 0}
    e = ev.copy()
    e["net"] = e["gross"] - cost
    net = e["net"].to_numpy(float)
    gross = e["gross"].to_numpy(float)
    day = e.groupby("signal_date")["net"].mean()
    nd = len(day)
    se = float(day.std(ddof=1) / math.sqrt(nd)) if nd > 1 else float("nan")
    t_day = float(day.mean() / se) if nd > 1 and se > 0 else None
    mde = float(2.802 * se) if np.isfinite(se) else None
    wins = net[net > 0]
    losses = net[net < 0]
    avg_win = float(wins.mean()) if len(wins) else 0.0
    avg_loss = float(losses.mean()) if len(losses) else 0.0
    q95 = float(np.quantile(net, 0.95)) if len(net) >= 20 else None
    trimmed = float(net[net <= q95].mean()) if q95 is not None else None
    return {
        "n": int(len(e)), "n_days": int(nd),
        "mean_gross": float(gross.mean()),
        "mean_net_event": float(net.mean()),
        "mean_net_day": float(day.mean()),
        "median_net": float(np.median(net)),
        "win_rate_net": float((net > 0).mean()),
        "avg_win_net": avg_win,
        "avg_loss_net": avg_loss,
        "payoff_win_loss": (float(avg_win / abs(avg_loss)) if avg_loss < 0 else None),
        "profit_factor": (float(wins.sum() / abs(losses.sum())) if abs(losses.sum()) > 0 else None),
        "se_day": se,
        "t_day_net": t_day,
        "mde80": mde,
        "trimmed_top5pct_mean_net": trimmed,
        "avg_signal_premium": float(e["signal_premium"].mean()),
        "avg_entry_discount": float(e["entry_discount"].mean()),
        "avg_hold_days": float(e["hold_days"].mean()) if "hold_days" in e else None,
        "exit_reasons": {},
    }


def run(write_events: bool = True) -> dict:
    cal = _load_calendar()
    cal_set = set(cal)
    next_cal = {cal[i]: cal[i + 1] for i in range(len(cal) - 1)}
    next2_cal = {cal[i]: cal[i + 2] for i in range(len(cal) - 2)}

    val = pd.read_parquet(VAL)
    val["date"] = pd.to_datetime(val["date"]).dt.strftime("%Y-%m-%d")
    for c in ["fclose", "swapvalue", "swapor", "swapprice"]:
        val[c] = pd.to_numeric(val[c], errors="coerce")
    val = val[(val["fclose"] > 0) & (val["swapvalue"] > 0) & val["swapor"].notna()].copy()
    codes = sorted(val["code"].astype(str).str.zfill(6).unique())
    val["code"] = val["code"].astype(str).str.zfill(6)

    # 上市满180自然日（以价值分析首个有效 fclose 日为保守近似）
    first_date = val.groupby("code")["date"].min().to_dict()
    eligible_from = {c: (pd.Timestamp(d) + pd.Timedelta(days=LISTING_DAYS)).strftime("%Y-%m-%d")
                     for c, d in first_date.items()}

    pieces = []
    for code in codes:
        v = val[val["code"] == code][["date", "fclose", "swapvalue", "swapor", "swapprice", "name"]].copy()
        op = _load_cb_open(code)
        if op.empty:
            continue
        m = v.merge(op, on="date", how="inner").sort_values("date").reset_index(drop=True)
        if m.empty:
            continue
        # 只用信号日 T 在 [START, END] 且上市满180日
        m["code"] = code
        m["eligible_from"] = eligible_from[code]
        pieces.append(m)

    panels: dict[str, pd.DataFrame] = {}
    for p in pieces:
        code = p["code"].iloc[0]
        panels[code] = p.set_index("date").to_dict("index")

    signals_total = 0
    skipped = {"missing_t1_open": 0, "missing_t2_value": 0, "not_trading_day": 0}
    events = []
    for code in sorted(panels):
        mp = panels[code]
        dates = sorted(mp.keys())
        for d in dates:
            if d < START or d > END:
                continue
            row = mp[d]
            if d < row["eligible_from"]:
                continue
            prem = row["swapor"]
            if not (np.isfinite(prem) and prem <= PREMIUM_THRESH):
                continue
            signals_total += 1
            if d not in cal_set or d not in next_cal or d not in next2_cal:
                skipped["not_trading_day"] += 1
                continue
            t1 = next_cal[d]
            t2 = next2_cal[d]
            r1 = mp.get(t1)
            r2 = mp.get(t2)
            if r1 is None or not np.isfinite(r1.get("open", np.nan)) or r1["open"] <= 0:
                skipped["missing_t1_open"] += 1
                continue
            open_t1 = float(r1["open"])
            if r2 is None or not np.isfinite(r2.get("swapvalue", np.nan)) or r2["swapvalue"] <= 0:
                skipped["missing_t2_value"] += 1
                continue
            v_t2 = float(r2["swapvalue"])
            # 入场时（T+1收盘）折价：用于观察 T收盘折价到 T+1 是否消失
            v_t1 = float(r1["swapvalue"]) if np.isfinite(r1.get("swapvalue", np.nan)) else np.nan
            entry_discount = (v_t1 / open_t1 - 1.0) if np.isfinite(v_t1) else np.nan
            gross = v_t2 / open_t1 - 1.0
            events.append({
                "code": code, "name": row.get("name", ""),
                "signal_date": d, "entry_date": t1, "exit_date": t2,
                "signal_premium": float(prem),
                "signal_fclose": float(row["fclose"]),
                "signal_swapvalue": float(row["swapvalue"]),
                "entry_open": open_t1,
                "exit_swapvalue": v_t2,
                "entry_discount": float(entry_discount) if np.isfinite(entry_discount) else np.nan,
                "gross": float(gross),
                "hold_days": 1,
            })

    ev = pd.DataFrame(events)
    out = {
        "hypothesis_id": "H20261227_cb_conversion_arb",
        "multiple_testing_n": 123,
        "data_as_of": {"value_analysis": "2026-12-25", "cb_daily": "2026-12-25",
                       "fetched": "2026-12-27"},
        "locked_params": {"premium_thresh": PREMIUM_THRESH, "cost": COST,
                          "cost_stress": COST_STRESS, "listing_days": LISTING_DAYS,
                          "entry": "T+1_open", "exit": "T+2_close_swapvalue"},
        "universe": {"active_cb_fetched": len(codes), "with_open_panel": len(panels)},
        "counts": {"signals_total": int(signals_total), "effective_events": int(len(ev)),
                   "skipped": skipped},
    }
    if len(ev):
        out["all"] = _stats(ev, COST)
        out["is"] = _stats(ev[ev["signal_date"] <= IS_END], COST)
        out["oos"] = _stats(ev[ev["signal_date"] >= OOS_START], COST)
        out["cost_sensitivity_all"] = {
            "0.0013": _stats(ev, 0.0013)["mean_net_event"],
            "0.0020": _stats(ev, 0.0020)["mean_net_event"],
            "0.0030_stress": _stats(ev, 0.0030)["mean_net_event"],
        }
        out["cost_sensitivity_oos"] = {
            "0.0013": _stats(ev[ev["signal_date"] >= OOS_START], 0.0013)["mean_net_event"],
            "0.0020": _stats(ev[ev["signal_date"] >= OOS_START], 0.0020)["mean_net_event"],
            "0.0030_stress": _stats(ev[ev["signal_date"] >= OOS_START], 0.0030)["mean_net_event"],
        }
        out["yearly_net_mean"] = {
            str(y): float(ev.loc[ev["signal_date"].str[:4] == str(y), "gross"].mean() - COST)
            for y in range(2021, 2027) if (ev["signal_date"].str[:4] == str(y)).any()
        }
        o = out["oos"]
        mde_gate = max(0.0050, o.get("mde80") or 0.0050) if o.get("n") else 0.0050
        out["criteria_eval"] = {
            "oos_events_ge_100": bool(o.get("n", 0) >= MIN_EVENTS),
            "oos_days_ge_50": bool(o.get("n_days", 0) >= MIN_DAYS),
            "oos_net_mean_pos": bool(o.get("mean_net_event", -99) > 0),
            "oos_t_day_ge_2": bool((o.get("t_day_net") or -99) >= 2.0),
            "oos_cost30_pos": bool(_stats(ev[ev["signal_date"] >= OOS_START], COST_STRESS).get("mean_net_event", -99) > 0),
            "oos_trimmed_top5_pos": bool((o.get("trimmed_top5pct_mean_net") or -99) > 0),
            "oos_above_mde": bool(o.get("mean_net_event", -99) >= mde_gate),
            "mde_gate": mde_gate,
            "mde_actual": o.get("mde80"),
        }
        out["verdict_suggested"] = "PASS" if all([
            out["criteria_eval"]["oos_events_ge_100"],
            out["criteria_eval"]["oos_days_ge_50"],
            out["criteria_eval"]["oos_net_mean_pos"],
            out["criteria_eval"]["oos_t_day_ge_2"],
            out["criteria_eval"]["oos_cost30_pos"],
            out["criteria_eval"]["oos_trimmed_top5_pos"],
            out["criteria_eval"]["oos_above_mde"],
        ]) else "FAIL"
        if write_events:
            ev.to_parquet(ROOT / "reports" / "research" / "cb_conversion_arb_20261227_events.parquet", index=False)
    else:
        out["all"] = {"n": 0}; out["is"] = {"n": 0}; out["oos"] = {"n": 0}
        out["verdict_suggested"] = "UNDERPOWERED"
    return out


def main() -> int:
    res = run()
    outp = ROOT / "reports" / "research" / "cb_conversion_arb_20261227_result.json"
    outp.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
