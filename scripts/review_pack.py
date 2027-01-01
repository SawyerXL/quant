#!/usr/bin/env python3
# coding: utf-8
"""Read-only review pack for human-only decisions.

Collects the three queues that are waiting on a human:
  1. research_pipeline hypotheses stuck at `testing` with no decision;
  2. evolution_ledger candidates that are still unaccepted;
  3. conclusions flagged `needs_review` by data writes.

This script never writes to the pipeline ledger, evolution ledger or
conclusion review state. It only snapshots them next to current health /
weekly-quality evidence so a human can decide without querying five files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_pipeline import load_state  # noqa: E402


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _sha256(path: Path) -> str | None:
    if not path.exists() or not path.is_file():
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _latest_weekly(root: Path) -> tuple[Path | None, dict | None]:
    files = list((root / "logs").glob("weekly_data_quality_*.json"))
    if not files:
        return None, None
    p = max(files, key=lambda x: (x.stat().st_mtime, x.name))
    return p, _read_json(p)


def _weekly_fails(doc: dict | None) -> list[dict]:
    out = []
    if not doc:
        return out
    for dom in doc.get("domains", []):
        for item in dom.get("items", []):
            if not item.get("ok", True):
                out.append({"domain": dom.get("domain"), "check": item.get("check"),
                            "detail": item.get("detail")})
    return out


def _latest_run_result(h: dict) -> dict:
    runs = h.get("runs") or []
    if not runs:
        return {}
    return runs[-1].get("result") or {}


def _hypothesis_summary(h: dict) -> dict:
    res = _latest_run_result(h)
    runs = h.get("runs") or []
    last_run = runs[-1] if runs else {}
    crit = res.get("criteria_eval") or {}
    return {
        "id": h.get("id"),
        "title": h.get("title"),
        "stage": h.get("stage"),
        "decision": h.get("decision"),
        "source": h.get("source"),
        "registered_at": h.get("registered_at"),
        "multiple_testing_n": res.get("multiple_testing_n",
                                      h.get("registration", {}).get("multiple_testing_n")),
        "data_as_of": res.get("data_as_of", last_run.get("data_as_of")),
        "verdict_suggested": res.get("verdict_suggested"),
        "criteria_eval": crit,
        "criteria_failed": sorted(k for k, v in crit.items() if v is False),
        "criteria_passed": sorted(k for k, v in crit.items() if v is True),
        "artifact": last_run.get("artifact"),
        "artifact_sha256": last_run.get("artifact_sha256"),
        "is": res.get("is"),
        "oos": res.get("oos"),
        "all": res.get("all"),
        "counts": res.get("counts"),
        "cost_sensitivity_oos": res.get("cost_sensitivity_oos"),
        "yearly_net_mean": res.get("yearly_net_mean"),
        "registration_criteria": h.get("registration", {}).get("criteria"),
        "registration_kill": h.get("registration", {}).get("kill_criteria"),
        "registered_mde": h.get("registration", {}).get("mde"),
    }


def _evolution_summary(rows: list[dict]) -> list[dict]:
    latest: dict[str, dict] = {}
    for r in rows:
        cid = r.get("candidate_id")
        if not cid:
            continue
        prev = latest.get(cid)
        d = r.get("data") or {}
        latest[cid] = {
            "id": cid,
            "event": r.get("event"),
            "actor": r.get("actor"),
            "ts": r.get("ts"),
            "status": d.get("status"),
            "priority": d.get("priority"),
            "layer": d.get("layer"),
            "title": d.get("title"),
            "evidence": d.get("evidence") or [],
            "proposed_action": d.get("proposed_action"),
            "source": d.get("source"),
            "previous_event": prev.get("event") if prev else None,
        }
    return sorted(latest.values(),
                  key=lambda x: ({"P1": 0, "P2": 1, "P3": 2}.get(x.get("priority"), 9),
                                 x.get("layer") or "", x.get("id") or ""))


def _conclusion_summary(review_state: dict, deps_doc: dict) -> list[dict]:
    titles = {c.get("id"): c for c in (deps_doc or {}).get("conclusions", [])}
    out = []
    for cid, st in (review_state or {}).items():
        if not st.get("needs_review"):
            continue
        reasons = st.get("reasons") or []
        last = reasons[-1] if reasons else {}
        meta = titles.get(cid, {})
        out.append({
            "id": cid,
            "title": meta.get("title"),
            "status": meta.get("status"),
            "needs_review": True,
            "n_reasons": len(reasons),
            "last_reason": last,
            "last_scope_ts": last.get("scope_ts"),
            "last_source": last.get("source"),
            "last_kind": last.get("kind"),
            "last_scope_range": last.get("scope_range"),
            "last_dep": last.get("dep"),
        })
    return sorted(out, key=lambda x: (x.get("last_scope_ts") or "", x["id"]), reverse=True)


def _hypothesis_md(h: dict) -> list[str]:
    hid = h["id"]
    oos = h.get("oos") or {}
    is_ = h.get("is") or {}
    cost = h.get("cost_sensitivity_oos") or {}
    lines = [f"### {hid} — {h.get('title')}", ""]
    lines.append(f"- N={h.get('multiple_testing_n')}；阶段={h.get('stage')}；"
                 f"decision={h.get('decision')}；data_as_of={h.get('data_as_of')}")
    lines.append(f"- 结果字段 verdict_suggested={h.get('verdict_suggested') or '未提供'}")
    lines.append(f"- artifact: `{h.get('artifact')}` "
                 f"sha256={str(h.get('artifact_sha256'))[:16]}…")
    if h.get("criteria_eval"):
        lines.append(f"- 判据未通过项: {', '.join(h.get('criteria_failed') or []) or '无'}")
    else:
        lines.append("- 判据未通过项: 结果未提供 criteria_eval，需人工按预注册判据逐条判读")
    if hid == "H20261227_box_breakout":
        n = oos.get("net20_ew") or {}
        nm = oos.get("net20_matched") or {}
        n30 = oos.get("net30_ew") or {}
        in_ = is_.get("net20_ew") or {}
        lines.append(
            f"- IS net20_ew: 事件均值 {in_.get('mean_event', 0)*100:.3f}%/事件，"
            f"t_day={in_.get('t_day', 0):.2f}，n={in_.get('n')}，日数={in_.get('n_days')}")
        lines.append(
            f"- OOS net20_ew: 事件均值 {n.get('mean_event', 0)*100:.3f}%/事件，"
            f"t_day={n.get('t_day', 0):.2f}，n={n.get('n')}，日数={n.get('n_days')}，"
            f"胜率={n.get('win_rate', 0)*100:.1f}%")
        lines.append(
            f"- OOS net20_matched: 事件均值 {nm.get('mean_event', 0)*100:.3f}%，"
            f"t_day={nm.get('t_day', 0):.2f}；OOS net30_ew: "
            f"{n30.get('mean_event', 0)*100:.3f}%")
        lines.append(f"- MDE gate={h.get('criteria_eval', {}).get('mde_gate', 0)*100:.3f}%")
    elif hid == "H20261227_shortline_video_proxy":
        lines.append(
            f"- IS: 净均值 {is_.get('mean_net', 0)*100:.3f}%/笔，"
            f"t_day_net={is_.get('t_day_net', 0):.2f}，n={is_.get('n')}")
        lines.append(
            f"- OOS: 净均值 {oos.get('mean_net', 0)*100:.3f}%/笔，"
            f"t_day_net={oos.get('t_day_net', 0):.2f}，n={oos.get('n')}，"
            f"日数={oos.get('n_days')}，胜率={oos.get('win_rate_net', 0)*100:.1f}%")
        lines.append(
            f"- OOS 超额(净): {oos.get('mean_excess_net', 0)*100:.3f}%，"
            f"t_day_excess={oos.get('t_day_excess_net', 0):.2f}；"
            f"剔除top5%后净均值={oos.get('trimmed_top5pct_mean_net', 0)*100:.3f}%")
        lines.append(
            f"- 盈亏比={oos.get('payoff_win_loss', 0):.2f}，"
            f"PF={oos.get('profit_factor', 0):.2f}；成本敏感性 OOS={cost}")
        ym = h.get("yearly_net_mean") or {}
        if ym:
            lines.append("- 年度净均值: " + ", ".join(
                f"{y}:{v*100:.2f}%" for y, v in sorted(ym.items())))
    elif hid == "H20261227_cb_conversion_arb":
        lines.append(
            f"- IS: 净均值 {is_.get('mean_net_event', 0)*100:.3f}%/事件，"
            f"t_day={is_.get('t_day_net', 0):.2f}，n={is_.get('n')}")
        lines.append(
            f"- OOS: 净均值 {oos.get('mean_net_event', 0)*100:.3f}%/事件，"
            f"t_day={oos.get('t_day_net', 0):.2f}，n={oos.get('n')}，"
            f"日数={oos.get('n_days')}，胜率={oos.get('win_rate_net', 0)*100:.1f}%")
        lines.append(
            f"- OOS 剔除top5%后={oos.get('trimmed_top5pct_mean_net', 0)*100:.3f}%，"
            f"MDE gate={h.get('criteria_eval', {}).get('mde_gate', 0)*100:.3f}%，"
            f"成本敏感性 OOS={cost}")
        ym = h.get("yearly_net_mean") or {}
        lines.append("- 年度净均值: " + ", ".join(
            f"{y}:{v*100:.2f}%" for y, v in sorted(ym.items())))
    else:
        # Fallback for future hypotheses: no bespoke metric view.
        lines.append("- OOS 关键字段: " + json.dumps(oos, ensure_ascii=False)[:800])
    criteria = h.get("registration_criteria") or []
    if criteria:
        lines.append("- 预注册判据:")
        for c in criteria:
            lines.append(f"  - {c}")
    return lines


def build_pack(root: Path | str = ROOT, now: datetime | None = None) -> dict:
    root = Path(root)
    now = now or datetime.now(timezone.utc)
    ledger = root / "logs" / "research_pipeline.jsonl"
    state = load_state(ledger) if ledger.exists() else {}
    pending = [_hypothesis_summary(h) for h in state.values()
               if h.get("stage") == "testing" and not h.get("decision")]
    pending.sort(key=lambda x: (x.get("multiple_testing_n") or 0, x.get("id") or ""))

    ev_rows = _read_jsonl(root / "logs" / "evolution_ledger.jsonl")
    candidates = [c for c in _evolution_summary(ev_rows)
                  if c.get("event") == "candidate" and not c.get("status")]

    deps_doc = _read_json(root / "logs" / "conclusion_dependencies.json", {}) or {}
    review_state = _read_json(root / "logs" / "conclusion_review_state.json", {}) or {}
    conclusions = _conclusion_summary(review_state, deps_doc)

    weekly_path, weekly_doc = _latest_weekly(root)
    health = _read_json(root / "logs" / "daily_health_line.json", {}) or {}
    hs = health.get("builtin_snapshot") or {}
    sources = [ledger,
               root / "logs" / "evolution_ledger.jsonl",
               root / "logs" / "conclusion_dependencies.json",
               root / "logs" / "conclusion_review_state.json",
               root / "logs" / "daily_health_line.json"]
    if weekly_path:
        sources.append(weekly_path)
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "read_only": True,
        "human_decision_required": True,
        "pending_hypotheses": pending,
        "evolution_candidates": candidates,
        "conclusions_needs_review": conclusions,
        "current_signals": {
            "health_ts": health.get("ts"),
            "health_alerts": health.get("alerts") or [],
            "tunnel": health.get("tunnel"),
            "builtin_snapshot": {
                "status": hs.get("status"), "fresh": hs.get("fresh"),
                "ts": hs.get("ts"), "positions_count": hs.get("positions_count")},
            "daily_recon_ok": (health.get("daily_recon") or {}).get("ok"),
            "basket_sync_ok": (health.get("basket_sync") or {}).get("ok"),
            "weekly_quality_file": str(weekly_path.relative_to(root)) if weekly_path else None,
            "weekly_quality_as_of": weekly_doc.get("as_of") if weekly_doc else None,
            "weekly_quality_fails": _weekly_fails(weekly_doc),
        },
        "sources": [
            {"path": str(p.relative_to(root)) if p.is_relative_to(root) else str(p),
             "sha256": _sha256(p)}
            for p in sources
        ],
    }


def render_markdown(pack: dict) -> str:
    sig = pack["current_signals"]
    lines = [
        "# 待人工审阅包（只读）",
        "",
        f"- 生成时间: {pack['generated_at']}",
        "- 性质: **只读汇编；不替人类做 decide / accept / 清 flags**",
        f"- 当前健康行: ts={sig.get('health_ts')}，alerts={len(sig.get('health_alerts') or [])}，"
        f"tunnel={sig.get('tunnel')}，daily_recon_ok={sig.get('daily_recon_ok')}，"
        f"basket_sync_ok={sig.get('basket_sync_ok')}",
        f"- 最新周检: {sig.get('weekly_quality_file')}（as_of={sig.get('weekly_quality_as_of')}，"
        f"FAIL={len(sig.get('weekly_quality_fails') or [])}）",
        "",
        "## 1. 研究流水线：待人类 decide 的假设",
        "",
    ]
    if not pack["pending_hypotheses"]:
        lines.append("（无）")
    for h in pack["pending_hypotheses"]:
        lines.extend(_hypothesis_md(h))
        lines.append("")
        lines.append("人类决定命令（示例，需人类本人执行）：")
        lines.append("```bash")
        lines.append(
            f".venv/bin/python scripts/research_pipeline.py decide --id {h['id']} "
            f"--verdict <passed|failed|closed|suggestive|underpowered> "
            f"--by <人类> --criteria-met <true|false> "
            f"--notes \"<依据预注册判据的人工判读>\"")
        lines.append("```")
        lines.append("")

    lines.append("## 2. 工程自进化候选")
    lines.append("")
    lines.append("| ID | 优先级 | 层 | 事件 | 标题 | 证据 |")
    lines.append("|---|---|---|---|---|---|")
    for c in pack["evolution_candidates"]:
        ev = "; ".join(str(x) for x in (c.get("evidence") or []))[:220]
        title = str(c.get("title") or "").replace("|", "\\|")
        ev = ev.replace("|", "\\|")
        lines.append(f"| {c.get('id')} | {c.get('priority')} | {c.get('layer')} | "
                     f"{c.get('event')} | {title} | {ev} |")
    if not pack["evolution_candidates"]:
        lines.append("| — | — | — | — | （无） | — |")
    lines.append("")
    lines.append(f"说明：台账原始候选状态均为 event=candidate；"
                 f"当前周检 FAIL={len(sig.get('weekly_quality_fails') or [])}、"
                 f"健康行 alerts={len(sig.get('health_alerts') or [])}（见下），"
                 f"不代表候选已关闭，需人类逐项 accept/retire。")
    lines.append("")

    lines.append("## 3. 写库后待复核结论")
    lines.append("")
    lines.append("| 结论ID | 标题 | 状态 | 原因数 | 最近写库 | 来源 | 范围 | 依赖 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for c in pack["conclusions_needs_review"]:
        title = str(c.get("title") or "").replace("|", "\\|")
        dep = str(c.get("last_dep") or "").replace("|", "\\|")[:100]
        rng = c.get("last_scope_range") or []
        rng_s = f"{rng[0]}~{rng[1]}" if len(rng) == 2 else str(rng)
        lines.append(f"| {c.get('id')} | {title} | {c.get('status')} | "
                     f"{c.get('n_reasons')} | {c.get('last_scope_ts')} | "
                     f"{c.get('last_source')} | {rng_s} | {dep} |")
    if not pack["conclusions_needs_review"]:
        lines.append("| — | — | — | — | — | — | — | — |")
    lines.append("")

    lines.append("## 4. 当前健康行告警（用于对照上面队列）")
    lines.append("")
    alerts = sig.get("health_alerts") or []
    if alerts:
        for a in alerts:
            lines.append(f"- {a}")
    else:
        lines.append("- （无）")
    lines.append("")

    lines.append("## 5. 数据来源指纹")
    lines.append("")
    for s in pack["sources"]:
        lines.append(f"- `{s['path']}` sha256={s['sha256']}")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--date", default=None, help="输出文件名日期 YYYYMMDD；默认今天")
    a = ap.parse_args(argv)
    root = Path(a.root)
    pack = build_pack(root)
    out_dir = Path(a.out_dir) if a.out_dir else root / "reports" / "desk"
    out_dir.mkdir(parents=True, exist_ok=True)
    day = a.date or datetime.now().strftime("%Y%m%d")
    jp = out_dir / f"review_pack_{day}.json"
    mp = out_dir / f"review_pack_{day}.md"
    jp.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")
    mp.write_text(render_markdown(pack), encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "pending_hypotheses": len(pack["pending_hypotheses"]),
        "evolution_candidates": len(pack["evolution_candidates"]),
        "conclusions_needs_review": len(pack["conclusions_needs_review"]),
        "json": str(jp), "md": str(mp),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
