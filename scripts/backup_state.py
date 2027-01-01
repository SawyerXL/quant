#!/usr/bin/env python3
# coding: utf-8
"""Backup small critical state files (no secrets) to backups/ with sha256."""
from __future__ import annotations

import hashlib
import json
import tarfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKUP_DIR = ROOT / "backups"
ITEMS = [
    "PRINCIPLES.md", "GOALS.md",
    "docs/EMPIRICAL_RESEARCH.md",
    "docs/agent_desk_roles_20270101.md",
    "docs/decisions_registry.md", "docs/incidents_registry.md",
    "docs/agent_collaboration_protocol_20261231.md",
    "docs/wall_street_role_gap_audit_20270101.md",
    "logs/research_pipeline.jsonl",
    "logs/prediction_ledger.csv",
    "logs/p3_basket_sync_state.json",
    "logs/daily_recon_state.json",
    "logs/compliance_state.json",
    "logs/qmt_snapshot_latest.json",
    "logs/daily_health_line.json",
    "logs/market_state_forecast.json",
]


def main() -> int:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    arc = BACKUP_DIR / ("state_%s.tar.gz" % ts)
    manifest = {}
    with tarfile.open(arc, "w:gz") as tf:
        for rel in ITEMS:
            p = ROOT / rel
            if not p.exists():
                continue
            tf.add(p, arcname=rel)
            manifest[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    mp = BACKUP_DIR / ("state_%s.sha256.json" % ts)
    mp.write_text(json.dumps({
        "ts": ts, "archive": arc.name, "files": manifest,
        "excluded": [".env", "credentials", "private keys"],
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(arc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
