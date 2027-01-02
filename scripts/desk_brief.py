#!/usr/bin/env python3
# coding: utf-8
"""Head-of-Desk read-only daily brief.

Why: mirrors the institutional desk pattern (scanner/monitor/risk -> desk head
-> human approval) using existing deterministic artifacts only. This script
never places orders, never edits state, and only writes reports/desk/.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from builtin_snapshot import load_builtin_snapshot, freshness_alert  # noqa: E402


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _signals() -> dict:
    out = {}
    for label, fn in (("g0", "signal_a_g0.json"),
                      ("g1", "signal_a_g1.json"),
                      ("cb", "signal_cb_latest.json")):
        d = _read_json(ROOT / "data_store" / "meta" / fn) or {}
        out[label] = {
            "signal_date": d.get("signal_date"),
            "regime": d.get("regime"),
            "holdings_n": len(d.get("holdings") or []),
            "capital": d.get("effective_capital", d.get("capital")),
        }
    return out


def _date_only(v) -> str | None:
    if isinstance(v, str):
        s = v.strip()[:10]
    elif hasattr(v, "strftime"):
        s = v.strftime("%Y-%m-%d")
    else:
        return None
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return s
    except ValueError:
        return None


def _pipeline_pending() -> list[dict]:
    p = ROOT / "logs" / "research_pipeline.jsonl"
    if not p.exists():
        return []
    try:
        from scripts.research_pipeline import load_state, _stage
        st = load_state(p)
    except Exception:
        return []
    out = []
    for hid, h in st.items():
        stage = _stage(h)
        if stage.startswith("decided") or stage in (
                "deploy_requested", "deployed", "retired"):
            continue
        out.append({"id": hid, "title": h.get("title", ""),
                    "stage": stage})
    return sorted(out, key=lambda x: x["id"])


def build(as_of: str | None = None) -> dict:
    now = as_of or datetime.now().isoformat(timespec="seconds")
    market = _read_json(ROOT / "logs" / "market_state_forecast.json") or {}
    health = _read_json(ROOT / "logs" / "daily_health_line.json") or {}
    sync = _read_json(ROOT / "logs" / "p3_basket_sync_state.json") or {}
    lock = _read_json(ROOT / "logs" / "manual_exec_lock.json") or {}
    risk = _read_json(ROOT / "logs" / "risk_precheck_state.json") or {}
    compliance = _read_json(ROOT / "logs" / "compliance_state.json") or {}
    recon = _read_json(ROOT / "logs" / "daily_recon_state.json") or {}
    local_alerts = []
    ap = ROOT / "logs" / "alerts_local.jsonl"
    if ap.exists():
        for line in ap.read_text(encoding="utf-8", errors="ignore").splitlines()[-10:]:
            try:
                local_alerts.append(json.loads(line))
            except Exception:
                pass
    expected_date = None
    for cand in (health.get("last_trading_day"), health.get("latest_bar"),
                 market.get("market_date")):
        expected_date = _date_only(cand)
        if expected_date:
            break
    snap = load_builtin_snapshot(
        ROOT / "logs" / "qmt_snapshot_latest.json",
        expected_date=expected_date)
    snap_alert = freshness_alert(snap)

    forecasts = []
    for f in (market.get("forecasts") or [])[:6]:
        forecasts.append({k: f.get(k) for k in (
            "market_date", "event", "p_event", "base_rate", "valid")})
    health_alerts = list(health.get("alerts") or [])
    questions = []
    if health_alerts:
        questions.append(f"健康行有 {len(health_alerts)} 条告警待查看/处置")
    for a in health_alerts:
        if "方向台账只有 auto-base" in a or "方向台账缺下一交易日登记" in a:
            questions.append("下一交易日三层预测需人工登记")
            break
    pending = _pipeline_pending()
    if pending:
        questions.append(f"研究流水线 {len(pending)} 个假设待人审 decide")
    analyst_plan = {"status": "unavailable"}
    try:
        from analyst_overlay_plan_monitor import collect as _ap_collect
        analyst_plan = _ap_collect((now or "")[:10] or None)
    except Exception as e:  # noqa: BLE001
        analyst_plan = {"status": "error", "error": str(e)[:120]}
    if lock:
        questions.append(f"人工执行锁存在: {lock}")
    for label, st in (("风控预检", risk), ("合规监控", compliance),
                      ("每日对账", recon)):
        if st and st.get("ok") is False:
            questions.append(f"{label} 异常: {st.get('report')}")

    brief = {
        "as_of": now,
        "role": "Head-of-Desk read-only brief (no orders)",
        "market": {
            "market_date": market.get("market_date"),
            "features": market.get("features"),
            "forecasts": forecasts,
        },
        "signals": _signals(),
        "basket_sync": {k: sync.get(k) for k in (
            "ts", "date", "ok", "skipped", "error", "signal_dates")},
        "builtin_snapshot": {
            "status": snap.get("status"), "ts": snap.get("ts"),
            "fresh": snap.get("fresh"), "expected_date": snap.get("expected_date"),
            "positions_count": snap.get("positions_count"),
            "orders_count": snap.get("orders_count"),
            "account": snap.get("account"),
            "negative_positions": snap.get("negative_positions"),
            "alert": snap_alert,
        },
        "health": {"ts": health.get("ts"), "alerts_n": len(health_alerts),
                   "alerts": health_alerts},
        "pipeline_pending": pending,
        "analyst_overlay_plan": analyst_plan,
        "manual_exec_lock": lock,
        "risk_precheck": risk,
        "compliance": compliance,
        "daily_recon": recon,
        "local_alerts_recent": local_alerts,
        "decision_queue": questions,
        "note": "本简报只汇总事实，不构成下单指令；任何交易需用户批准。",
    }
    return brief


def render_md(b: dict) -> str:
    lines = [f"# 交易主管简报（只读） {b['as_of']}", ""]
    m = b["market"]
    lines += [f"- 市场日期: {m.get('market_date')}",
              f"- 特征: {json.dumps(m.get('features'), ensure_ascii=False)}"]
    for f in m.get("forecasts") or []:
        lines.append(f"  - 预测 {f.get('event')}: p={f.get('p_event')} "
                     f"(base={f.get('base_rate')}, {f.get('valid')})")
    lines += ["", "## 信号",
              "```json",
              json.dumps(b["signals"], ensure_ascii=False, indent=1),
              "```", "", "## 篮子同步/快照",
              f"- 篮子同步: {json.dumps(b['basket_sync'], ensure_ascii=False)}",
              f"- 内置快照: {json.dumps(b['builtin_snapshot'], ensure_ascii=False)[:600]}",
              "", "## 健康告警"]
    lines += [f"- {a}" for a in b["health"]["alerts"]] or ["- 无"]
    lines += ["", "## 风控/合规/对账状态",
              f"- 风控预检: {json.dumps(b.get('risk_precheck') or {}, ensure_ascii=False)}",
              f"- 合规监控: {json.dumps(b.get('compliance') or {}, ensure_ascii=False)}",
              f"- 每日对账: {json.dumps(b.get('daily_recon') or {}, ensure_ascii=False)}",
              f"- 本地告警最近: {len(b.get('local_alerts_recent') or [])} 条"]
    lines += ["", "## 研究流水线待决"]
    lines += [f"- {x['id']}: {x['title']} ({x['stage']})"
              for x in b["pipeline_pending"]] or ["- 无"]
    ap = b.get("analyst_overlay_plan") or {}
    lines += ["", "## 分析师调低 overlay plan-only",
              f"- status={ap.get('status')} as_of={ap.get('as_of')} "
              f"blacklist_n={ap.get('blacklist_n')} "
              f"overlap={ap.get('overlap_total')} "
              f"fresh={((ap.get('data_freshness') or {}).get('ok'))}"]
    lines += ["", "## 需人工决定/关注"]
    lines += [f"- {q}" for q in b["decision_queue"]] or ["- 无"]
    lines += ["", f"> {b['note']}", ""]
    return "\n".join(lines)


def main() -> int:
    b = build()
    day = b["as_of"][:10].replace("-", "")
    out_dir = ROOT / "reports" / "desk"
    out_dir.mkdir(parents=True, exist_ok=True)
    jp = out_dir / f"desk_brief_{day}.json"
    mp = out_dir / f"desk_brief_{day}.md"
    jp.write_text(json.dumps(b, ensure_ascii=False, indent=1) + "\n",
                  encoding="utf-8")
    mp.write_text(render_md(b), encoding="utf-8")
    print(mp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
