#!/usr/bin/env python3
# coding: utf-8
"""Read the built-in QMT snapshot artifact (logs/qmt_snapshot_latest.json).

Why: the external xtquant snapshot chain is frozen; the supported path is
model_p2_snapshot_ready.py -> QMT client log -> qmt_snapshot_from_log.py.
Health line and reconcile consume this artifact and keep the legacy
qmt_positions_latest.json as history only.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional


def _float(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _int(v: Any) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def normalize_positions(raw: Any) -> Dict[str, Dict[str, Any]]:
    """Normalize both built-in list rows and legacy dict rows to dicts."""
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return out
    for code, v in raw.items():
        c = str(code).split(".")[0]
        if isinstance(v, (list, tuple)) and v:
            out[c] = {
                "volume": _int(v[0]),
                "can_use": _int(v[1]) if len(v) > 1 else _int(v[0]),
                "cost_price": _float(v[2]) if len(v) > 2 else 0.0,
                "market_value": _float(v[3]) if len(v) > 3 else 0.0,
                "last_price": _float(v[4]) if len(v) > 4 else 0.0,
            }
        elif isinstance(v, dict):
            out[c] = {
                "volume": _int(v.get("volume", 0)),
                "can_use": _int(v.get("can_use", v.get("volume", 0))),
                "cost_price": _float(v.get("cost_price", 0)),
                "market_value": _float(v.get("market_value", 0)),
                "last_price": _float(v.get("last_price", 0)),
            }
    return out


def load_builtin_snapshot(path: Any, expected_date: Optional[str] = None,
                          now: Optional[datetime] = None) -> Dict[str, Any]:
    """Parse a qmt_snapshot_latest.json artifact and judge freshness.

    expected_date: latest trading day (YYYY-MM-DD). A snapshot dated before
    it is stale even if the file was parsed recently.
    """
    p = Path(path)
    now = now or datetime.now()
    res: Dict[str, Any] = {
        "status": "missing", "path": str(p), "fresh": False,
        "expected_date": expected_date, "ts": None, "parsed_at": None,
        "source_log": None, "account": None, "positions": {},
        "orders": [], "positions_count": 0, "orders_count": 0,
        "negative_positions": {}, "age_hours": None, "error": None,
        "snapshot": None,
    }
    if not p.exists():
        res["error"] = "snapshot file missing"
        return res
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        res["status"] = "error"
        res["error"] = f"read/parse failed: {exc}"
        return res
    snap = data.get("snapshot") if isinstance(data, dict) else None
    if not isinstance(snap, dict):
        res["status"] = "error"
        res["error"] = "missing snapshot object"
        return res
    ts = str(snap.get("ts") or "")
    try:
        ts_dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        res["status"] = "error"
        res["error"] = f"invalid snapshot ts: {ts!r}"
        return res

    positions = normalize_positions(snap.get("positions"))
    orders = snap.get("orders") if isinstance(snap.get("orders"), list) else []
    acct_raw = snap.get("account") if isinstance(snap.get("account"), dict) else {}
    account = {
        "total_assets": _float(acct_raw.get("total", acct_raw.get("total_assets", 0))),
        "cash": _float(acct_raw.get("cash", 0)),
        "market_value": _float(acct_raw.get("market", acct_raw.get("market_value", 0))),
    }
    for k in ("asset_balance", "balance", "frozen_cash",
              "frozen_commission", "position_profit",
              "buy_wait_money", "sell_wait_money", "entrust_asset",
              "assure_asset", "total_debit", "fetch_balance", "commission",
              "curr_margin",
              "pre_balance", "init_balance", "frozen_margin", "stock_value",
              "fund_value", "loan_value", "today_buy_balance",
              "today_sell_balance", "cash_in"):
        if k in acct_raw:
            account[k] = (None if acct_raw[k] is None else _float(acct_raw[k]))
    # V4 debug snapshot stores m_dCurrMargin under all_numeric; expose it when
    # the compact field is absent so reconciliation can use QMT's own formula.
    if "curr_margin" not in account:
        dbg = acct_raw.get("all_numeric") if isinstance(acct_raw.get("all_numeric"), dict) else {}
        if "m_dCurrMargin" in dbg:
            account["curr_margin"] = _float(dbg.get("m_dCurrMargin"))
    negatives = {c: row["volume"] for c, row in positions.items()
                 if row["volume"] < 0}
    age_h = (now - ts_dt).total_seconds() / 3600.0
    fresh_flag = True
    if expected_date and ts_dt.strftime("%Y-%m-%d") < str(expected_date):
        fresh_flag = False
    res.update({
        "status": "ok" if fresh_flag else "stale",
        "fresh": fresh_flag,
        "ts": ts,
        "parsed_at": data.get("parsed_at"),
        "source_log": data.get("source_log"),
        "account": account,
        "positions": positions,
        "orders": orders,
        "positions_count": len(positions),
        "orders_count": len(orders),
        "negative_positions": negatives,
        "age_hours": round(age_h, 2),
        "error": None,
        "snapshot": snap,
    })
    return res


def freshness_alert(snap: Dict[str, Any]) -> Optional[str]:
    """Return an alert string when the built-in snapshot is not fresh."""
    if snap.get("fresh"):
        return None
    status = snap.get("status")
    if status == "missing":
        return "内置快照缺失: logs/qmt_snapshot_latest.json (内置模型未运行或未产出)"
    if status == "stale":
        return (f"内置快照陈旧: ts={snap.get('ts')} "
                f"< 上一交易日{snap.get('expected_date')}")
    return f"内置快照异常: {snap.get('error') or status}"
