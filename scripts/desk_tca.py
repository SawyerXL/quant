#!/usr/bin/env python3
# coding: utf-8
"""Execution quality / TCA report from built-in snapshot orders.

Uses QMT snapshot order rows (no timestamps), local daily bar benchmarks
(prev_close/open/close/day VWAP). When no fills exist, metrics are null and
status is no_fills (gate 24: unknown is not 0). Never places orders.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from builtin_snapshot import load_builtin_snapshot  # noqa: E402

OUT_DIR = ROOT / "reports" / "desk"
SIDE = {48: "BUY", 49: "SELL"}
STATUS = {53: "partial_or_cancel", 54: "cancelled", 56: "filled",
          57: "rejected"}


def _daily_bench(code: str, day: str) -> dict:
    try:
        from data.storage import load_daily
        df = load_daily(code, day, day)
    except Exception:
        return {}
    if df is None or df.empty:
        return {}
    row = df.iloc[-1]
    out = {}
    for k in ("open", "close", "preclose", "volume", "amount"):
        if k in row:
            try:
                out[k] = float(row[k])
            except Exception:
                pass
    if out.get("amount", 0) > 0 and out.get("volume", 0) > 0:
        vwap = out["amount"] / out["volume"]
        if 0.01 < vwap < 100000:
            out["vwap"] = vwap
    return out


def _slip_bp(side: str, fill: float, bench: float):
    if not (fill > 0 and bench > 0):
        return None
    if side == "BUY":
        return round((fill / bench - 1.0) * 10000.0, 2)
    return round((bench - fill) / bench * 10000.0, 2)


def build() -> dict:
    b = load_builtin_snapshot(ROOT / "logs" / "qmt_snapshot_latest.json")
    snap = b.get("snapshot") or {}
    day = str(snap.get("ts", ""))[:10]
    raw = snap.get("orders") or []
    counts = {"total": len(raw), "fill": 0, "cancel": 0, "reject": 0,
              "other": 0}
    fills = []
    for o in raw:
        if not isinstance(o, (list, tuple)) or len(o) < 7:
            counts["other"] += 1
            continue
        code, st, shares, filled, limit, traded, flag = (
            str(o[0]), int(o[1]), int(o[2]), int(o[3]), float(o[4]),
            float(o[5]), int(o[6]))
        if st == 56 or (filled > 0 and filled >= shares):
            counts["fill"] += 1
        elif st == 54:
            counts["cancel"] += 1
        elif st == 57:
            counts["reject"] += 1
        else:
            counts["other"] += 1
        side = SIDE.get(flag, str(flag))
        if filled > 0 and traded > 0:
            fills.append({"code": code, "side": side, "status": STATUS.get(st, st),
                          "shares": shares, "filled": filled,
                          "limit": limit, "traded": traded})
    bench_cache = {}
    metrics = {k: None for k in ("prev_close", "open", "close", "vwap")}
    if fills:
        for f in fills:
            code = f["code"]
            if code not in bench_cache:
                bench_cache[code] = _daily_bench(code, day)
            bench = bench_cache[code]
            f["benchmarks"] = {}
            f["slippage_bp"] = {}
            for k in ("prev_close", "open", "close", "vwap"):
                if k == "prev_close":
                    val = bench.get("preclose", bench.get("close"))
                else:
                    val = bench.get(k)
                f["benchmarks"][k] = val
                f["slippage_bp"][k] = _slip_bp(f["side"], f["traded"], val)
        for k in metrics:
            vals = [(f["slippage_bp"][k], f["filled"] * f["traded"])
                    for f in fills if f["slippage_bp"].get(k) is not None]
            if vals:
                num = sum(v * w for v, w in vals)
                den = sum(w for _, w in vals)
                metrics[k] = round(num / den, 2) if den else None
    status = "ok" if fills else ("no_fills" if raw else "no_orders")
    return {
        "as_of": datetime.now().isoformat(timespec="seconds"),
        "snapshot_ts": snap.get("ts"), "snapshot_date": day,
        "status": status, "order_counts": counts,
        "fills_count": len(fills),
        "weighted_slippage_bp": metrics,
        "fills": fills,
        "limitations": [
            "snapshot has no order arrival timestamp; arrival mid not computable",
            "benchmarks use local daily bars; price basis raw vs qfq may differ",
        ],
    }


def main() -> int:
    rep = build()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    day = str(rep.get("snapshot_date", "missing")).replace("-", "")
    jp = OUT_DIR / ("tca_%s.json" % day)
    mp = OUT_DIR / ("tca_%s.md" % day)
    jp.write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n",
                  encoding="utf-8")
    mp.write_text(
        "# TCA 成交质量 %s\n\n- status: `%s`\n- counts: `%s`\n"
        "- weighted_slippage_bp: `%s`\n- limitations: %s\n" % (
            rep.get("snapshot_ts"), rep.get("status"),
            rep.get("order_counts"), rep.get("weighted_slippage_bp"),
            "; ".join(rep.get("limitations") or [])),
        encoding="utf-8")
    print(mp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
