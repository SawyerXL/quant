#!/usr/bin/env python3
# coding: utf-8
"""Week-end desk review (read-only, China A-share calendar).

Summarizes the completed week's market move, portfolio/reconciliation state,
health alerts, research/review queues, data quality/lineage, news coverage,
calendar coverage and next-week actions. It is the weekend counterpart of the
daily desk brief and never edits state or places orders.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))


def _read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def week_market(study_csv: Path, asof: date | None = None) -> dict:
    """Return market summary for the week containing the latest or asof row."""
    if not study_csv.exists():
        return {"status": "missing"}
    try:
        with study_csv.open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "error": str(e)[:120]}
    if not rows:
        return {"status": "missing"}
    rows = [r for r in rows if str(r.get("date", ""))[:10]]
    if asof:
        rows = [r for r in rows if str(r.get("date", ""))[:10] <= asof.isoformat()]
    if not rows:
        return {"status": "missing"}
    rows.sort(key=lambda r: str(r.get("date"))[:10])
    last = rows[-1]
    last_day = date.fromisoformat(str(last["date"])[:10])
    week_start = last_day - timedelta(days=last_day.weekday())
    prior = [r for r in rows if str(r.get("date"))[:10] < week_start.isoformat()]
    week_rows = [r for r in rows if str(r.get("date"))[:10] >= week_start.isoformat()]
    base_row = prior[-1] if prior else week_rows[0]
    def f(r, k):
        try:
            return float(r.get(k))
        except (TypeError, ValueError):
            return None
    def ret(k):
        a, b = f(base_row, k), f(last, k)
        return None if a in (None, 0) or b is None else round((b / a - 1) * 100, 2)
    return {
        "status": "ok",
        "week_start": week_start.isoformat(),
        "week_end": str(last["date"])[:10],
        "n_trading_days": len(week_rows),
        "dates": [str(r["date"])[:10] for r in week_rows],
        "sh_close": f(last, "sh000001_close"),
        "sh_week_pct": ret("sh000001_close"),
        "sh_ma200_dist": f(last, "sh000001_ma200_dist_pct"),
        "sh_vol20": f(last, "sh000001_vol20_ann"),
        "csi800_close": f(last, "csi800_close"),
        "csi800_week_pct": ret("csi800_close"),
        "csi800_ma200_dist": f(last, "csi800_ma200_dist_pct"),
        "star50_close": f(last, "star50_close"),
        "star50_week_pct": ret("star50_close"),
        "star50_ma200_dist": f(last, "star50_ma200_dist_pct"),
        "last_day_pct": f(last, "sh000001_pct"),
        "last_breadth_up": f(last, "breadth_up_pct"),
        "last_breadth_median": f(last, "breadth_median_pct"),
        "last_breadth_lt_neg1": f(last, "breadth_lt_neg1_pct"),
        "last_up_limit": f(last, "up_limit"),
        "last_down_limit": f(last, "down_limit"),
        "last_up_limit_nonst": f(last, "up_limit_nonst"),
        "last_down_limit_nonst": f(last, "down_limit_nonst"),
    }


def _next_trade_days(root: Path, start: date, n: int = 5) -> list[str]:
    try:
        import pandas as pd
        df = pd.read_parquet(root / "data_store" / "meta" / "trade_calendar.parquet")
        col = "trade_date" if "trade_date" in df.columns else df.columns[0]
        ds = sorted(str(x)[:10] for x in df[col] if str(x)[:10] >= start.isoformat())
        return ds[:n]
    except Exception:
        return []


def _lineage_summary(root: Path) -> dict:
    files = sorted((root / "data_store" / "meta" / "lineage").glob("daily_*.jsonl"))
    if not files:
        return {"status": "missing", "note": "forward tagging starts next trading-day update"}
    p = files[-1]
    rows = []
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "error": str(e)[:100], "file": p.name}
    return {"status": "ok", "file": p.name, "batches": len(rows),
            "unknown_source": sum(1 for r in rows if r.get("source") == "unknown"),
            "missing_unit": sum(1 for r in rows if r.get("unit") is None),
            "rows_out": sum(int(r.get("rows_out") or 0) for r in rows)}


def build(root: Path | str = ROOT, asof: date | None = None,
          now: datetime | None = None) -> dict:
    root = Path(root)
    now = now or datetime.now()
    asof = asof or date.today()
    mk = week_market(root / "logs" / "market_daily_study.csv", asof=asof)
    health = _read_json(root / "logs" / "daily_health_line.json", {}) or {}
    recon = _read_json(root / "logs" / "daily_recon_state.json", {}) or {}
    comp = _read_json(root / "logs" / "compliance_state.json", {}) or {}
    risk = _read_json(root / "logs" / "risk_precheck_state.json", {}) or {}
    tca = None
    tca_files = sorted((root / "reports" / "desk").glob("tca_*.json"))
    if tca_files:
        tca = _read_json(tca_files[-1], {})
    snap = _read_json(root / "logs" / "qmt_snapshot_latest.json", {}) or {}
    s = snap.get("snapshot") or {}
    acct = s.get("account") or {}
    try:
        positions_n = len(s.get("positions") or {})
    except Exception:
        positions_n = None
    pipeline = []
    try:
        from scripts.research_pipeline import load_state, _stage
        for hid, h in load_state(root / "logs" / "research_pipeline.jsonl").items():
            st = _stage(h)
            if st.startswith("testing") or not str(st).startswith("decided"):
                if not h.get("decision"):
                    pipeline.append({"id": hid, "title": h.get("title"), "stage": st})
    except Exception:
        pass
    review = {}
    try:
        from scripts.review_pack import build_pack
        rp = build_pack(root)
        review = {"pending_hypotheses": len(rp.get("pending_hypotheses") or []),
                  "evolution_candidates": len(rp.get("evolution_candidates") or []),
                  "conclusions_needs_review": len(rp.get("conclusions_needs_review") or [])}
    except Exception:
        pass
    wq = None
    wq_files = sorted((root / "logs").glob("weekly_data_quality_*.json"))
    if wq_files:
        wqd = _read_json(wq_files[-1], {}) or {}
        fails = []
        for dom in wqd.get("domains") or []:
            for it in dom.get("items") or []:
                if not it.get("ok", True):
                    fails.append({"domain": dom.get("domain"), "check": it.get("check"),
                                  "detail": it.get("detail")})
        wq = {"file": wq_files[-1].name, "as_of": wqd.get("as_of"),
              "fails": fails, "n_fails": len(fails)}
    news_state = _read_json(root / "logs" / "news_capture_state.json", {}) or {}
    srcs = news_state.get("sources") or {}
    news = {"ts": news_state.get("ts"),
            "sources_ok": [k for k, v in srcs.items() if v.get("ok")],
            "sources_fail": [k for k, v in srcs.items() if not v.get("ok")]}
    np_files = sorted((root / "logs").glob("news_precheck_*.json"))
    if np_files:
        npd = _read_json(np_files[-1], {}) or {}
        news.update({"precheck_file": np_files[-1].name,
                     "n_material": npd.get("n_material"),
                     "n_policy_hit": npd.get("n_policy_hit"),
                     "feed_incomplete": npd.get("feed_incomplete")})
    cal = {}
    try:
        from scripts.desk_calendar_check import check as cal_check
        cal = cal_check(root / "config" / "desk_calendar.json",
                        "/var/spool/cron/crontabs/root")
    except Exception as e:  # noqa: BLE001
        cal = {"ok": False, "error": str(e)[:100]}
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "report_date": asof.isoformat(),
        "read_only": True,
        "market_week": mk,
        "portfolio": {
            "snapshot_ts": s.get("ts"),
            "positions_n": positions_n,
            "account_total": acct.get("total", acct.get("total_assets")),
            "cash": acct.get("cash"),
            "market_value": acct.get("market", acct.get("market_value")),
            "recon": {k: recon.get(k) for k in ("ts", "date", "ok", "breaks")},
            "compliance": {k: comp.get(k) for k in ("ts", "date", "ok", "high_n")},
            "risk_precheck": {k: risk.get(k) for k in ("ts", "date", "ok", "high_n")},
            "tca": tca,
        },
        "health": {"ts": health.get("ts"), "n_alerts": len(health.get("alerts") or []),
                   "alerts": health.get("alerts") or []},
        "research": {"pending": pipeline, "review_pack": review},
        "data_quality": wq,
        "lineage": _lineage_summary(root),
        "news_coverage": news,
        "calendar": {"ok": cal.get("ok"), "n_missing": cal.get("n_missing"),
                     "missing": cal.get("missing")},
        "next_trade_days": _next_trade_days(root, asof + timedelta(days=1)),
    }


def render_md(b: dict) -> str:
    m = b.get("market_week") or {}
    p = b.get("portfolio") or {}
    lines = [f"# 周末交易台复盘（只读） {b['report_date']}", "",
             f"- 生成时间: {b['generated_at']}",
             "- 性质: 周末复盘/下周准备；只读，不构成交易指令。", ""]
    lines += ["## 1. 本周市场", ""]
    if m.get("status") == "ok":
        lines += [
            f"- 区间: {m['week_start']} → {m['week_end']}（{m['n_trading_days']} 个交易日）",
            f"- 上证: {m['sh_close']}（周 {m['sh_week_pct']:+.2f}%），MA200 {m['sh_ma200_dist']:+.2f}%，vol20 {m['sh_vol20']}",
            f"- CSI800: {m['csi800_close']}（周 {m['csi800_week_pct']:+.2f}%），MA200 {m['csi800_ma200_dist']:+.2f}%",
            f"- 科创50: {m['star50_close']}（周 {m['star50_week_pct']:+.2f}%），MA200 {m['star50_ma200_dist']:+.2f}%",
            f"- 最后交易日: 上证 {m['last_day_pct']:+.2f}%，广度上涨 {m['last_breadth_up']}% / 中位 {m['last_breadth_median']:+.2f}% / 跌超1% {m['last_breadth_lt_neg1']}%，涨停 {m['last_up_limit']:.0f}/跌停 {m['last_down_limit']:.0f}",
        ]
    else:
        lines.append(f"- 市场数据缺失: {m}")
    lines += ["", "## 2. 组合/中后台状态", "",
              f"- 快照: ts={p.get('snapshot_ts')}，持仓 {p.get('positions_n')} 只，总资产 {p.get('account_total')}，现金 {p.get('cash')}，市值 {p.get('market_value')}",
              f"- 每日对账: {json.dumps(p.get('recon'), ensure_ascii=False)}",
              f"- 合规: {json.dumps(p.get('compliance'), ensure_ascii=False)}",
              f"- 风控预检: {json.dumps(p.get('risk_precheck'), ensure_ascii=False)}",
              f"- TCA: {json.dumps(p.get('tca'), ensure_ascii=False)[:400]}"]
    lines += ["", "## 3. 健康行告警", ""]
    lines += [f"- {a}" for a in (b.get("health", {}).get("alerts") or [])] or ["- 无"]
    lines += ["", "## 4. 研究与人工队列", "",
              f"- 研究流水线待决: {len((b.get('research') or {}).get('pending') or [])} 条"]
    for h in (b.get("research") or {}).get("pending") or []:
        lines.append(f"  - {h['id']}: {h['title']} ({h['stage']})")
    lines.append(f"- 审阅包: {json.dumps((b.get('research') or {}).get('review_pack') or {}, ensure_ascii=False)}")
    wq = b.get("data_quality") or {}
    lines += ["", "## 5. 数据质量 / 血缘 / 消息覆盖 / 日历", "",
              f"- 周检: {wq.get('file')} as_of={wq.get('as_of')} FAIL={wq.get('n_fails')}",
              f"- 日线血缘: {json.dumps(b.get('lineage') or {}, ensure_ascii=False)}",
              f"- 消息源覆盖: {json.dumps(b.get('news_coverage') or {}, ensure_ascii=False)}",
              f"- 日历覆盖: {json.dumps(b.get('calendar') or {}, ensure_ascii=False)}",
              f"- 下一批交易日: {', '.join(b.get('next_trade_days') or [])}"]
    lines += ["", "## 6. 下周准备（A股时间）", "",
              "- 周一 07:03 数据质量 → 09:03 外围快照 → 09:05 gap nowcast → 09:10 QMT 探针 → 09:20 开盘前简报",
              "- 周一 14:25/14:28 信号 → 14:29 风控预检+篮子同步 → 14:30-14:55 QMT 内置模型（P2_SNAPSHOT_V5 + P3/CB SIM 已启用；日期元数据/配置门禁/人工锁 fail-closed）",
              "- 人工事项：研究流水线 decide、周一 09:03 后预测确认/登记；tick采集暂停（券商权限）；真实1M账户/API待解；10条历史结论待复核", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--date", default=None)
    ap.add_argument("--out-dir", default=None)
    a = ap.parse_args(argv)
    root = Path(a.root)
    asof = date.fromisoformat(a.date) if a.date else date.today()
    b = build(root, asof=asof)
    out_dir = Path(a.out_dir) if a.out_dir else root / "reports" / "desk"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = asof.strftime("%Y%m%d")
    jp = out_dir / f"weekly_review_{stamp}.json"
    mp = out_dir / f"weekly_review_{stamp}.md"
    jp.write_text(json.dumps(b, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    mp.write_text(render_md(b), encoding="utf-8")
    print(json.dumps({"ok": True, "md": str(mp), "json": str(jp)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
