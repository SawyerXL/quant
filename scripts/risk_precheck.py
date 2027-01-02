#!/usr/bin/env python3
# coding: utf-8
"""Pre-trade / cross-model risk precheck from signals + builtin snapshot.

Checks stock target single-name/industry caps, CB sleeve cap, estimated order
size >100k, current holdings exposure, negative positions, manual lock.
Read-only; writes reports/risk/ and logs/risk_precheck_state.json.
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

OUT_DIR = ROOT / "reports" / "risk"
STATE = ROOT / "logs" / "risk_precheck_state.json"
STOCK_CAPITAL = 300000.0
CB_CAPITAL = 700000.0
TOTAL_CAPITAL = 1000000.0
MAX_SINGLE_STOCK = 0.05
MAX_INDUSTRY_STOCK = 0.30
MAX_CB_SLEEVE = 0.70
MAX_ORDER = 100000.0
CB_PREFIXES = ("110", "111", "113", "118", "123", "127", "128")


def _read_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _price(code: str, pos: dict, day: str) -> float:
    if code in pos and pos[code].get("last_price", 0) > 0:
        return float(pos[code]["last_price"])
    try:
        from data.storage import load_daily
        df = load_daily(code, "2020-01-01", day)
        if df is not None and not df.empty:
            v = float(df.iloc[-1]["close"])
            if v > 0:
                return v
    except Exception:
        pass
    return 0.0


def _capital_config_issues():
    """Fail closed when signal/NAV/risk/QMT execution capital or risk constants drift."""
    try:
        import check_config_alignment as _cca
        return list(_cca.capital_alignment_issues())
    except Exception as exc:  # noqa: BLE001
        return ["config alignment check unavailable: %s" % exc]


def _industry_map() -> dict:
    try:
        import pandas as pd
        df = pd.read_parquet(ROOT / "data_store" / "meta" / "stock_info_full.parquet",
                             columns=["code", "industry_l1"])
        return {str(r.code).zfill(6): str(r.industry_l1)
                for r in df.itertuples(index=False) if r.industry_l1}
    except Exception:
        return {}


def build() -> dict:
    b = load_builtin_snapshot(ROOT / "logs" / "qmt_snapshot_latest.json")
    snap = b.get("snapshot") or {}
    pos = b.get("positions") or {}
    day = str(snap.get("ts", ""))[:10]
    findings = []

    def add(sev, code, detail):
        findings.append({"severity": sev, "code": code, "detail": detail})

    for issue in _capital_config_issues():
        add("high", "config_capital_drift", issue)

    stocks = {}
    for g in ("g0", "g1"):
        sig = _read_json(ROOT / "data_store" / "meta" / (
            "signal_a_%s.json" % g)) or {}
        for c, q in (sig.get("shares") or {}).items():
            cc = str(c).split(".")[0].zfill(6)
            stocks[cc] = stocks.get(cc, 0) + int(q)
    cb_sig = _read_json(ROOT / "data_store" / "meta" /
                        "signal_cb_latest.json") or {}
    cb = {str(c).split(".")[0]: int(q)
          for c, q in (cb_sig.get("shares") or {}).items()}
    inds = _industry_map()

    stock_value = 0.0
    by_ind = {}
    for c, q in sorted(stocks.items()):
        px = _price(c, pos, day)
        if px <= 0:
            add("medium", "missing_price", c)
            continue
        val = q * px
        stock_value += val
        vcap = STOCK_CAPITAL * MAX_SINGLE_STOCK
        if val > vcap + 1e-6:
            add("high", "stock_target_single_cap",
                "%s value=%.0f > %.0f" % (c, val, vcap))
        ind = inds.get(c, "?")
        by_ind[ind] = by_ind.get(ind, 0.0) + val
        cur_q = int(pos.get(c, {}).get("volume", 0))
        delta = abs(q - cur_q) * px
        if delta > MAX_ORDER + 1e-6:
            add("medium", "estimated_order_gt_100k",
                "%s delta_value=%.0f (model must split)" % (c, delta))
    for ind, val in by_ind.items():
        cap = STOCK_CAPITAL * MAX_INDUSTRY_STOCK
        if val > cap + 1e-6:
            add("high", "stock_industry_cap",
                "%s value=%.0f > %.0f" % (ind, val, cap))
    if stock_value > STOCK_CAPITAL + 1e-6:
        add("high", "stock_leg_over_capital",
            "%.0f > %.0f" % (stock_value, STOCK_CAPITAL))

    cb_value = 0.0
    for c, q in sorted(cb.items()):
        px = _price(c, pos, day)
        if px <= 0:
            add("medium", "missing_price", c)
            continue
        val = q * px
        cb_value += val
        cur_q = int(pos.get(c, {}).get("volume", 0))
        delta = abs(q - cur_q) * px
        if delta > MAX_ORDER + 1e-6:
            add("high", "cb_estimated_order_gt_100k",
                "%s delta=%.0f" % (c, delta))
    if cb_value > TOTAL_CAPITAL * MAX_CB_SLEEVE + 1e-6:
        add("high", "cb_sleeve_cap",
            "%.0f > %.0f" % (cb_value, TOTAL_CAPITAL * MAX_CB_SLEEVE))

    actual_cb = {c: v for c, v in pos.items()
                 if c.startswith(CB_PREFIXES)}
    actual_cb_mv = sum(v.get("market_value", 0.0)
                       for v in actual_cb.values())
    if actual_cb_mv > TOTAL_CAPITAL * MAX_CB_SLEEVE + 1e-6:
        add("high", "actual_cb_sleeve_cap",
            "%.0f > %.0f" % (actual_cb_mv, TOTAL_CAPITAL * MAX_CB_SLEEVE))
    for c, v in pos.items():
        if v.get("volume", 0) < 0:
            add("high", "negative_position", "%s=%s" % (c, v["volume"]))
    if (ROOT / "logs" / "manual_exec_lock.json").exists():
        add("medium", "manual_exec_lock_present", "execution locked")

    return {
        "as_of": datetime.now().isoformat(timespec="seconds"),
        "snapshot_ts": snap.get("ts"), "snapshot_date": day,
        "ok": not any(f["severity"] == "high" for f in findings),
        "findings": findings,
        "stock_target_value": round(stock_value, 2),
        "cb_target_value": round(cb_value, 2),
        "actual_cb_mv": round(actual_cb_mv, 2),
        "limits": {"stock_capital": STOCK_CAPITAL,
                   "cb_capital": CB_CAPITAL,
                   "single_stock_pct": MAX_SINGLE_STOCK,
                   "industry_stock_pct": MAX_INDUSTRY_STOCK,
                   "cb_sleeve_pct": MAX_CB_SLEEVE,
                   "max_order": MAX_ORDER},
    }


def main() -> int:
    rep = build()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    day = str(rep.get("snapshot_date", "missing")).replace("-", "")
    jp = OUT_DIR / ("risk_precheck_%s.json" % day)
    mp = OUT_DIR / ("risk_precheck_%s.md" % day)
    jp.write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n",
                  encoding="utf-8")
    lines = ["# 交易前风控预检 %s" % rep.get("snapshot_ts"), "",
             "- ok: `%s`" % rep.get("ok"),
             "- stock_target_value=%s cb_target_value=%s actual_cb_mv=%s" % (
                 rep.get("stock_target_value"), rep.get("cb_target_value"),
                 rep.get("actual_cb_mv")), ""]
    for f in rep.get("findings") or []:
        lines.append("- [%s] %s: %s" % (
            f["severity"], f["code"], f["detail"]))
    mp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    STATE.write_text(json.dumps({
        "ts": rep.get("as_of"), "date": rep.get("snapshot_date"),
        "ok": rep.get("ok"), "high_n": sum(
            1 for f in rep.get("findings") or [] if f["severity"] == "high"),
        "report": str(jp),
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(mp)
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
