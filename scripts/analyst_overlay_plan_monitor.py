#!/usr/bin/env python3
# coding: utf-8
"""分析师调低 overlay 的 plan-only 前向观察（2027-01-02 启动）。

不改变生产信号：生产 `ANALYST_AVOID_DAYS` 仍为 0；本脚本只在收盘后用
`analyst_avoid.blacklist(asof, calendar, 20)` 记录“若启用 overlay 会被
回避的名单”及其与当前 g0/g1 信号的命中/覆盖，写入 logs/ 状态供 1–2 个
月后按预登记/既有 N=93 A/B 结论复核。只读、不下单。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import pandas as pd  # noqa: E402

from data.storage import load_meta  # noqa: E402
from rebalance_schedule import is_rebalance_day  # noqa: E402
import analyst_avoid  # noqa: E402

STATE = ROOT / "logs" / "analyst_overlay_plan_state.json"
JSONL = ROOT / "logs" / "analyst_overlay_plan.jsonl"
SIGNAL_DIR = ROOT / "data_store" / "meta"
GROUP_OFFSETS = {"g0": 2, "g1": 7}


def _calendar() -> list[str]:
    cal = load_meta("trade_calendar")
    if cal is None or cal.empty:
        return []
    return sorted(pd.to_datetime(cal["trade_date"]).dt.strftime("%Y-%m-%d").unique())


def _signal_holdings(g: str) -> tuple[list[str], str | None]:
    p = SIGNAL_DIR / f"signal_a_{g}.json"
    if not p.exists():
        return [], None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return [str(x) for x in d.get("holdings", [])], d.get("signal_date")
    except Exception:
        return [], None


def _group_rebal(today: str, cal: list[str], offset: int) -> bool:
    if today not in cal:
        return False
    i = cal.index(today) - offset
    if i < 0:
        return False
    return bool(is_rebalance_day(cal[i], cal))


def collect(as_of: str | None = None, days: int = 20) -> dict:
    cal = _calendar()
    today = as_of or date.today().strftime("%Y-%m-%d")
    if cal and today not in cal:
        return {"as_of": today, "status": "non_trading_day", "days": days}
    try:
        fresh = analyst_avoid.data_freshness(today, cal)
        bl = sorted(analyst_avoid.blacklist(today, cal, days))
    except Exception as e:  # noqa: BLE001
        fresh = {"ok": False, "reason": f"error: {e}"}
        bl = []
    groups = {}
    total_overlap = 0
    for g, off in GROUP_OFFSETS.items():
        hs, sd = _signal_holdings(g)
        overlap = sorted(set(hs) & set(bl))
        total_overlap += len(overlap)
        groups[g] = {
            "signal_date": sd,
            "holdings_n": len(hs),
            "rebalance_day": _group_rebal(today, cal, off),
            "overlap_n": len(overlap),
            "overlap_codes": overlap,
        }
    entry = {
        "as_of": today,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "days": int(days),
        "status": "ok" if fresh.get("ok") else "data_stale_warning",
        "data_freshness": fresh,
        "blacklist_n": len(bl),
        "blacklist_codes": bl,
        "groups": groups,
        "overlap_total": total_overlap,
        "note": "plan-only；ANALYST_AVOID_DAYS 生产默认仍为 0，不改信号/不下单",
    }
    state = {}
    if STATE.exists():
        try:
            state = json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    obs = state.get("obs") or {}
    is_new = today not in obs
    obs[today] = entry
    rebal_days = sum(1 for v in obs.values()
                     if any(x.get("rebalance_day") for x in (v.get("groups") or {}).values()))
    summary = {
        "n_obs": len(obs),
        "rebalance_days": rebal_days,
        "days_with_blacklist": sum(1 for v in obs.values() if v.get("blacklist_n", 0) > 0),
        "total_blacklist_codes": sum(v.get("blacklist_n", 0) for v in obs.values()),
        "total_overlap": sum(v.get("overlap_total", 0) for v in obs.values()),
        "started_at": state.get("started_at") or today,
    }
    state = {"version": 1, "days": int(days), "started_at": summary["started_at"],
             "obs": obs, "summary": summary}
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n",
                     encoding="utf-8")
    if is_new:
        with JSONL.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {**entry, "summary": summary, "is_new": is_new}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default=None)
    ap.add_argument("--days", type=int, default=20)
    a = ap.parse_args()
    print(json.dumps(collect(a.as_of, a.days), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
