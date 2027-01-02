#!/usr/bin/env python3
# coding: utf-8
"""Thin wrapper to pull the latest QMT built-in snapshot marker from log."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from qmt_snapshot_from_log import main

if __name__ == "__main__":
    raise SystemExit(main())
