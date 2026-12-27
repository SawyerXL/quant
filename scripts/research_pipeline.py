#!/usr/bin/env python3
# coding: utf-8
"""受控研究流水线（2026-12-27）。

把"研究假设的进化"拆成可审计状态机，禁止 Agent 直接改策略/参数：
  proposed → registered → testing(IS) → testing(OOS 一次) → decided
           → deploy_requested → deployed → retired

硬约束（全部机器校验，fail-closed）：
- proposed 可由人/Agent 提出，只是候选；
- registered 必须过 scripts.research_gate.validate_registration，且带
  known_data（登记时点+已知数据范围）与人类登记人；多重检验 N 必须递增唯一；
- IS/OOS 运行必须带 artifact 哈希与 data_as_of；必须先 IS 后 OOS，
  同一假设 OOS 只能一次，OOS 之后禁止再跑；
- passed 必须 OOS 已用、criteria_met=True、人类决定；
- deploy_requested 必须有文件清单 + tests_passed + A/B 证据；
- deploy_approved 必须人类批准 + approval_ref；受保护路径需显式 ack；
- 所有事件 append-only + prev_hash 链，audit 可重放校验。

只读写本地 JSONL 台账，不联网、不调用 LLM、不改策略、不下单。
用法见 `docs/evolution_pipeline_20261227.md`。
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

from scripts.research_gate import validate_registration  # noqa: E402

LEDGER_DEFAULT = Path("logs/research_pipeline.jsonl")
EVENTS = {
    "proposed", "registered", "run_recorded", "decided",
    "deploy_requested", "deploy_approved", "retired",
}
VERDICTS = {"passed", "failed", "closed", "suggestive", "underpowered"}
PROTECTED_PATHS = (
    "execution/risk.py", "stop_monitor.py", "cash_sweep.py",
    "qmt_client", "qmt_builtin/", "scripts/fetch_and_execute.py",
)
_AGENT_ACTORS = {"", "agent", "llm", "model", "auto", "assistant",
                 "claude", "codex", "hermes"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _canon(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def _hash(prev_hash: str, payload: dict) -> str:
    return hashlib.sha256((prev_hash + "|" + _canon(payload)).encode("utf-8")).hexdigest()


def _sha256_file(path: str | Path) -> str | None:
    p = Path(path)
    if not p.exists() or not p.is_file():
        return None
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_raw(path: str | Path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    out = []
    with p.open(encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except Exception as e:  # noqa: BLE001
                raise ValueError(f"ledger line {i} 非法 JSON: {e}") from e
    return out


def _append(path: str | Path, hyp_id: str, event: str, actor: str,
            data: dict, ts: str | None = None) -> dict:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = _read_raw(p)
    prev_hash = rows[-1].get("hash", "") if rows else ""
    seq = int(rows[-1].get("seq", len(rows))) + 1 if rows else 1
    payload = {
        "seq": seq, "ts": ts or _now(), "event": event,
        "hypothesis_id": str(hyp_id), "actor": str(actor),
        "prev_hash": prev_hash, "data": data,
    }
    payload["hash"] = _hash(prev_hash, payload)
    with p.open("a", encoding="utf-8") as f:
        f.write(_canon(payload) + "\n")
    return payload


def _new_hyp(hyp_id: str, title: str = "") -> dict:
    return {
        "id": str(hyp_id), "title": title, "stage": "proposed",
        "registration": None, "runs": [], "decision": None,
        "deploy_request": None, "deployment": None, "retired": None,
        "lifecycle": [],
    }


def _stage(h: dict) -> str:
    if h.get("retired"):
        return "retired"
    if h.get("deployment"):
        return "deployed"
    if h.get("deploy_request"):
        return "deploy_requested"
    if h.get("decision"):
        return f"decided:{h['decision']['verdict']}"
    if h.get("runs"):
        return "testing"
    if h.get("registration"):
        return "registered"
    return "proposed"


def _refresh(h: dict) -> dict:
    h["stage"] = _stage(h)
    return h


def _human(name: str) -> bool:
    return str(name).strip().lower() not in _AGENT_ACTORS


def _apply(state: dict, ev: dict, errors: list[str] | None = None,
           check: bool = True) -> None:
    """把单条事件应用到状态；check=True 时做状态机校验。"""
    def err(msg: str):
        if check and errors is not None:
            errors.append(f"#{ev.get('seq')} {ev.get('hypothesis_id')} "
                          f"{ev.get('event')}: {msg}")

    event = ev.get("event")
    hid = str(ev.get("hypothesis_id", ""))
    data = ev.get("data") or {}
    actor = ev.get("actor", "")
    if event not in EVENTS:
        err(f"未知事件 {event}")
        return
    if not hid:
        err("hypothesis_id 为空")
        return
    if event == "proposed":
        if hid in state:
            err("重复 propose")
            return
        h = _new_hyp(hid, data.get("title", ""))
        h["source"] = data.get("source", "")
        h["lifecycle"].append(ev)
        state[hid] = h
        return
    if hid not in state:
        err("假设尚未 propose")
        return
    h = state[hid]
    cur = _stage(h)
    if event == "registered":
        if cur != "proposed":
            err(f"只能从 proposed 登记，当前 {cur}")
            return
        reg = data.get("registration") or {}
        reg_errors = validate_registration(reg)
        if reg_errors:
            err("research_gate 不过: " + "; ".join(reg_errors))
            return
        if not str(data.get("known_data", "")).strip():
            err("registered 需要 known_data（登记时点+已知数据范围）")
            return
        if not _human(actor):
            err("registered 必须由人类确认（actor 不能是 agent/llm/auto）")
            return
        n = int(reg["multiple_testing_n"])
        used = {int(x["registration"]["multiple_testing_n"])
                for x in state.values() if x.get("registration")}
        if n in used:
            err(f"multiple_testing_n={n} 已被其他假设使用")
            return
        max_n = max(used) if used else 0
        if n <= max_n:
            err(f"multiple_testing_n={n} 必须递增且大于已登记最大值 {max_n}")
            return
        reg = dict(reg)
        reg["status"] = "registered"
        h["registration"] = reg
        h["known_data"] = data.get("known_data", "")
        h["registered_by"] = actor
        h["registered_at"] = ev.get("ts")
        h["lifecycle"].append(ev)
        return
    if event == "run_recorded":
        if cur not in ("registered", "testing"):
            err(f"只能 registered/testing 记录运行，当前 {cur}")
            return
        phase = data.get("phase")
        if phase not in ("is", "oos"):
            err("phase 必须是 is/oos")
            return
        runs = h["runs"]
        if any(r["phase"] == "oos" for r in runs):
            err("OOS 已使用一次，禁止再跑（OOS 只用一次）")
            return
        if phase == "oos" and not any(r["phase"] == "is" for r in runs):
            err("必须先有 IS 运行才能跑 OOS")
            return
        if not str(data.get("data_as_of", "")).strip():
            err("data_as_of 必填（冻结 as_of）")
            return
        if not isinstance(data.get("result"), dict):
            err("result 必须是 JSON object")
            return
        if not str(data.get("artifact", "")).strip():
            err("artifact 必填（结果文件/标识）")
            return
        h["runs"].append({
            "phase": phase, "artifact": data.get("artifact"),
            "artifact_sha256": data.get("artifact_sha256"),
            "result": data.get("result"),
            "data_as_of": data.get("data_as_of"),
            "actor": actor, "ts": ev.get("ts"),
            "notes": data.get("notes", ""),
        })
        h["lifecycle"].append(ev)
        return
    if event == "decided":
        if cur not in ("registered", "testing"):
            err(f"只能 registered/testing 决策，当前 {cur}")
            return
        verdict = data.get("verdict")
        if verdict not in VERDICTS:
            err(f"verdict 必须是 {sorted(VERDICTS)}")
            return
        if not _human(actor):
            err("decided 必须由人类做出（actor 不能是 agent/llm/auto）")
            return
        if not str(data.get("notes", "")).strip():
            err("decided 必须写 notes")
            return
        if verdict == "passed":
            oos = [r for r in h["runs"] if r["phase"] == "oos"]
            if len(oos) != 1:
                err("passed 需要恰好一次 OOS 运行")
                return
            if data.get("criteria_met") is not True:
                err("passed 需要 criteria_met=True（预注册判据机器确认）")
                return
        h["decision"] = {
            "verdict": verdict, "notes": data.get("notes", ""),
            "criteria_met": data.get("criteria_met"),
            "by": actor, "ts": ev.get("ts"),
        }
        h["lifecycle"].append(ev)
        return
    if event == "deploy_requested":
        if cur != "decided:passed":
            err(f"只有 passed 才能申请部署，当前 {cur}")
            return
        files = data.get("files")
        if not isinstance(files, list) or not files:
            err("deploy_requested 需要非空 files 列表")
            return
        if data.get("tests_passed") is not True:
            err("deploy_requested 需要 tests_passed=True")
            return
        if not str(data.get("ab_evidence", "")).strip():
            err("deploy_requested 需要 ab_evidence（A/B 对比证据）")
            return
        if not str(data.get("notes", "")).strip():
            err("deploy_requested 需要 notes")
            return
        h["deploy_request"] = {
            "files": files, "tests_passed": True,
            "ab_evidence": data.get("ab_evidence"),
            "notes": data.get("notes", ""), "by": actor,
            "ts": ev.get("ts"),
        }
        h["lifecycle"].append(ev)
        return
    if event == "deploy_approved":
        if cur != "deploy_requested":
            err(f"只有 deploy_requested 才能批准部署，当前 {cur}")
            return
        if not _human(actor):
            err("deploy_approved 必须由人类批准")
            return
        if not str(data.get("approval_ref", "")).strip():
            err("deploy_approved 需要 approval_ref（用户确认记录）")
            return
        files = h["deploy_request"].get("files", [])
        protected = [f for f in files
                     if any(str(f).startswith(p) or p in str(f)
                            for p in PROTECTED_PATHS)]
        if protected and data.get("ack_protected") is not True:
            err(f"涉及受保护路径需 ack_protected=True: {protected}")
            return
        if not h["deploy_request"].get("tests_passed"):
            err("部署前 tests_passed 非 True")
            return
        h["deployment"] = {
            "approved_by": actor,
            "approval_ref": data.get("approval_ref"),
            "notes": data.get("notes", ""), "ts": ev.get("ts"),
            "files": files, "ack_protected": bool(data.get("ack_protected")),
        }
        h["lifecycle"].append(ev)
        return
    if event == "retired":
        if cur == "retired":
            err("已 retired")
            return
        if not _human(actor):
            err("retired 必须由人类确认")
            return
        if not str(data.get("notes", "")).strip():
            err("retired 需要 notes")
            return
        h["retired"] = {"notes": data.get("notes", ""),
                        "by": actor, "ts": ev.get("ts")}
        h["lifecycle"].append(ev)
        return


def load_state(path: str | Path = LEDGER_DEFAULT) -> dict:
    state: dict[str, dict] = {}
    for ev in _read_raw(path):
        _apply(state, ev, check=False)
    for h in state.values():
        _refresh(h)
    return state


def audit(path: str | Path = LEDGER_DEFAULT) -> list[str]:
    errors: list[str] = []
    prev = ""
    rows = _read_raw(path)
    state: dict[str, dict] = {}
    for i, ev in enumerate(rows, 1):
        if ev.get("seq") != i:
            errors.append(f"行 {i}: seq={ev.get('seq')} 不连续")
        if ev.get("prev_hash", "") != prev:
            errors.append(f"行 {i}: prev_hash 断链")
        rec = dict(ev)
        got = rec.pop("hash", None)
        want = _hash(prev, rec)
        if got != want:
            errors.append(f"行 {i}: hash 不匹配（内容被改？）")
        _apply(state, ev, errors=errors, check=True)
        prev = ev.get("hash", "")
    return errors


# ── 高层 API（供测试/脚本调用）────────────────────────────────

def propose(ledger: str | Path, hyp_id: str, title: str, *,
            source: str = "human", actor: str = "agent",
            notes: str = "", mechanism: str = "") -> dict:
    if not str(hyp_id).strip() or not str(title).strip():
        raise ValueError("hyp_id/title 必填")
    state = load_state(ledger)
    if hyp_id in state:
        raise ValueError(f"假设已存在: {hyp_id}")
    return _append(ledger, hyp_id, "proposed", actor, {
        "title": title, "source": source, "notes": notes,
        "mechanism": mechanism,
    })


def register(ledger: str | Path, hyp_id: str, registration: dict,
             known_data: str, *, by: str, actor: str | None = None,
             now: str | None = None) -> dict:
    actor = actor or by
    state = load_state(ledger)
    if hyp_id not in state:
        raise ValueError(f"假设未 propose: {hyp_id}")
    errs: list[str] = []
    ev_ts = now or _now()
    prev = _read_raw(ledger)
    seq = int(prev[-1].get("seq", len(prev))) + 1 if prev else 1
    trial = {"seq": seq, "ts": ev_ts, "event": "registered",
             "hypothesis_id": hyp_id, "actor": actor,
             "data": {"registration": registration,
                      "known_data": known_data}}
    # 仅用校验逻辑，不落盘
    st2 = {k: {**v} for k, v in state.items()}
    _apply(st2, trial, errors=errs, check=True)
    if errs:
        raise ValueError("无法登记: " + "; ".join(errs))
    return _append(ledger, hyp_id, "registered", actor,
                   {"registration": registration, "known_data": known_data},
                   ts=ev_ts)


def record_run(ledger: str | Path, hyp_id: str, phase: str,
               artifact: str | Path, result: dict, data_as_of: str, *,
               actor: str = "human", notes: str = "",
               now: str | None = None) -> dict:
    state = load_state(ledger)
    if hyp_id not in state:
        raise ValueError(f"假设不存在: {hyp_id}")
    art = str(artifact)
    data = {"phase": phase, "artifact": art,
            "artifact_sha256": _sha256_file(artifact),
            "result": result, "data_as_of": data_as_of,
            "notes": notes}
    errs: list[str] = []
    prev = _read_raw(ledger)
    seq = int(prev[-1].get("seq", len(prev))) + 1 if prev else 1
    trial = {"seq": seq, "ts": now or _now(), "event": "run_recorded",
             "hypothesis_id": hyp_id, "actor": actor, "data": data}
    st2 = {k: {**v} for k, v in state.items()}
    _apply(st2, trial, errors=errs, check=True)
    if errs:
        raise ValueError("无法记录运行: " + "; ".join(errs))
    return _append(ledger, hyp_id, "run_recorded", actor, data,
                   ts=trial["ts"])


def decide(ledger: str | Path, hyp_id: str, verdict: str, by: str,
           notes: str, *, criteria_met: bool | None = None,
           actor: str | None = None, now: str | None = None) -> dict:
    actor = actor or by
    state = load_state(ledger)
    if hyp_id not in state:
        raise ValueError(f"假设不存在: {hyp_id}")
    data = {"verdict": verdict, "notes": notes,
            "criteria_met": criteria_met}
    errs: list[str] = []
    prev = _read_raw(ledger)
    seq = int(prev[-1].get("seq", len(prev))) + 1 if prev else 1
    trial = {"seq": seq, "ts": now or _now(), "event": "decided",
             "hypothesis_id": hyp_id, "actor": actor, "data": data}
    st2 = {k: {**v} for k, v in state.items()}
    _apply(st2, trial, errors=errs, check=True)
    if errs:
        raise ValueError("无法决策: " + "; ".join(errs))
    return _append(ledger, hyp_id, "decided", actor, data, ts=trial["ts"])


def deploy_request(ledger: str | Path, hyp_id: str, files: list[str],
                   *, tests_passed: bool, ab_evidence: str, by: str,
                   notes: str, actor: str | None = None,
                   now: str | None = None) -> dict:
    actor = actor or by
    state = load_state(ledger)
    if hyp_id not in state:
        raise ValueError(f"假设不存在: {hyp_id}")
    data = {"files": files, "tests_passed": bool(tests_passed),
            "ab_evidence": ab_evidence, "notes": notes}
    errs: list[str] = []
    prev = _read_raw(ledger)
    seq = int(prev[-1].get("seq", len(prev))) + 1 if prev else 1
    trial = {"seq": seq, "ts": now or _now(), "event": "deploy_requested",
             "hypothesis_id": hyp_id, "actor": actor, "data": data}
    st2 = {k: {**v} for k, v in state.items()}
    _apply(st2, trial, errors=errs, check=True)
    if errs:
        raise ValueError("无法申请部署: " + "; ".join(errs))
    return _append(ledger, hyp_id, "deploy_requested", actor, data,
                   ts=trial["ts"])


def deploy_approve(ledger: str | Path, hyp_id: str, by: str,
                   approval_ref: str, *, notes: str = "",
                   ack_protected: bool = False, actor: str | None = None,
                   now: str | None = None) -> dict:
    actor = actor or by
    state = load_state(ledger)
    if hyp_id not in state:
        raise ValueError(f"假设不存在: {hyp_id}")
    data = {"approval_ref": approval_ref, "notes": notes,
            "ack_protected": bool(ack_protected)}
    errs: list[str] = []
    prev = _read_raw(ledger)
    seq = int(prev[-1].get("seq", len(prev))) + 1 if prev else 1
    trial = {"seq": seq, "ts": now or _now(), "event": "deploy_approved",
             "hypothesis_id": hyp_id, "actor": actor, "data": data}
    st2 = {k: {**v} for k, v in state.items()}
    _apply(st2, trial, errors=errs, check=True)
    if errs:
        raise ValueError("无法批准部署: " + "; ".join(errs))
    return _append(ledger, hyp_id, "deploy_approved", actor, data,
                   ts=trial["ts"])


def retire(ledger: str | Path, hyp_id: str, by: str, notes: str, *,
           actor: str | None = None, now: str | None = None) -> dict:
    actor = actor or by
    state = load_state(ledger)
    if hyp_id not in state:
        raise ValueError(f"假设不存在: {hyp_id}")
    errs: list[str] = []
    prev = _read_raw(ledger)
    seq = int(prev[-1].get("seq", len(prev))) + 1 if prev else 1
    trial = {"seq": seq, "ts": now or _now(), "event": "retired",
             "hypothesis_id": hyp_id, "actor": actor,
             "data": {"notes": notes}}
    st2 = {k: {**v} for k, v in state.items()}
    _apply(st2, trial, errors=errs, check=True)
    if errs:
        raise ValueError("无法 retire: " + "; ".join(errs))
    return _append(ledger, hyp_id, "retired", actor, {"notes": notes},
                   ts=trial["ts"])


# ── CLI ──────────────────────────────────────────────────────

def _load_json_arg(s: str) -> dict:
    if s.startswith("@"):
        return json.loads(Path(s[1:]).read_text(encoding="utf-8"))
    return json.loads(s)


def main() -> int:
    ap = argparse.ArgumentParser(description="受控研究流水线状态机")
    ap.add_argument("--ledger", default=str(LEDGER_DEFAULT))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("propose")
    p.add_argument("--id", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--source", default="human")
    p.add_argument("--actor", default="agent")
    p.add_argument("--notes", default="")
    p.add_argument("--mechanism", default="")

    p = sub.add_parser("register")
    p.add_argument("--id", required=True)
    p.add_argument("--json", required=True, help="registration JSON / @file")
    p.add_argument("--known-data", required=True)
    p.add_argument("--by", required=True)

    p = sub.add_parser("run")
    p.add_argument("--id", required=True)
    p.add_argument("--phase", choices=["is", "oos"], required=True)
    p.add_argument("--artifact", required=True)
    p.add_argument("--result-json", required=True)
    p.add_argument("--data-as-of", required=True)
    p.add_argument("--actor", default="human")
    p.add_argument("--notes", default="")

    p = sub.add_parser("decide")
    p.add_argument("--id", required=True)
    p.add_argument("--verdict", choices=sorted(VERDICTS), required=True)
    p.add_argument("--by", required=True)
    p.add_argument("--notes", required=True)
    p.add_argument("--criteria-met", choices=["true", "false"], default=None)

    p = sub.add_parser("deploy-request")
    p.add_argument("--id", required=True)
    p.add_argument("--files", required=True, help="逗号分隔文件路径")
    p.add_argument("--tests-passed", action="store_true")
    p.add_argument("--ab-evidence", required=True)
    p.add_argument("--by", required=True)
    p.add_argument("--notes", required=True)

    p = sub.add_parser("deploy-approve")
    p.add_argument("--id", required=True)
    p.add_argument("--by", required=True)
    p.add_argument("--approval-ref", required=True)
    p.add_argument("--notes", default="")
    p.add_argument("--ack-protected", action="store_true")

    p = sub.add_parser("retire")
    p.add_argument("--id", required=True)
    p.add_argument("--by", required=True)
    p.add_argument("--notes", required=True)

    p = sub.add_parser("list")
    p.add_argument("--stage", default=None)

    p = sub.add_parser("show")
    p.add_argument("--id", required=True)

    sub.add_parser("audit")
    sub.add_parser("summary")

    a = ap.parse_args()
    L = a.ledger
    try:
        if a.cmd == "propose":
            rec = propose(L, a.id, a.title, source=a.source, actor=a.actor,
                          notes=a.notes, mechanism=a.mechanism)
        elif a.cmd == "register":
            rec = register(L, a.id, _load_json_arg(a.json), a.known_data, by=a.by)
        elif a.cmd == "run":
            rec = record_run(L, a.id, a.phase, a.artifact,
                             _load_json_arg(a.result_json), a.data_as_of,
                             actor=a.actor, notes=a.notes)
        elif a.cmd == "decide":
            cm = None if a.criteria_met is None else (a.criteria_met == "true")
            rec = decide(L, a.id, a.verdict, a.by, a.notes, criteria_met=cm)
        elif a.cmd == "deploy-request":
            rec = deploy_request(L, a.id, [x.strip() for x in a.files.split(",") if x.strip()],
                                 tests_passed=a.tests_passed,
                                 ab_evidence=a.ab_evidence, by=a.by,
                                 notes=a.notes)
        elif a.cmd == "deploy-approve":
            rec = deploy_approve(L, a.id, a.by, a.approval_ref,
                                 notes=a.notes, ack_protected=a.ack_protected)
        elif a.cmd == "retire":
            rec = retire(L, a.id, a.by, a.notes)
        elif a.cmd == "list":
            st = load_state(L)
            for hid, h in sorted(st.items()):
                if a.stage and h["stage"] != a.stage:
                    continue
                print(f"{hid}\t{h['stage']}\t{h.get('title','')}")
            return 0
        elif a.cmd == "show":
            st = load_state(L)
            if a.id not in st:
                print(f"not found: {a.id}")
                return 2
            print(json.dumps(st[a.id], ensure_ascii=False, indent=2,
                             default=str))
            return 0
        elif a.cmd == "audit":
            errs = audit(L)
            print(json.dumps({"ok": not errs, "errors": errs},
                             ensure_ascii=False, indent=2))
            return 0 if not errs else 1
        else:  # summary
            st = load_state(L)
            by = {}
            for h in st.values():
                by[h["stage"]] = by.get(h["stage"], 0) + 1
            print(json.dumps({"n": len(st), "by_stage": by,
                              "audit_ok": not audit(L)},
                             ensure_ascii=False, indent=2))
            return 0
        print(json.dumps({k: rec.get(k) for k in
                          ("seq", "ts", "event", "hypothesis_id", "actor")},
                         ensure_ascii=False))
        return 0
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
