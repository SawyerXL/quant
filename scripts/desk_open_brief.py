#!/usr/bin/env python3
# coding: utf-8
"""A-share pre-open desk brief (read-only, 09:20 CST checkpoint).

This is the China-adapted analogue of a Wall Street morning huddle. It only
reads local artifacts written by the 09:03 preopen check, 09:05 gap nowcast,
09:10 QMT probe, previous close market study and night news precheck. It never
places orders or changes state outside its own report/state file.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def is_trading_day(root: Path, day: str) -> bool:
    """Fail-open only if calendar unreadable; explicit calendar wins."""
    try:
        import pandas as pd
        p = root / "data_store" / "meta" / "trade_calendar.parquet"
        df = pd.read_parquet(p)
        col = "trade_date" if "trade_date" in df.columns else df.columns[0]
        d8 = day.replace("-", "")[:8]
        return d8 in {str(x).replace("-", "")[:8] for x in df[col]}
    except Exception:
        return True


def _preopen(root: Path, day: str) -> dict:
    p = root / "logs" / f"preopen_snapshot_{day.replace('-', '')}.json"
    d = _read_json(p)
    if not isinstance(d, dict):
        return {"status": "missing", "path": str(p)}
    def chg(k):
        v = d.get(k) or {}
        return {"chg_pct": v.get("chg_pct"), "last": v.get("last"),
                "date": v.get("date") or v.get("quote_date"),
                "quote_time": v.get("quote_time")}
    return {
        "status": "ok",
        "as_of": d.get("as_of"),
        "trade_date": d.get("trade_date"),
        "errors": d.get("errors") or [],
        "a50": chg("a50"),
        "spx": chg("spx"), "nasdaq": chg("nasdaq"),
        "dow": chg("dow"), "sox": chg("sox"),
        "wti": chg("wti"), "gold": chg("gold"),
        "usdcnh": {"last": (d.get("usdcnh") or {}).get("last")},
        "china_etf": d.get("china_etf") or {},
        "gap_hint": d.get("gap_hint") or {},
    }


def _market_study(root: Path, day: str) -> dict:
    p = root / "logs" / "market_daily_study.csv"
    if not p.exists():
        return {"status": "missing"}
    try:
        with p.open(encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f)
                    if str(r.get("date", ""))[:10] < day]
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "error": str(e)[:120]}
    if not rows:
        return {"status": "missing"}
    r = rows[-1]
    keys = ("sh000001_close", "sh000001_pct", "sh000001_ma200_dist_pct",
            "sh000001_vol20_ann", "sh000001_ret5", "sh000001_ret20",
            "csi800_close", "csi800_pct", "csi800_ma200_dist_pct",
            "star50_close", "star50_pct", "star50_ma200_dist_pct",
            "breadth_up_pct", "breadth_median_pct", "breadth_lt_neg1_pct",
            "up_limit", "down_limit", "up_limit_nonst", "down_limit_nonst")
    return {"status": "ok", "date": str(r.get("date"))[:10],
            **{k: _float(r.get(k)) for k in keys}}


def _news_precheck(root: Path, day: str) -> dict:
    files = sorted((root / "logs").glob("news_precheck_*.json"))
    cand = []
    for p in files:
        stem = p.stem.replace("news_precheck_", "")
        # pre-open brief reads the precheck produced the previous night, not
        # today's 22:48 file (which does not exist yet / would be future).
        if len(stem) == 8 and stem.isdigit() and stem < day.replace("-", ""):
            cand.append((stem, p))
    if not cand:
        return {"status": "missing"}
    stamp, p = cand[-1]
    d = _read_json(p) or {}
    mats = d.get("material") or []
    return {
        "status": "ok", "file": p.name, "news_date": stamp,
        "n_material": d.get("n_material", len(mats)),
        "n_policy_hit": d.get("n_policy_hit", len(d.get("policy_hits") or [])),
        "policy_titles": [str(x.get("title", ""))[:140]
                          for x in (d.get("policy_hits") or [])[:10]],
        "material_titles": [str(x.get("title", ""))[:140] for x in mats[:12]],
    }


def _signals(root: Path) -> dict:
    out = {}
    for label, fn in (("g0", "signal_a_g0.json"),
                      ("g1", "signal_a_g1.json"),
                      ("cb", "signal_cb_latest.json")):
        d = _read_json(root / "data_store" / "meta" / fn) or {}
        out[label] = {
            "signal_date": d.get("signal_date"),
            "holdings_n": len(d.get("holdings") or []),
            "buy_n": len(d.get("buy") or []),
            "sell_n": len(d.get("sell") or []),
            "rebalance": d.get("rebalance"),
        }
    return out


def _snapshot(root: Path) -> dict:
    try:
        from scripts.builtin_snapshot import load_builtin_snapshot
        s = load_builtin_snapshot(root / "logs" / "qmt_snapshot_latest.json")
        return {"status": s.get("status"), "ts": s.get("ts"),
                "positions_count": s.get("positions_count"),
                "orders_count": s.get("orders_count"),
                "negative_positions": s.get("negative_positions")}
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "error": str(e)[:120]}


def build(root: Path | str = ROOT, market_date: str | None = None,
          now: datetime | None = None) -> dict:
    root = Path(root)
    now = now or datetime.now()
    day = market_date or now.strftime("%Y-%m-%d")
    if not is_trading_day(root, day):
        return {"market_date": day, "generated_at": now.isoformat(timespec="seconds"),
                "skipped": "non_trading_day", "read_only": True}
    preopen = _preopen(root, day)
    news = _news_precheck(root, day)
    study = _market_study(root, day)
    health = _read_json(root / "logs" / "daily_health_line.json") or {}
    risk = _read_json(root / "logs" / "risk_precheck_state.json") or {}
    comp = _read_json(root / "logs" / "compliance_state.json") or {}
    recon = _read_json(root / "logs" / "daily_recon_state.json") or {}
    lock = _read_json(root / "logs" / "manual_exec_lock.json") or {}
    sync = _read_json(root / "logs" / "p3_basket_sync_state.json") or {}
    alerts = list(health.get("alerts") or [])
    checklist = []
    if preopen.get("status") != "ok":
        checklist.append({"item": "09:03 preopen snapshot", "ok": False,
                          "detail": "missing"})
    else:
        as_of = str(preopen.get("as_of") or "")
        ok_ts = as_of[:10] == day and as_of[11:16] >= "09:00"
        checklist.append({"item": "09:03 preopen snapshot", "ok": ok_ts,
                          "detail": as_of})
    checklist.append({"item": "night news precheck", "ok": news.get("status") == "ok",
                      "detail": news.get("file") or "missing"})
    checklist.append({"item": "health alerts", "ok": not alerts,
                      "detail": f"{len(alerts)} 条"})
    checklist.append({"item": "risk precheck", "ok": risk.get("ok") is not False,
                      "detail": risk.get("date")})
    checklist.append({"item": "compliance", "ok": comp.get("ok") is not False,
                      "detail": comp.get("date")})
    checklist.append({"item": "daily recon", "ok": recon.get("ok") is not False,
                      "detail": (recon.get("breaks") or [])})
    checklist.append({"item": "manual exec lock", "ok": not bool(lock),
                      "detail": "LOCKED" if lock else "unlocked"})

    next_cp = []
    try:
        cal = _read_json(root / "config" / "desk_calendar.json") or {}
        next_cp = [c for c in cal.get("checkpoints", [])
                   if c.get("days") in ("trading", "daily", "monday")
                   and c.get("time", "") >= now.strftime("%H:%M")]
        next_cp = next_cp[:12]
    except Exception:
        pass

    return {
        "market_date": day,
        "generated_at": now.isoformat(timespec="seconds"),
        "read_only": True,
        "preopen": preopen,
        "news_precheck": news,
        "previous_close": study,
        "signals": _signals(root),
        "health": {"ts": health.get("ts"), "alerts": alerts},
        "risk_precheck": {k: risk.get(k) for k in ("ts", "date", "ok")},
        "compliance": {k: comp.get(k) for k in ("ts", "date", "ok")},
        "daily_recon": {k: recon.get(k) for k in ("ts", "date", "ok", "breaks")},
        "manual_exec_lock": lock,
        "basket_sync": {k: sync.get(k) for k in ("ts", "date", "ok", "skipped")},
        "snapshot": _snapshot(root),
        "checklist": checklist,
        "next_checkpoints": next_cp,
    }


def render_md(b: dict) -> str:
    if b.get("skipped"):
        return f"# A股开盘前交易台简报 {b['market_date']}\n\n- 跳过：{b['skipped']}\n"
    p = b.get("preopen") or {}
    def pc(x):
        v = (x or {}).get("chg_pct")
        return "—" if v is None else f"{v:+.2f}%"
    lines = [
        f"# A股开盘前交易台简报（只读） {b['market_date']}",
        "",
        f"- 生成时间: {b['generated_at']}（A股盘前，不构成下单指令）",
        f"- 09:03 外围快照: {p.get('status')} as_of={p.get('as_of')}",
        f"- A50 {pc(p.get('a50'))} / 标普 {pc(p.get('spx'))} / 纳指 {pc(p.get('nasdaq'))} / 道指 {pc(p.get('dow'))} / SOX {pc(p.get('sox'))}",
        f"- WTI {pc(p.get('wti'))} / 黄金 {pc(p.get('gold'))} / USDCNH {(p.get('usdcnh') or {}).get('last')}",
        f"- gap提示: {json.dumps(p.get('gap_hint') or {}, ensure_ascii=False)}",
        f"- 外围快照错误: {p.get('errors') or []}",
        "",
        "## 隔夜消息预检",
        f"- 文件: {b['news_precheck'].get('file')}；material={b['news_precheck'].get('n_material')}；policy_hit={b['news_precheck'].get('n_policy_hit')}",
    ]
    for t in (b['news_precheck'].get('policy_titles') or [])[:6]:
        lines.append(f"  - [policy] {t}")
    for t in (b['news_precheck'].get('material_titles') or [])[:6]:
        lines.append(f"  - [material] {t}")
    m = b.get("previous_close") or {}
    lines += [
        "", "## 上一交易日市场结构（收盘口径）",
        f"- 日期: {m.get('date')}",
        f"- 上证: {m.get('sh000001_close')} ({m.get('sh000001_pct')}%)；MA200距离 {m.get('sh000001_ma200_dist_pct')}%；vol20 {m.get('sh000001_vol20_ann')}%；ret5 {m.get('sh000001_ret5')}%；ret20 {m.get('sh000001_ret20')}%",
        f"- CSI800: {m.get('csi800_close')} ({m.get('csi800_pct')}%)；科创50: {m.get('star50_close')} ({m.get('star50_pct')}%)",
        f"- 广度: 上涨 {m.get('breadth_up_pct')}% / 中位 {m.get('breadth_median_pct')}% / 跌超1% {m.get('breadth_lt_neg1_pct')}%；涨停 {m.get('up_limit')} / 跌停 {m.get('down_limit')}",
        "", "## 信号/风控/快照状态",
        f"- 信号: {json.dumps(b.get('signals'), ensure_ascii=False)}",
        f"- 风控预检: {json.dumps(b.get('risk_precheck'), ensure_ascii=False)}",
        f"- 合规: {json.dumps(b.get('compliance'), ensure_ascii=False)}",
        f"- 每日对账: {json.dumps(b.get('daily_recon'), ensure_ascii=False)}",
        f"- 内置快照: {json.dumps(b.get('snapshot'), ensure_ascii=False)}",
        f"- 人工锁: {json.dumps(b.get('manual_exec_lock'), ensure_ascii=False)}",
        "", "## 开盘前检查清单",
    ]
    for c in b.get("checklist") or []:
        lines.append(f"- {'✅' if c.get('ok') else '⚠️'} {c.get('item')}: {c.get('detail')}")
    lines += ["", "## 健康告警"]
    lines += [f"- {a}" for a in (b.get('health', {}).get('alerts') or [])] or ["- 无"]
    lines += ["", "## 今日后续检查点（A股时间）"]
    for c in b.get("next_checkpoints") or []:
        lines.append(f"- {c.get('time')} {c.get('script')} ({c.get('role')}) — {c.get('note')}")
    lines += ["", "> 纪律：外盘只改跳空提示，不改收盘方向；本简报不触发交易，QMT内置模型执行受日期元数据闸/配置门禁/人工锁约束（主策略仿真 P3/CB SIM 已于 2027-01-02 按批准启用）。", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--date", default=None)
    a = ap.parse_args(argv)
    root = Path(a.root)
    day = a.date or datetime.now().strftime("%Y-%m-%d")
    b = build(root, day)
    state_p = root / "logs" / "desk_open_state.json"
    state_p.parent.mkdir(parents=True, exist_ok=True)
    if b.get("skipped"):
        state_p.write_text(json.dumps({"ts": b["generated_at"], "date": day,
                                       "skipped": b["skipped"]},
                                      ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "skipped": b["skipped"], "date": day},
                         ensure_ascii=False))
        return 0
    out_dir = root / "reports" / "desk"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = day.replace("-", "")
    jp = out_dir / f"open_brief_{stamp}.json"
    mp = out_dir / f"open_brief_{stamp}.md"
    jp.write_text(json.dumps(b, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    mp.write_text(render_md(b), encoding="utf-8")
    state_p.write_text(json.dumps({
        "ts": b["generated_at"], "date": day, "status": "ok",
        "checklist_ok": all(x.get("ok") for x in b.get("checklist") or []),
        "report": str(mp)}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "md": str(mp), "json": str(jp),
                      "checks_ok": all(x.get("ok") for x in b.get("checklist") or [])},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
