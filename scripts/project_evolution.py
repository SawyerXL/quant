#!/usr/bin/env python3
# coding: utf-8
"""工程自进化闭环（2026-12-27）。

目标：让"整个工程"能从运行信号里持续产生、验证、沉淀改进——但所有
改动都走可审计、人工批准的闭环：
  观察(scan) → 候选(candidate) → 立项(accepted) → 实施(in_progress)
  → 验证(verified) → 沉淀(promoted: runbook/test/gate/skill/doc) → 退役
任何一步失败/驳回都保留在 append-only hash 链台账里，不自动改策略/参数/
配置、不自动下单、不联网。

自动进化只到"发现问题 + 生成候选 + 记录证据"；accept/verify/promote/
approve 必须人类 actor 显式执行。研究假设另走 scripts/research_pipeline.py。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LEDGER_DEFAULT = Path("logs/evolution_ledger.jsonl")
STATUSES = ("candidate", "accepted", "in_progress", "verified",
            "promoted", "rejected", "retired")
EVENTS = {"candidate", "accepted", "implemented", "verified",
          "promoted", "rejected", "retired"}
TARGETS = {"runbook", "test", "gate", "skill", "doc"}
_AGENT = {"", "agent", "llm", "model", "auto", "assistant", "claude",
          "codex", "hermes"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _canon(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def _hash(prev: str, payload: dict) -> str:
    return hashlib.sha256((prev + "|" + _canon(payload)).encode("utf-8")).hexdigest()


def _sha256_file(path: str | Path) -> str | None:
    p = Path(path)
    if not p.exists() or not p.is_file():
        return None
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _human(x: str) -> bool:
    return str(x).strip().lower() not in _AGENT


def _read_raw(path: str | Path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    rows = []
    with p.open(encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except Exception as e:  # noqa: BLE001
                    raise ValueError(f"line {i} bad JSON: {e}") from e
    return rows


def _append(path: str | Path, event: str, cid: str, actor: str,
            data: dict, ts: str | None = None) -> dict:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = _read_raw(p)
    prev = rows[-1].get("hash", "") if rows else ""
    seq = int(rows[-1].get("seq", len(rows))) + 1 if rows else 1
    payload = {"seq": seq, "ts": ts or _now(), "event": event,
               "candidate_id": cid, "actor": str(actor),
               "prev_hash": prev, "data": data}
    payload["hash"] = _hash(prev, payload)
    with p.open("a", encoding="utf-8") as f:
        f.write(_canon(payload) + "\n")
    return payload


def _cid(layer: str, kind: str, key: str) -> str:
    raw = f"{layer}|{kind}|{key}".encode("utf-8")
    return "EV-" + hashlib.sha1(raw).hexdigest()[:8]


def _stage(h: dict) -> str:
    if h.get("retired"):
        return "retired"
    if h.get("promoted"):
        return "promoted"
    if h.get("rejected"):
        return "rejected"
    if h.get("verified"):
        return "verified"
    if h.get("implemented"):
        return "in_progress"
    if h.get("accepted"):
        return "accepted"
    return "candidate"


def _apply(state: dict, ev: dict, errors: list[str] | None = None,
           check: bool = True) -> None:
    def err(msg: str):
        if check and errors is not None:
            errors.append(f"#{ev.get('seq')} {ev.get('candidate_id')} "
                          f"{ev.get('event')}: {msg}")

    event = ev.get("event")
    cid = str(ev.get("candidate_id", ""))
    data = ev.get("data") or {}
    actor = ev.get("actor", "")
    if event not in EVENTS:
        err(f"未知事件 {event}")
        return
    if not cid:
        err("candidate_id 为空")
        return
    if event == "candidate":
        if cid in state:
            err("重复 candidate")
            return
        h = dict(data)
        h["id"] = cid
        h.setdefault("title", "")
        h.setdefault("layer", "general")
        h.setdefault("kind", "improvement")
        h.setdefault("evidence", [])
        h.setdefault("proposed_action", "")
        h["history"] = [ev]
        state[cid] = h
        return
    if cid not in state:
        err("候选不存在")
        return
    h = state[cid]
    cur = _stage(h)
    if event == "accepted":
        if cur != "candidate":
            err(f"只能从 candidate 立项，当前 {cur}")
            return
        if not _human(actor):
            err("accepted 必须人类确认")
            return
        if not str(data.get("notes", "")).strip():
            err("accepted 需要 notes")
            return
        h["accepted"] = {"by": actor, "owner": data.get("owner", ""),
                         "priority": data.get("priority", "P2"),
                         "notes": data.get("notes", ""), "ts": ev.get("ts")}
        h["history"].append(ev)
        return
    if event == "implemented":
        if cur not in ("candidate", "accepted", "in_progress"):
            err(f"只能 candidate/accepted/in_progress 记录实施，当前 {cur}")
            return
        if cur == "candidate":
            err("先 accepted 立项再实施")
            return
        files = data.get("files")
        if not isinstance(files, list) or not files:
            err("implemented 需要非空 files")
            return
        if not str(data.get("notes", "")).strip():
            err("implemented 需要 notes")
            return
        h["implemented"] = {"by": actor, "files": files,
                            "commit": data.get("commit", ""),
                            "notes": data.get("notes", ""),
                            "ts": ev.get("ts")}
        h["history"].append(ev)
        return
    if event == "verified":
        if cur not in ("in_progress", "verified"):
            err(f"只有 in_progress/verified 可验证，当前 {cur}")
            return
        if not _human(actor):
            err("verified 必须人类确认")
            return
        if not str(data.get("evidence", "")).strip():
            err("verified 需要 evidence")
            return
        h.setdefault("verifications", []).append({
            "by": actor, "passed": bool(data.get("passed")),
            "tests_passed": bool(data.get("tests_passed")),
            "evidence": data.get("evidence", ""),
            "notes": data.get("notes", ""), "ts": ev.get("ts"),
        })
        if data.get("passed") is True:
            if not data.get("tests_passed"):
                err("verified passed=True 需要 tests_passed=True")
                return
            h["verified"] = h["verifications"][-1]
        h["history"].append(ev)
        return
    if event == "promoted":
        if cur != "verified":
            err(f"只有 verified 才能沉淀，当前 {cur}")
            return
        if not _human(actor):
            err("promoted 必须人类确认")
            return
        target = data.get("target")
        if target not in TARGETS:
            err(f"target 必须是 {sorted(TARGETS)}")
            return
        if not str(data.get("artifact", "")).strip():
            err("promoted 需要 artifact")
            return
        if not str(data.get("notes", "")).strip():
            err("promoted 需要 notes")
            return
        h["promoted"] = {"by": actor, "target": target,
                         "artifact": data.get("artifact"),
                         "artifact_sha256": data.get("artifact_sha256"),
                         "notes": data.get("notes", ""), "ts": ev.get("ts")}
        h["history"].append(ev)
        return
    if event == "rejected":
        if cur in ("promoted", "retired"):
            err(f"{cur} 不能 rejected")
            return
        if not _human(actor):
            err("rejected 必须人类确认")
            return
        if not str(data.get("reason", "")).strip():
            err("rejected 需要 reason")
            return
        h["rejected"] = {"by": actor, "reason": data.get("reason"),
                         "ts": ev.get("ts")}
        h["history"].append(ev)
        return
    if event == "retired":
        if cur == "retired":
            err("已 retired")
            return
        if not _human(actor):
            err("retired 必须人类确认")
            return
        if not str(data.get("notes", "")).strip():
            err("retired 需要 notes")
            return
        h["retired"] = {"by": actor, "notes": data.get("notes", ""),
                        "ts": ev.get("ts")}
        h["history"].append(ev)
        return


def load_state(path: str | Path = LEDGER_DEFAULT) -> dict:
    state: dict[str, dict] = {}
    for ev in _read_raw(path):
        _apply(state, ev, check=False)
    for h in state.values():
        h["stage"] = _stage(h)
    return state


def audit(path: str | Path = LEDGER_DEFAULT) -> list[str]:
    errors = []
    prev = ""
    state = {}
    for i, ev in enumerate(_read_raw(path), 1):
        if ev.get("seq") != i:
            errors.append(f"行 {i}: seq 不连续")
        if ev.get("prev_hash", "") != prev:
            errors.append(f"行 {i}: prev_hash 断链")
        rec = dict(ev)
        got = rec.pop("hash", None)
        if got != _hash(prev, rec):
            errors.append(f"行 {i}: hash 不匹配")
        _apply(state, ev, errors=errors, check=True)
        prev = ev.get("hash", "")
    return errors


def add_candidate(ledger: str | Path, title: str, layer: str, kind: str,
                  evidence: list[str] | str, proposed_action: str, *,
                  key: str | None = None, source: str = "manual",
                  actor: str = "human", priority: str = "P2") -> dict:
    if not title.strip() or not proposed_action.strip():
        raise ValueError("title/proposed_action 必填")
    evd = evidence if isinstance(evidence, list) else [evidence]
    evd = [str(x) for x in evd if str(x).strip()]
    if not evd:
        raise ValueError("evidence 必填")
    cid = _cid(layer, kind, key or title)
    if cid in load_state(ledger):
        raise ValueError(f"候选已存在: {cid}")
    return _append(ledger, "candidate", cid, actor, {
        "title": title, "layer": layer, "kind": kind,
        "evidence": evd, "proposed_action": proposed_action,
        "priority": priority, "source": source,
    })


def accept(ledger: str | Path, cid: str, by: str, notes: str, *,
           owner: str = "", priority: str = "P2") -> dict:
    state = load_state(ledger)
    if cid not in state:
        raise ValueError(f"候选不存在: {cid}")
    errs: list[str] = []
    rows = _read_raw(ledger)
    seq = int(rows[-1].get("seq", len(rows))) + 1 if rows else 1
    trial = {"seq": seq, "ts": _now(), "event": "accepted",
             "candidate_id": cid, "actor": by,
             "data": {"notes": notes, "owner": owner, "priority": priority}}
    st2 = {k: dict(v) for k, v in state.items()}
    _apply(st2, trial, errors=errs, check=True)
    if errs:
        raise ValueError("; ".join(errs))
    return _append(ledger, "accepted", cid, by,
                   {"notes": notes, "owner": owner, "priority": priority})


def implement(ledger: str | Path, cid: str, by: str, files: list[str],
              notes: str, *, commit: str = "") -> dict:
    state = load_state(ledger)
    if cid not in state:
        raise ValueError(f"候选不存在: {cid}")
    errs: list[str] = []
    rows = _read_raw(ledger)
    seq = int(rows[-1].get("seq", len(rows))) + 1 if rows else 1
    trial = {"seq": seq, "ts": _now(), "event": "implemented",
             "candidate_id": cid, "actor": by,
             "data": {"files": files, "notes": notes, "commit": commit}}
    st2 = {k: dict(v) for k, v in state.items()}
    _apply(st2, trial, errors=errs, check=True)
    if errs:
        raise ValueError("; ".join(errs))
    return _append(ledger, "implemented", cid, by,
                   {"files": files, "notes": notes, "commit": commit})


def verify(ledger: str | Path, cid: str, by: str, evidence: str, *,
           passed: bool = True, tests_passed: bool = True,
           notes: str = "") -> dict:
    state = load_state(ledger)
    if cid not in state:
        raise ValueError(f"候选不存在: {cid}")
    data = {"evidence": evidence, "passed": bool(passed),
            "tests_passed": bool(tests_passed), "notes": notes}
    errs: list[str] = []
    rows = _read_raw(ledger)
    seq = int(rows[-1].get("seq", len(rows))) + 1 if rows else 1
    trial = {"seq": seq, "ts": _now(), "event": "verified",
             "candidate_id": cid, "actor": by, "data": data}
    st2 = {k: dict(v) for k, v in state.items()}
    _apply(st2, trial, errors=errs, check=True)
    if errs:
        raise ValueError("; ".join(errs))
    return _append(ledger, "verified", cid, by, data)


def promote(ledger: str | Path, cid: str, by: str, target: str,
            artifact: str, notes: str) -> dict:
    state = load_state(ledger)
    if cid not in state:
        raise ValueError(f"候选不存在: {cid}")
    data = {"target": target, "artifact": artifact, "notes": notes,
            "artifact_sha256": _sha256_file(artifact)}
    errs: list[str] = []
    rows = _read_raw(ledger)
    seq = int(rows[-1].get("seq", len(rows))) + 1 if rows else 1
    trial = {"seq": seq, "ts": _now(), "event": "promoted",
             "candidate_id": cid, "actor": by, "data": data}
    st2 = {k: dict(v) for k, v in state.items()}
    _apply(st2, trial, errors=errs, check=True)
    if errs:
        raise ValueError("; ".join(errs))
    return _append(ledger, "promoted", cid, by, data)


def reject(ledger: str | Path, cid: str, by: str, reason: str) -> dict:
    state = load_state(ledger)
    if cid not in state:
        raise ValueError(f"候选不存在: {cid}")
    errs: list[str] = []
    rows = _read_raw(ledger)
    seq = int(rows[-1].get("seq", len(rows))) + 1 if rows else 1
    trial = {"seq": seq, "ts": _now(), "event": "rejected",
             "candidate_id": cid, "actor": by,
             "data": {"reason": reason}}
    st2 = {k: dict(v) for k, v in state.items()}
    _apply(st2, trial, errors=errs, check=True)
    if errs:
        raise ValueError("; ".join(errs))
    return _append(ledger, "rejected", cid, by, {"reason": reason})


def retire(ledger: str | Path, cid: str, by: str, notes: str) -> dict:
    state = load_state(ledger)
    if cid not in state:
        raise ValueError(f"候选不存在: {cid}")
    errs: list[str] = []
    rows = _read_raw(ledger)
    seq = int(rows[-1].get("seq", len(rows))) + 1 if rows else 1
    trial = {"seq": seq, "ts": _now(), "event": "retired",
             "candidate_id": cid, "actor": by, "data": {"notes": notes}}
    st2 = {k: dict(v) for k, v in state.items()}
    _apply(st2, trial, errors=errs, check=True)
    if errs:
        raise ValueError("; ".join(errs))
    return _append(ledger, "retired", cid, by, {"notes": notes})


# ── 自动观察：从现有健康/周检/结论台账提取候选 ─────────────────
def _norm_alert(s: str) -> str:
    s = re.sub(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?", "<date>", s)
    s = re.sub(r"\d+(?:\.\d+)?", "N", s)
    return re.sub(r"\s+", " ", s).strip()[:200]


def _layer_of(text: str) -> str:
    t = text.lower()
    if any(k in t for k in ("snapshot", "快照", "ssh", "tunnel", "隧道", "tick")):
        return "ops"
    if any(k in t for k in ("qmt", "负持仓", "002028", "execution")):
        return "execution"
    if any(k in t for k in ("预测", "direction", "forecast", "ledger", "台账")):
        return "prediction"
    if any(k in t for k in ("周检", "日线", "财务", "分红", "数据", "量价")):
        return "data"
    return "general"


def scan(ledger: str | Path = LEDGER_DEFAULT, *,
         logs_dir: str | Path = "logs", now: str | None = None) -> dict:
    """扫描运行信号生成候选；幂等（已有 id 不重复 append）。"""
    L = Path(logs_dir)
    state = load_state(ledger)
    ts = now or _now()
    found: list[dict] = []
    new: list[str] = []

    def add(title, layer, kind, evidence, action, key):
        cid = _cid(layer, kind, key)
        if cid in state or any(x["id"] == cid for x in found):
            return
        found.append({"id": cid, "title": title, "layer": layer, "kind": kind,
                      "evidence": evidence, "proposed_action": action})
        if cid not in state:
            _append(ledger, "candidate", cid, "scan", {
                "title": title, "layer": layer, "kind": kind,
                "evidence": evidence, "proposed_action": action,
                "priority": "P1" if layer in ("execution", "data") else "P2",
                "source": "auto_scan",
            }, ts=ts)
            new.append(cid)

    # 1) daily_health_line alerts
    hp = L / "daily_health_line.json"
    if hp.exists():
        try:
            h = json.loads(hp.read_text(encoding="utf-8"))
            for a in h.get("alerts") or []:
                txt = str(a)
                add("健康行告警: " + txt.replace("\n", " ").replace("|", "/")[:80],
                    _layer_of(txt), "incident", [f"logs/daily_health_line.json: {txt}"],
                    "定位根因（先证据后写入）；可修则补测试/脚本，不可修则登记阻塞",
                    "health:" + _norm_alert(txt))
        except Exception:
            pass

    # 2) latest weekly_data_quality JSON failing items
    wfiles = sorted(L.glob("weekly_data_quality_*.json"))
    if wfiles:
        try:
            w = json.loads(wfiles[-1].read_text(encoding="utf-8"))
            for dom in w.get("domains", []):
                for it in dom.get("items", []):
                    if not it.get("ok"):
                        chk = it.get("check", "")
                        detail = it.get("detail", "")
                        add(f"周检未通过: {dom.get('domain')}/{chk}",
                            "data", "quality_gap",
                            [f"{wfiles[-1].name}: {detail}"],
                            "按周检报告定位；修复前备份+独立源确认+重跑周检",
                            f"weekly:{dom.get('domain')}:{chk}")
        except Exception:
            pass

    # 3) conclusion review flagged items (aggregate)
    cp = L / "conclusion_review_state.json"
    if cp.exists():
        try:
            c = json.loads(cp.read_text(encoding="utf-8"))
            flagged = [k for k, v in c.items()
                       if isinstance(v, dict) and v.get("needs_review")]
            if flagged:
                add(f"结论复核: {len(flagged)} 条结论被数据写入标需复核",
                    "research", "review_debt",
                    ["logs/conclusion_review_state.json: " + ",".join(flagged[:10])],
                    "按 conclusion_deps 清单排序核对；确认无影响或重跑受影响结论",
                    "conclusion_review")
        except Exception:
            pass

    # 4) strategy_guard unknown/watch/retired
    sp = L / "strategy_guard_state.json"
    if sp.exists():
        try:
            sg = json.loads(sp.read_text(encoding="utf-8"))
            bad = []
            for name, rec in (sg.get("strategies") or {}).items():
                st = rec.get("status")
                if st in ("watch", "retired", "unknown"):
                    bad.append(f"{name}:{st}")
            if bad:
                add("策略守护: 有策略处于 watch/retired/unknown",
                    "research", "monitor_gap",
                    ["logs/strategy_guard_state.json: " + ",".join(bad)],
                    "补齐守护指标或确认状态；unknown 需明确度量或退役判定",
                    "strategy_guard")
        except Exception:
            pass

    return {"new": new, "n_found": len(found), "n_new": len(new),
            "candidate_ids": [x["id"] for x in found]}


def write_report(ledger: str | Path = LEDGER_DEFAULT,
                 out: str | Path = "logs/evolution_backlog.md") -> Path:
    st = load_state(ledger)
    lines = ["# 工程自进化台账（自动生成，勿手改）", "",
             f"- as_of: {_now()}",
             f"- 候选总数: {len(st)}；audit_ok={not audit(ledger)}", "",
             "| ID | 状态 | 层 | 优先级 | 标题 | 证据 |",
             "|---|---|---|---|---|---|"]
    for cid, h in sorted(st.items(), key=lambda kv: (kv[1]["stage"], kv[0])):
        ev = "; ".join(str(x) for x in (h.get("evidence") or [])).replace("\n", " ")[:160]
        pr = (h.get("accepted") or {}).get("priority", h.get("priority", ""))
        title = str(h.get("title", "")).replace("\n", " ").replace("|", "/")
        lines.append(f"| {cid} | {h['stage']} | {h.get('layer','')} | {pr} | "
                     f"{title} | {ev.replace('|','/')} |")
    lines += ["", "闭环：scan → candidate → accepted(人) → implemented → "
              "verified(人+测试/证据) → promoted(人, runbook/test/gate/skill/doc)。"]
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def main() -> int:
    ap = argparse.ArgumentParser(description="工程自进化闭环台账")
    ap.add_argument("--ledger", default=str(LEDGER_DEFAULT))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("scan")
    p.add_argument("--logs-dir", default=str(ROOT / "logs"))
    p.add_argument("--report", default="")

    p = sub.add_parser("add")
    p.add_argument("--title", required=True)
    p.add_argument("--layer", default="general")
    p.add_argument("--kind", default="improvement")
    p.add_argument("--evidence", required=True)
    p.add_argument("--proposed-action", required=True)
    p.add_argument("--key", default=None)
    p.add_argument("--priority", default="P2")

    p = sub.add_parser("accept")
    p.add_argument("--id", required=True)
    p.add_argument("--by", required=True)
    p.add_argument("--notes", required=True)
    p.add_argument("--owner", default="")
    p.add_argument("--priority", default="P2")

    p = sub.add_parser("implement")
    p.add_argument("--id", required=True)
    p.add_argument("--by", required=True)
    p.add_argument("--files", required=True)
    p.add_argument("--commit", default="")
    p.add_argument("--notes", required=True)

    p = sub.add_parser("verify")
    p.add_argument("--id", required=True)
    p.add_argument("--by", required=True)
    p.add_argument("--evidence", required=True)
    p.add_argument("--tests-passed", action="store_true")
    p.add_argument("--failed", action="store_true")
    p.add_argument("--notes", default="")

    p = sub.add_parser("promote")
    p.add_argument("--id", required=True)
    p.add_argument("--by", required=True)
    p.add_argument("--target", choices=sorted(TARGETS), required=True)
    p.add_argument("--artifact", required=True)
    p.add_argument("--notes", required=True)

    p = sub.add_parser("reject")
    p.add_argument("--id", required=True)
    p.add_argument("--by", required=True)
    p.add_argument("--reason", required=True)

    p = sub.add_parser("retire")
    p.add_argument("--id", required=True)
    p.add_argument("--by", required=True)
    p.add_argument("--notes", required=True)

    p = sub.add_parser("list")
    p.add_argument("--status", default=None)

    p = sub.add_parser("report")
    p.add_argument("--out", default="logs/evolution_backlog.md")

    sub.add_parser("audit")
    sub.add_parser("summary")

    a = ap.parse_args()
    L = a.ledger
    try:
        if a.cmd == "scan":
            res = scan(L, logs_dir=a.logs_dir)
            out = a.report or str(Path(a.logs_dir) / "evolution_backlog.md")
            write_report(L, out)
            print(json.dumps({**res, "report": out}, ensure_ascii=False))
        elif a.cmd == "add":
            rec = add_candidate(L, a.title, a.layer, a.kind, [a.evidence],
                                a.proposed_action, key=a.key, priority=a.priority)
            print(json.dumps(rec, ensure_ascii=False))
        elif a.cmd == "accept":
            print(json.dumps(accept(L, a.id, a.by, a.notes, owner=a.owner,
                                    priority=a.priority), ensure_ascii=False))
        elif a.cmd == "implement":
            print(json.dumps(implement(L, a.id, a.by,
                                       [x.strip() for x in a.files.split(",") if x.strip()],
                                       a.notes, commit=a.commit),
                             ensure_ascii=False))
        elif a.cmd == "verify":
            print(json.dumps(verify(L, a.id, a.by, a.evidence,
                                    passed=not a.failed,
                                    tests_passed=a.tests_passed,
                                    notes=a.notes), ensure_ascii=False))
        elif a.cmd == "promote":
            print(json.dumps(promote(L, a.id, a.by, a.target, a.artifact,
                                     a.notes), ensure_ascii=False))
        elif a.cmd == "reject":
            print(json.dumps(reject(L, a.id, a.by, a.reason), ensure_ascii=False))
        elif a.cmd == "retire":
            print(json.dumps(retire(L, a.id, a.by, a.notes), ensure_ascii=False))
        elif a.cmd == "list":
            for cid, h in sorted(load_state(L).items()):
                if a.status and h["stage"] != a.status:
                    continue
                print(f"{cid}\t{h['stage']}\t{h.get('layer','')}\t{h.get('title','')}")
            return 0
        elif a.cmd == "report":
            p = write_report(L, a.out)
            print(f"wrote {p}")
        elif a.cmd == "audit":
            errs = audit(L)
            print(json.dumps({"ok": not errs, "errors": errs},
                             ensure_ascii=False, indent=2))
            return 0 if not errs else 1
        else:
            st = load_state(L)
            by = {}
            lay = {}
            for h in st.values():
                by[h["stage"]] = by.get(h["stage"], 0) + 1
                lay[h.get("layer", "")] = lay.get(h.get("layer", ""), 0) + 1
            print(json.dumps({"n": len(st), "by_stage": by, "by_layer": lay,
                              "audit_ok": not audit(L)},
                             ensure_ascii=False, indent=2))
        return 0
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
