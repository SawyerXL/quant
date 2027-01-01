#!/usr/bin/env python3
# coding: utf-8
"""Daily compliance / trade-surveillance checks (read-only, no orders).

Checks held/target blacklist and ST exposure, snapshot order price-tick/value,
duplicate or cancelled/rejected patterns, negative positions, manual lock state.
Writes reports/compliance/ and logs/compliance_state.json.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from builtin_snapshot import load_builtin_snapshot  # noqa: E402

OUT_DIR = ROOT / "reports" / "compliance"
STATE = ROOT / "logs" / "compliance_state.json"
CB_PREFIXES = ("110", "111", "113", "118", "123", "127", "128")


def _read_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _tick(code: str) -> float:
    c = str(code)
    if c.startswith(CB_PREFIXES) or c.startswith(
            ("5", "15", "16", "18", "51")):
        return 0.001
    return 0.01


def _blacklist() -> set:
    d = _read_json(ROOT / "data_store" / "meta" / "price_blacklist.json") or {}
    return {str(c).zfill(6) for c in (d.get("codes") or [])}


def _st_codes() -> set:
    try:
        import pandas as pd
        df = pd.read_parquet(ROOT / "data_store" / "meta" / "stock_info_full.parquet",
                             columns=["code", "is_st"])
    except Exception:
        return set()
    out = set()
    for row in df.itertuples(index=False):
        if str(getattr(row, "is_st", "")).strip().lower() in (
                "1", "true", "yes", "y", "1.0"):
            out.add(str(getattr(row, "code", "")).strip().zfill(6))
    return out


def build() -> dict:
    b = load_builtin_snapshot(ROOT / "logs" / "qmt_snapshot_latest.json")
    snap = b.get("snapshot") or {}
    pos = b.get("positions") or {}
    day = str(snap.get("ts", ""))[:10]
    bl = _blacklist()
    st = _st_codes()
    findings = []

    def add(sev, code, detail):
        findings.append({"severity": sev, "code": code, "detail": detail})

    for c in sorted(pos):
        if pos[c].get("volume", 0) < 0:
            add("high", "negative_position", "%s=%s" % (c, pos[c]["volume"]))
        if c in bl:
            add("high", "blacklist_holding", c)
        if c in st:
            add("medium", "st_holding", c)

    orders = snap.get("orders") or []
    seen = {}
    rej = 0
    for o in orders:
        if not isinstance(o, (list, tuple)) or len(o) < 7:
            add("low", "malformed_order_row", str(o)[:80])
            continue
        code, status, shares, filled, limit, traded, flag = (
            str(o[0]), int(o[1]), int(o[2]), int(o[3]), float(o[4]),
            float(o[5]), int(o[6]))
        tick = _tick(code)
        if abs(limit / tick - round(limit / tick)) > 1e-6:
            add("high", "non_tick_price", "%s limit=%s tick=%s" % (
                code, limit, tick))
        if shares * max(limit, traded) > 100000.0 + 1e-6:
            add("high", "single_order_gt_100k", "%s %s*%s" % (
                code, shares, max(limit, traded)))
        if status == 57:
            rej += 1
        key = (code, flag, round(limit, 3), shares)
        seen[key] = seen.get(key, 0) + 1
    for key, n in seen.items():
        if n > 1:
            add("medium", "duplicate_order_signature",
                "%s count=%s" % (key, n))
    if len(orders) >= 3 and rej / len(orders) > 0.30:
        add("medium", "high_reject_ratio", "%s/%s" % (rej, len(orders)))

    lock = (ROOT / "logs" / "manual_exec_lock.json").exists()
    if lock:
        add("medium", "manual_exec_lock_present", "logs/manual_exec_lock.json")

    targets = {}
    for g in ("g0", "g1"):
        d = _read_json(ROOT / "data_store" / "meta" / (
            "signal_a_%s.json" % g)) or {}
        for c in d.get("holdings") or []:
            cc = str(c).split(".")[0].zfill(6)
            targets[cc] = g
    for c in sorted(targets):
        if c in bl:
            add("high", "blacklist_target", c)
        if c in st:
            add("medium", "st_target", c)

    actual_stock = sorted(c for c in pos if not c.startswith(CB_PREFIXES)
                          and c not in ("511990", "511360"))
    extra = sorted(set(actual_stock) - set(targets))
    missing = sorted(set(targets) - set(actual_stock))
    if extra:
        add("low", "stock_extra_vs_target", str(extra))
    if missing:
        add("low", "stock_missing_vs_target", str(missing))
    return {
        "as_of": datetime.now().isoformat(timespec="seconds"),
        "snapshot_ts": snap.get("ts"), "snapshot_date": day,
        "ok": not any(f["severity"] == "high" for f in findings),
        "findings": findings,
        "order_count": len(orders),
        "manual_lock": lock,
        "targets_stock": sorted(targets),
        "limitations": [
            "no order timestamps; wash-trade/time-window patterns not detectable",
            "snapshot has no counterparty/self-trade fields",
        ],
    }


def main() -> int:
    rep = build()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    day = str(rep.get("snapshot_date", "missing")).replace("-", "")
    jp = OUT_DIR / ("compliance_%s.json" % day)
    mp = OUT_DIR / ("compliance_%s.md" % day)
    jp.write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n",
                  encoding="utf-8")
    lines = ["# 合规/交易监控 %s" % rep.get("snapshot_ts"),
             "", "- ok: `%s`" % rep.get("ok"),
             "- findings: %s" % len(rep.get("findings") or []),
             "- limitations: %s" % "; ".join(rep.get("limitations") or []),
             ""]
    for f in rep.get("findings") or []:
        lines.append("- [%s] %s: %s" % (
            f["severity"], f["code"], f["detail"]))
    mp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    STATE.write_text(json.dumps({
        "ts": rep.get("as_of"), "date": rep.get("snapshot_date"),
        "ok": rep.get("ok"), "findings_n": len(rep.get("findings") or []),
        "high_n": sum(1 for f in rep.get("findings") or []
                      if f["severity"] == "high"),
        "report": str(jp),
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(mp)
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
