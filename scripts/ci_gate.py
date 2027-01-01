#!/usr/bin/env python3
# coding: utf-8
"""Local CI gate: pytest + research registration validation + required docs.

Writes reports/ci/ci_<ts>.json/md; exit 0 only if all checks pass. Does not
place orders or modify production state.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check_pytest() -> dict:
    r = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q"],
                       cwd=str(ROOT), capture_output=True, text=True,
                       timeout=300)
    tail = (r.stdout + "\n" + r.stderr).strip().splitlines()[-3:]
    return {"name": "pytest", "ok": r.returncode == 0,
            "rc": r.returncode, "tail": " | ".join(tail)[-500:]}


def check_docs() -> dict:
    required = ["PRINCIPLES.md", "GOALS.md", "docs/EMPIRICAL_RESEARCH.md",
                "docs/agent_desk_roles_20270101.md",
                "docs/decisions_registry.md", "docs/incidents_registry.md"]
    missing = [p for p in required if not (ROOT / p).exists()]
    return {"name": "required_docs", "ok": not missing, "missing": missing}


def check_registrations() -> dict:
    try:
        from scripts.research_gate import validate_file
    except Exception as exc:
        return {"name": "research_registrations", "ok": False,
                "error": str(exc)[:200]}
    bad = []
    files = sorted((ROOT / "docs").glob("research_registration_*.json"))
    for p in files:
        _reg, errs = validate_file(p)
        if errs:
            bad.append({"file": p.name, "errors": errs[:5]})
    return {"name": "research_registrations", "ok": not bad,
            "n_files": len(files), "bad": bad[:10]}


def main() -> int:
    checks = [check_pytest(), check_docs(), check_registrations()]
    ok = all(c.get("ok") for c in checks)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = ROOT / "reports" / "ci"
    out_dir.mkdir(parents=True, exist_ok=True)
    rep = {"ts": ts, "ok": ok, "checks": checks}
    jp = out_dir / ("ci_%s.json" % ts)
    jp.write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n",
                  encoding="utf-8")
    mp = out_dir / ("ci_%s.md" % ts)
    lines = ["# CI gate %s" % ts, "", "- ok: `%s`" % ok, ""]
    for c in checks:
        lines.append("- %s: %s %s" % (
            c.get("name"), c.get("ok"),
            c.get("tail") or c.get("missing") or c.get("bad") or ""))
    mp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(mp)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
