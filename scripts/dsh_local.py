#!/usr/bin/env python3
# coding: utf-8
"""Run a read-only Linux DeepSeek Harness (dsh headless) review task.

Why: a second independent reviewer alongside Codex; runs from a neutral cwd
(/root/dsh_desk) so the project .env is never loaded as dsh env, and writes
its report under reports/redteam/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKDIR = Path("/root/dsh_desk")
PREAMBLE = (
    "You are a read-only independent reviewer for /root/quant. "
    "Do NOT create/edit/delete any file under /root/quant; do NOT run git "
    "writes; do NOT read .env or secrets; do NOT trade or run QMT/order "
    "scripts; do NOT run scripts that write logs/state. Read-only checks "
    "only. Report findings with file:line evidence, failure mode, "
    "reproduction, severity P0/P1/P2, and what you could not verify. "
    "If no P0/P1 findings, say so explicitly.\n\nTASK:\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", default="")
    ap.add_argument("--task-file", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--timeout", type=int, default=180)
    args = ap.parse_args()
    if args.task_file:
        task = Path(args.task_file).read_text(encoding="utf-8")
    elif args.task:
        task = args.task
    else:
        print("need --task or --task-file", file=sys.stderr)
        return 2
    WORKDIR.mkdir(parents=True, exist_ok=True)
    prompt = PREAMBLE + task.strip() + "\n"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = Path(args.out) if args.out else (
        ROOT / "reports" / "redteam" / f"dsh_local_{ts}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["dsh", "--profile", "headless", "-"]
    try:
        proc = subprocess.run(cmd, input=prompt, text=True, cwd=str(WORKDIR),
                              capture_output=True, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        print("dsh local review timeout", file=sys.stderr)
        return 3
    text = proc.stdout.strip()
    out.write_text(text + "\n", encoding="utf-8")
    meta = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "task_sha256": hashlib.sha256(task.encode("utf-8")).hexdigest(),
        "returncode": proc.returncode, "out": str(out),
        "stdout_len": len(proc.stdout), "stderr_tail": proc.stderr[-500:],
    }
    out.with_suffix(".meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")
    if proc.returncode != 0:
        print("dsh local review failed rc=%s %s" % (
            proc.returncode, proc.stderr[-500:]), file=sys.stderr)
        return 2
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
