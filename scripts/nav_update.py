#!/usr/bin/env python3
# coding: utf-8
"""Thin CLI wrapper to rebuild QMT NAV history (used for approved reset/replay)."""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.qmt_nav_track import rebuild_and_save


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset-from", default=None)
    a = ap.parse_args()
    df = rebuild_and_save(reset_from=a.reset_from)
    if df.empty:
        print("empty NAV")
        return 1
    print(df.tail(3).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
