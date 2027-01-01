#!/usr/bin/env python3
# coding: utf-8
"""Run a read-only Codex red-team audit against this repo.

Why: independent verifier role (Codex, read-only sandbox, AGENTS.md red-team
rules) must be callable as a deterministic step, with its report saved under
reports/redteam/ and never allowed to write production files or trade.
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
PREAMBLE = (
    "Read-only red-team audit. Strictly follow /root/quant/AGENTS.md: "
    "no file writes, no network, no secrets, no trading, no git writes. "
    "Return findings with file:line evidence, failure mode, reproduction, "
    "severity P0/P1/P2, and what you could not verify. If no P0/P1 findings, "
    "say so; do not manufacture findings.\n\nTASK:\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", default="")
    ap.add_argument("--task-file", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--timeout", type=int, default=300)
    args = ap.parse_args()
    if args.task_file:
        task = Path(args.task_file).read_text(encoding="utf-8")
    elif args.task:
        task = args.task
    else:
        print("need --task or --task-file", file=sys.stderr)
        return 2
    prompt = PREAMBLE + task.strip() + "\n"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = Path(args.out) if args.out else (
        ROOT / "reports" / "redteam" / f"codex_redteam_{ts}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["codex", "exec", "--sandbox", "read-only", "-C", str(ROOT),
           "-o", str(out), "-"]
    try:
        proc = subprocess.run(cmd, input=prompt, text=True,
                              capture_output=True, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        print("codex redteam timeout", file=sys.stderr)
        return 3
    meta = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "task_sha256": hashlib.sha256(task.encode("utf-8")).hexdigest(),
        "sandbox": "read-only", "returncode": proc.returncode,
        "out": str(out), "stdout_tail": proc.stdout[-500:],
        "stderr_tail": proc.stderr[-500:],
    }
    out.with_suffix(".meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")
    if proc.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        print("codex redteam failed rc=%s" % proc.returncode, file=sys.stderr)
        print(proc.stderr[-1000:], file=sys.stderr)
        return 2
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
