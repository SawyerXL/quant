#!/usr/bin/env python3
# coding: utf-8
"""Restore drill: verify latest state backup manifest by extracting to temp."""
from __future__ import annotations

import hashlib
import json
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKUP_DIR = ROOT / "backups"
OUT_DIR = ROOT / "reports" / "ci"


def main() -> int:
    arcs = sorted(BACKUP_DIR.glob("state_*.tar.gz"))
    if not arcs:
        print("no backup archive")
        return 1
    arc = arcs[-1]
    manifest_p = arc.with_name(arc.name.replace(".tar.gz", ".sha256.json"))
    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    expected = manifest.get("files") or {}
    mismatches = []
    checked = 0
    with tempfile.TemporaryDirectory() as td:
        with tarfile.open(arc, "r:gz") as tf:
            tf.extractall(td)
        for rel, sha in expected.items():
            p = Path(td) / rel
            if not p.exists():
                mismatches.append({"file": rel, "reason": "missing"})
                continue
            got = hashlib.sha256(p.read_bytes()).hexdigest()
            checked += 1
            if got != sha:
                mismatches.append({"file": rel, "reason": "sha_mismatch"})
    ok = not mismatches
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rep = {"ts": ts, "archive": arc.name, "ok": ok,
           "checked": checked, "expected": len(expected),
           "mismatches": mismatches}
    jp = OUT_DIR / ("restore_drill_%s.json" % ts)
    mp = OUT_DIR / ("restore_drill_%s.md" % ts)
    jp.write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n",
                  encoding="utf-8")
    mp.write_text("# Restore drill %s\n\n- ok: `%s`\n- archive: `%s`\n"
                  "- checked: %s/%s\n- mismatches: %s\n" % (
                      ts, ok, arc.name, checked, len(expected), mismatches),
                  encoding="utf-8")
    print(mp)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
