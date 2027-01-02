#!/usr/bin/env python3
# coding: utf-8
"""Daily Middle/Back-Office reconciliation from built-in QMT snapshots.

Checks account arithmetic, position valuation, and day-over-day P&L change
against archived snapshots. Writes reports/recon/ and logs/daily_recon_state.json.
Never places orders; read-only on broker data.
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

ARCHIVE_DIR = ROOT / "logs" / "qmt_snapshot_archive"
OUT_DIR = ROOT / "reports" / "recon"
STATE = ROOT / "logs" / "daily_recon_state.json"
CB_PREFIXES = ("110", "111", "113", "118", "123", "127", "128")


def _read_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _archive_path(day: str) -> Path:
    return ARCHIVE_DIR / ("snapshot_%s.json" % day.replace("-", ""))


def archive_current(payload: dict) -> Path:
    snap = payload.get("snapshot") or {}
    day = str(snap.get("ts", ""))[:10]
    if not day:
        raise ValueError("snapshot ts missing")
    from scripts.qmt_snapshot_from_log import _is_trading_day
    if not _is_trading_day(day):
        return _archive_path(day)  # do not persist weekend/test snapshots into NAV archive
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    p = _archive_path(day)
    if not p.exists():
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
                     encoding="utf-8")
    return p


def _prev_snapshot(day: str):
    if not ARCHIVE_DIR.exists():
        return None, None
    cands = []
    for p in ARCHIVE_DIR.glob("snapshot_*.json"):
        d = p.stem.replace("snapshot_", "")
        ds = "%s-%s-%s" % (d[:4], d[4:6], d[6:8])
        if ds < day:
            cands.append((ds, p))
    if not cands:
        return None, None
    ds, p = sorted(cands)[-1]
    return ds, _read_json(p)


def _signal_stock_target() -> list[str]:
    out = set()
    for g in ("g0", "g1"):
        sig = _read_json(ROOT / "data_store" / "meta" / ("signal_a_%s.json" % g))
        if sig:
            for c in sig.get("holdings") or []:
                out.add(str(c).split(".")[0])
    return sorted(out)


def build() -> dict:
    payload = _read_json(ROOT / "logs" / "qmt_snapshot_latest.json")
    if not payload:
        return {"ok": False, "error": "snapshot_latest missing"}
    snap = payload.get("snapshot") or {}
    day = str(snap.get("ts", ""))[:10]
    if not day:
        return {"ok": False, "error": "snapshot ts missing"}
    archive_current(payload)
    prev_day, prev_payload = _prev_snapshot(day)
    b = load_builtin_snapshot(ROOT / "logs" / "qmt_snapshot_latest.json")
    acct = b.get("account") or {}
    pos = b.get("positions") or {}
    raw_acct = snap.get("account") or {}
    recon_fields = {k: raw_acct.get(k) for k in (
        "asset_balance", "balance", "frozen_cash",
        "frozen_commission", "position_profit",
        "buy_wait_money", "sell_wait_money", "entrust_asset",
        "assure_asset", "total_debit", "fetch_balance", "commission",
        "curr_margin",
        "pre_balance", "init_balance", "frozen_margin", "stock_value",
        "fund_value", "loan_value", "today_buy_balance",
        "today_sell_balance", "cash_in") if k in raw_acct}
    if "curr_margin" not in recon_fields and acct.get("curr_margin") is not None:
        recon_fields["curr_margin"] = acct.get("curr_margin")
    breaks = []
    market_vs_margin_gap = None

    mv_sum = round(sum(v.get("market_value", 0.0) for v in pos.values()), 2)
    if abs(mv_sum - acct.get("market_value", 0.0)) > 1.0:
        breaks.append("position_mv_sum %.2f != account.market_value %.2f" % (
            mv_sum, acct.get("market_value", 0.0)))
    cash = acct.get("cash", 0.0)
    market = acct.get("market_value", 0.0)
    curr_margin = acct.get("curr_margin")
    if curr_margin is not None:
        # QMT m_dBalance/m_dPreBalance identity is cash + m_dCurrMargin, not
        # cash + market value. For CBs the two valuation bases differ slightly.
        cm = round(cash + curr_margin, 2)
        market_vs_margin_gap = round(market - curr_margin, 2)
        if abs(cm - acct.get("total_assets", 0.0)) > 0.01:
            breaks.append("cash+curr_margin %.2f != total %.2f (diff %.2f)" % (
                cm, acct.get("total_assets", 0.0),
                cm - acct.get("total_assets", 0.0)))
    else:
        cm = round(cash + market, 2)
        if abs(cm - acct.get("total_assets", 0.0)) > 0.01:
            breaks.append("cash+market %.2f != total %.2f (diff %.2f)" % (
                cm, acct.get("total_assets", 0.0),
                cm - acct.get("total_assets", 0.0)))
    neg = {c: v["volume"] for c, v in pos.items() if v.get("volume", 0) < 0}
    if neg:
        breaks.append("negative_positions %s" % neg)

    unrealized = 0.0
    rows = []
    for c in sorted(pos):
        p = pos[c]
        pnl = (p.get("last_price", 0.0) - p.get("cost_price", 0.0)) * p.get("volume", 0)
        unrealized += pnl
        rows.append({"code": c, "volume": p.get("volume"),
                     "cost": p.get("cost_price"),
                     "last": p.get("last_price"),
                     "mv": p.get("market_value"),
                     "unrealized_pnl": round(pnl, 2)})

    daily = None
    if prev_payload:
        prev = (prev_payload.get("snapshot") or {}).get("account") or {}
        daily = {
            "prev_date": prev_day,
            "total_change": round(acct.get("total_assets", 0.0)
                                  - float(prev.get("total", 0.0)), 2),
            "cash_change": round(acct.get("cash", 0.0)
                                 - float(prev.get("cash", 0.0)), 2),
            "market_change": round(acct.get("market_value", 0.0)
                                   - float(prev.get("market", 0.0)), 2),
        }
    actual_stock = sorted(c for c in pos if not c.startswith(CB_PREFIXES)
                          and c not in ("511990", "511360"))
    target_stock = _signal_stock_target()
    return {
        "ok": len(breaks) == 0,
        "as_of": datetime.now().isoformat(timespec="seconds"),
        "snapshot_ts": snap.get("ts"),
        "snapshot_date": day,
        "account": acct,
        "account_recon_fields": recon_fields,
        "market_vs_margin_gap": market_vs_margin_gap,
        "positions_count": len(pos),
        "position_mv_sum": mv_sum,
        "unrealized_pnl_sum": round(unrealized, 2),
        "breaks": breaks,
        "daily_change": daily,
        "stock_actual": actual_stock,
        "stock_target": target_stock,
        "stock_extra": sorted(set(actual_stock) - set(target_stock)),
        "stock_missing": sorted(set(target_stock) - set(actual_stock)),
        "positions": rows,
        "limitations": [
            "company actions/dividends/interest not in snapshot",
            "P&L attribution by trade/cash not exact without fills",
            "QMT total = cash + m_dCurrMargin; market_vs_margin_gap is valuation basis difference, not cash loss",
        ],
    }


def main() -> int:
    rep = build()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    day = str(rep.get("snapshot_date", "missing")).replace("-", "")
    jp = OUT_DIR / ("daily_recon_%s.json" % day)
    mp = OUT_DIR / ("daily_recon_%s.md" % day)
    jp.write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n",
                  encoding="utf-8")
    lines = ["# 每日 Middle/Back Office 对账 %s" % rep.get("snapshot_ts"),
             "", "- ok: `%s`" % rep.get("ok"),
             "- account: `%s`" % rep.get("account"),
             "- raw_account_fields: `%s`" % rep.get("account_recon_fields"),
             "- market_vs_margin_gap: `%s`" % rep.get("market_vs_margin_gap"),
             "- positions: %s, mv_sum=%s, unrealized=%s" % (
                 rep.get("positions_count"), rep.get("position_mv_sum"),
                 rep.get("unrealized_pnl_sum")),
             "- breaks: %s" % (rep.get("breaks") or "none"),
             "- daily_change: %s" % rep.get("daily_change"),
             "- stock_extra=%s stock_missing=%s" % (
                 rep.get("stock_extra"), rep.get("stock_missing")),
             "- limitations: %s" % "; ".join(rep.get("limitations") or []),
             ""]
    mp.write_text("\n".join(lines), encoding="utf-8")
    STATE.write_text(json.dumps({
        "ts": rep.get("as_of"), "date": rep.get("snapshot_date"),
        "ok": rep.get("ok"), "breaks": rep.get("breaks"),
        "report": str(jp),
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(mp)
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
