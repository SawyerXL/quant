#!/usr/bin/env python3
# coding: utf-8
"""Read the last QMT_SNAPSHOT JSON line from the QMT client log over SSH.

Why: QMT model-trading sandbox forbids standard file writes, so the read-only
snapshot model prints one ASCII JSON line.  Linux pulls the QMT log via SSH and
turns it into logs/qmt_snapshot_latest.json for health/FWD-002 reconciliation.

No QMT order is placed.  The parser has a --selftest with a known-bad case.
"""
import argparse
import json
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Optional

from loguru import logger

MARKER = "QMT_SNAPSHOT "
DEFAULT_LOG = ("F:\\国金QMT交易端模拟\\userdata\\log\\"
               "XtClient_FormulaOutput_{date}.log")


def extract_last_snapshot(text: str) -> Dict[str, Any]:
    """Extract the last marker followed by a balanced JSON object."""
    idx = text.rfind(MARKER)
    if idx < 0:
        raise ValueError("QMT_SNAPSHOT marker not found")
    start = text.find("{", idx + len(MARKER))
    if start < 0:
        raise ValueError("QMT_SNAPSHOT JSON start not found")
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                raw = text[start:i + 1]
                try:
                    obj = json.loads(raw)
                except Exception as exc:
                    raise ValueError("QMT_SNAPSHOT JSON invalid: %s" % exc)
                if not isinstance(obj, dict):
                    raise ValueError("QMT_SNAPSHOT JSON is not an object")
                return obj
    raise ValueError("QMT_SNAPSHOT JSON is not balanced")


def _fetch_log(args) -> str:
    log_path = args.log or DEFAULT_LOG.format(date=args.date.replace("-", ""))
    cmd = [
        "ssh", "-T", "-p", str(args.port), "-i", str(args.key),
        "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
        "%s@%s" % (args.user, args.host),
        "powershell -NoProfile -Command \"[Console]::OutputEncoding="
        "[Text.Encoding]::UTF8; Get-Content -LiteralPath '%s' -Raw -Encoding UTF8\""
        % log_path,
    ]
    logger.info("reading QMT log {}@{}:{}", args.user, args.host, log_path)
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=45)
    if proc.returncode != 0:
        raise RuntimeError("ssh/read failed rc=%s stderr=%s" %
                           (proc.returncode, proc.stderr.strip()[:400]))
    return proc.stdout


def _validate_ts(snapshot: Dict[str, Any], max_age_min: int) -> None:
    ts = snapshot.get("ts")
    if not ts:
        raise ValueError("snapshot ts missing")
    when = datetime.strptime(str(ts), "%Y-%m-%d %H:%M:%S")
    age_min = (datetime.now() - when).total_seconds() / 60.0
    if age_min > max_age_min:
        raise ValueError("snapshot stale: %.1f min > %s min" % (age_min, max_age_min))


def _is_trading_day(day: str) -> bool:
    """Archive/NAV only on A-share trading days; weekend test snapshots still
    update latest for reconciliation but must not create a NAV row."""
    try:
        import pandas as pd
        p = Path(__file__).resolve().parents[1] / "data_store" / "meta" / "trade_calendar.parquet"
        df = pd.read_parquet(p)
        col = "trade_date" if "trade_date" in df.columns else df.columns[0]
        d8 = str(day).replace("-", "")[:8]
        return d8 in {str(x).replace("-", "")[:8] for x in df[col]}
    except Exception:
        return True


def selftest() -> int:
    good = ('x QMT_SNAPSHOT {"ts":"2026-11-06 14:45:00","account":{"total":1},'
            '"positions":{},"orders":[]}\n')
    obj = extract_last_snapshot(good)
    if obj.get("ts") != "2026-11-06 14:45:00":
        logger.error("SELFTEST_FAIL good snapshot")
        return 1
    second = good + 'QMT_SNAPSHOT {"ts":"2026-11-06 14:46:00","account":{},' \
                    '"positions":{"110092":[10,10,70.7,707,70.7]},"orders":[]}\n'
    obj = extract_last_snapshot(second)
    if obj.get("ts") != "2026-11-06 14:46:00":
        logger.error("SELFTEST_FAIL last snapshot")
        return 1
    bad = 'QMT_SNAPSHOT {"ts":"2026-11-06 14:46:00","account":{'
    try:
        extract_last_snapshot(bad)
    except ValueError:
        logger.info("SELFTEST_PASS")
        return 0
    logger.error("SELFTEST_FAIL bad snapshot was accepted")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=2222)
    parser.add_argument("--user", default="Administrator")
    parser.add_argument("--key", default="/root/.ssh/id_rsa")
    parser.add_argument("--date", default=date.today().isoformat())
    parser.add_argument("--log", default=None)
    parser.add_argument("--out", default="logs/qmt_snapshot_latest.json")
    parser.add_argument("--max-age-min", type=int, default=10)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    try:
        text = _fetch_log(args)
        snapshot = extract_last_snapshot(text)
        _validate_ts(snapshot, args.max_age_min)
    except Exception as exc:
        logger.error("snapshot failed: {}", exc)
        return 2
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "parsed_at": datetime.now().isoformat(timespec="seconds"),
        "source_log": args.log or DEFAULT_LOG.format(date=args.date.replace("-", "")),
        "snapshot": snapshot,
    }
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    tmp.replace(out)
    # 2027-01-01: archive daily snapshot for NAV/daily reconciliation history
    day = str(snapshot.get("ts", ""))[:10].replace("-", "")
    trading = len(day) == 8 and day.isdigit() and _is_trading_day(day)
    if len(day) == 8 and day.isdigit():
        if trading:
            adir = out.parent / "qmt_snapshot_archive"
            adir.mkdir(parents=True, exist_ok=True)
            ap = adir / ("snapshot_%s.json" % day)
            if not ap.exists():
                atmp = ap.with_name(ap.name + ".tmp")
                atmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
                                encoding="utf-8")
                atmp.replace(ap)
        else:
            logger.info("non-trading snapshot {}: update latest only, skip archive/NAV", day)
    logger.info("wrote {} ts={} positions={} orders={}",
                out, snapshot.get("ts"),
                len(snapshot.get("positions") or {}),
                len(snapshot.get("orders") or []))
    if trading:
        try:
            from qmt_nav_track import rebuild_and_save
            nav = rebuild_and_save()
            if nav is not None and not nav.empty:
                logger.info("NAV rebuild ok rows={} last={} nav_combined={}",
                            len(nav), str(nav.iloc[-1]["date"])[:10],
                            round(float(nav.iloc[-1]["nav_combined"]), 6))
        except Exception as exc:  # noqa: BLE001
            # NAV failure must be visible but must not block snapshot parsing/health
            logger.error("NAV rebuild failed after snapshot: {}", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
