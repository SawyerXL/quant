#!/usr/bin/env python3
# coding: utf-8
"""研究登记闸门：把"假设—判据—MDE—OOS—多重检验—kill"做成机器校验。

吸收自 BettaFish 的多智能体红队/ForumEngine 思路，但不调用 LLM：
- 一个假设登记必须能回答：机制、制度根源、数据、入场时点、MDE、
  OOS 计划、多重检验累计 N、kill 条件；
- 缺项/自相矛盾直接 fail，不进入研究队列；
- 它不判断假设是否正确，只判断"是否可被证伪、是否可执行、是否诚实"。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping

REQUIRED = [
    "hypothesis_id", "title", "mechanism", "institutional_root",
    "data_sources", "universe", "signal_time", "entry_time", "horizon",
    "cost_assumption", "mde", "criteria", "oos_plan",
    "multiple_testing_n", "kill_criteria",
]
ROOTS = {"institutional_arbitrage", "structural_flow", "constraint",
         "risk_premium", "other"}
STATUSES = {"draft", "registered", "testing", "passed", "failed", "closed"}
ENTRY_TIMES = {"T_close", "T+1_open", "T+1_close", "T+1_vwap", "other"}


def _nonempty(x: Any) -> bool:
    if isinstance(x, str):
        return bool(x.strip())
    if isinstance(x, (list, tuple, dict)):
        return len(x) > 0
    return x is not None


def validate_registration(reg: Mapping[str, Any]) -> list[str]:
    errors = []
    for k in REQUIRED:
        if not _nonempty(reg.get(k)):
            errors.append(f"缺失/为空: {k}")
    if errors:
        return errors
    root = str(reg.get("institutional_root"))
    if root not in ROOTS:
        errors.append(f"institutional_root 必须是 {sorted(ROOTS)}")
    if root == "other" and not _nonempty(reg.get("mechanism_why")):
        errors.append("institutional_root=other 时必须写 mechanism_why")
    if str(reg.get("entry_time")) == "same_bar":
        errors.append("entry_time=same_bar 是前视/不可执行；必须 T_close 或 T+1_*")
    if str(reg.get("entry_time")) not in ENTRY_TIMES:
        errors.append(f"entry_time 必须是 {sorted(ENTRY_TIMES)}")
    try:
        n = int(reg.get("multiple_testing_n"))
        if n < 1:
            errors.append("multiple_testing_n 必须 >=1")
    except (TypeError, ValueError):
        errors.append("multiple_testing_n 必须是整数")
    for k in ("criteria", "kill_criteria"):
        if not isinstance(reg.get(k), list) or not reg.get(k):
            errors.append(f"{k} 必须是非空 list")
    if not isinstance(reg.get("data_sources"), list) or not reg.get("data_sources"):
        errors.append("data_sources 必须是非空 list")
    if "mde" not in reg or not _nonempty(reg.get("mde")):
        errors.append("mde 必填（判据门槛不得低于 MDE）")
    if "oos_plan" not in reg or not _nonempty(reg.get("oos_plan")):
        errors.append("oos_plan 必填（OOS 只用一次）")
    status = reg.get("status", "draft")
    if status not in STATUSES:
        errors.append(f"status 必须是 {sorted(STATUSES)}")
    # 2027-01-01 optional statistical_gates (absorbed from institutional
    # validation practice); legacy registrations without it remain valid.
    sg = reg.get("statistical_gates")
    if sg is not None:
        if not isinstance(sg, dict):
            errors.append("statistical_gates 必须是 object")
        else:
            try:
                if float(sg.get("dsr_min", 0.95)) < 0.95:
                    errors.append("statistical_gates.dsr_min 不得 <0.95")
            except (TypeError, ValueError):
                errors.append("statistical_gates.dsr_min 必须是数字")
            try:
                if float(sg.get("walk_forward_positive_min", 0.70)) < 0.70:
                    errors.append(
                        "statistical_gates.walk_forward_positive_min 不得 <0.70")
            except (TypeError, ValueError):
                errors.append(
                    "statistical_gates.walk_forward_positive_min 必须是数字")
            try:
                if int(sg.get("min_trades", 30)) < 30:
                    errors.append("statistical_gates.min_trades 不得 <30")
            except (TypeError, ValueError):
                errors.append("statistical_gates.min_trades 必须是整数")
            if sg.get("parameter_plateau") is False:
                errors.append("statistical_gates.parameter_plateau 必须为真")
    return errors


def validate_file(path: str | Path) -> tuple[dict, list[str]]:
    p = Path(path)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return {}, [f"JSON 读取失败: {e}"]
    if not isinstance(d, dict):
        return {}, ["登记必须是 JSON object"]
    return d, validate_registration(d)


def _cli() -> int:
    ap = argparse.ArgumentParser(description="研究登记闸门（不调用 LLM）")
    ap.add_argument("path")
    ap.add_argument("--json", action="store_true", help="输出机器可读结果")
    args = ap.parse_args()
    reg, errors = validate_file(args.path)
    out = {"path": args.path, "ok": not errors, "errors": errors,
           "hypothesis_id": reg.get("hypothesis_id")}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(_cli())
