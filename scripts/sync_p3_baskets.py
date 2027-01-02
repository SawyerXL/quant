#!/usr/bin/env python3
# coding: utf-8
"""Build (optional) and sync basket CSVs from Linux staging to Windows sim dirs.

Why: the no-GUI research chain needs the QMT built-in models to receive fresh
baskets without hand copying.  Every upload is SHA-256 verified, and the
manifest must be complete and dated today before anything is uploaded.
This script never places orders and never touches the real-account directory.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import pandas as pd  # noqa: E402
from loguru import logger  # noqa: E402

from build_qmt_baskets import (  # noqa: E402
    BasketError,
    DEFAULT_SIGNAL_DIR,
    DEFAULT_OUT_DIR,
    INDUSTRY_FILE,
    build,
)

SIM_ROOT = "C:/quant_sim"
P3_DIR = SIM_ROOT + "/p3_stock_baskets"
P1_DIR = SIM_ROOT + "/p1_baskets"
STATE_FILE = ROOT / "logs" / "p3_basket_sync_state.json"
REQUIRED_BASKETS = ("target_a_g0.csv", "target_a_g1.csv", "target_cb.csv")


class SyncError(RuntimeError):
    pass


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_trading_day(day: date, cal_path: Path | None = None) -> bool:
    p = cal_path or (ROOT / "data_store" / "meta" / "trade_calendar.parquet")
    if not p.exists():
        raise SyncError("trade_calendar missing: %s" % p)
    df = pd.read_parquet(p)
    col = "trade_date" if "trade_date" in df.columns else df.columns[0]
    days = {str(x)[:10] for x in df[col]}
    return day.isoformat() in days


def capital_config_blocked(issues=None) -> str | None:
    """Fail closed before uploading baskets when capital/risk config drifts."""
    if issues is None:
        try:
            import check_config_alignment as _cca
            issues = _cca.capital_alignment_issues()
        except Exception as exc:  # noqa: BLE001
            return "capital config check failed: %s" % exc
    if issues:
        return "capital config drift: %s" % "; ".join(str(x) for x in issues)
    return None


def validate_manifest(staging: Path, require_date: str | None = None) -> dict:
    mp = staging / "manifest.json"
    if not mp.exists():
        raise SyncError("manifest missing: %s" % mp)
    try:
        manifest = json.loads(mp.read_text(encoding="utf-8"))
    except Exception as exc:
        raise SyncError("manifest unreadable: %s" % exc)
    dates = manifest.get("signal_dates") or {}
    for key in ("g0", "g1", "cb"):
        if key not in dates:
            raise SyncError("manifest signal_dates missing %s" % key)
    if len(set(dates.values())) != 1:
        raise SyncError("signal dates differ: %s" % dates)
    if require_date and any(str(v) != require_date for v in dates.values()):
        raise SyncError("stale signal date %s != %s" % (dates, require_date))
    for name in REQUIRED_BASKETS:
        info = (manifest.get("baskets") or {}).get(name)
        if not info or info.get("complete") is not True:
            raise SyncError("basket incomplete/missing in manifest: %s" % name)
        fp = staging / name
        if not fp.exists():
            raise SyncError("basket file missing: %s" % fp)
        if _sha256_file(fp) != info.get("sha256"):
            raise SyncError("basket sha mismatch: %s" % name)
    ind = manifest.get("industry") or {}
    ip = staging / INDUSTRY_FILE
    if not ip.exists():
        raise SyncError("industry basket missing: %s" % ip)
    if _sha256_file(ip) != ind.get("sha256"):
        raise SyncError("industry sha mismatch")
    return manifest


def plan_uploads(staging: Path, root: Path = ROOT) -> List[Tuple[str, Path, str]]:
    return [
        ("target_a_g0.csv", staging / "target_a_g0.csv",
         P3_DIR + "/target_a_g0.csv"),
        ("target_a_g1.csv", staging / "target_a_g1.csv",
         P3_DIR + "/target_a_g1.csv"),
        (INDUSTRY_FILE, staging / INDUSTRY_FILE,
         P3_DIR + "/" + INDUSTRY_FILE),
        ("p3_stock_plan.py", root / "qmt_builtin" / "p3_stock_plan.py",
         P3_DIR + "/p3_stock_plan.py"),
        ("target_cb.csv", staging / "target_cb.csv",
         P1_DIR + "/target_cb.csv"),
        ("p1_target_a_g0.csv", staging / "target_a_g0.csv",
         P1_DIR + "/target_a_g0.csv"),
        ("p1_target_a_g1.csv", staging / "target_a_g1.csv",
         P1_DIR + "/target_a_g1.csv"),
        ("p1_industry_code.csv", staging / INDUSTRY_FILE,
         P1_DIR + "/" + INDUSTRY_FILE),
        ("manifest.json", staging / "manifest.json",
         P1_DIR + "/manifest.json"),
        ("manifest_p3.json", staging / "manifest.json",
         P3_DIR + "/manifest.json"),
    ]


def _ssh_cmd(host: str, port: int, user: str, key: str) -> List[str]:
    return [
        "ssh", "-T", "-p", str(port), "-i", str(key),
        "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
        "%s@%s" % (user, host),
    ]


def manual_lock_blocked(local_lock: bool, remote_state: str) -> str | None:
    if local_lock:
        return "manual_exec_lock present (local)"
    if remote_state == "LOCK":
        return "manual_exec_lock present (windows)"
    if remote_state != "NO_LOCK":
        return "manual lock state unreadable: %s" % remote_state
    return None


def remote_lock_state(host: str, port: int, user: str, key: str) -> str:
    ps = ("if (Test-Path -LiteralPath 'H:/quant/logs/manual_exec_lock.json') "
          "{ Write-Output 'LOCK' } else { Write-Output 'NO_LOCK' }")
    cmd = _ssh_cmd(host, port, user, key) + [
        'powershell -NoProfile -Command "%s"' % ps]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise SyncError("manual lock check timeout")
    if proc.returncode != 0:
        raise SyncError("manual lock check failed rc=%s %s" % (
            proc.returncode, proc.stderr.decode("utf-8", "replace")[:200]))
    lines = proc.stdout.decode("utf-8", "replace").strip().splitlines()
    return lines[-1].strip() if lines else "UNKNOWN"


def ensure_remote_dirs(host: str, port: int, user: str, key: str) -> None:
    ps = ("New-Item -ItemType Directory -Force -Path "
          "'C:/quant_sim/p3_stock_baskets','C:/quant_sim/p1_baskets' "
          "| Out-Null")
    cmd = _ssh_cmd(host, port, user, key) + [
        'powershell -NoProfile -Command "%s"' % ps]
    proc = subprocess.run(cmd, capture_output=True, timeout=60)
    if proc.returncode != 0:
        raise SyncError("mkdir failed rc=%s %s" % (
            proc.returncode, proc.stderr.decode("utf-8", "replace")[:200]))


def upload_bytes(remote_path: str, data: bytes, host: str, port: int,
                 user: str, key: str) -> str:
    local_hash = hashlib.sha256(data).hexdigest()
    # gzip keeps the 70KB industry CSV under ~23KB base64; raw 90KB stdin
    # was observed to hang Windows PowerShell ReadToEnd past 90s.
    b64 = base64.b64encode(gzip.compress(data))
    tmp = remote_path + ".tmp"
    ps = (
        "$ErrorActionPreference='Stop'; "
        "$b=[Console]::In.ReadToEnd(); "
        "$raw=[Convert]::FromBase64String($b); "
        "$ms=New-Object IO.MemoryStream(,$raw); "
        "$gz=New-Object IO.Compression.GZipStream($ms,"
        "[IO.Compression.CompressionMode]::Decompress); "
        "$out=New-Object IO.MemoryStream; $gz.CopyTo($out); "
        "$gz.Dispose(); $ms.Dispose(); "
        "[IO.File]::WriteAllBytes('%s', $out.ToArray()); "
        "$out.Dispose(); "
        "Move-Item -Force -LiteralPath '%s' -Destination '%s'; "
        "(Get-FileHash -Algorithm SHA256 -LiteralPath '%s').Hash.ToLower()"
        % (tmp, tmp, remote_path, remote_path))
    cmd = _ssh_cmd(host, port, user, key) + [
        'powershell -NoProfile -Command "%s"' % ps]
    proc = subprocess.run(cmd, input=b64, capture_output=True, timeout=90)
    if proc.returncode != 0:
        raise SyncError("upload failed rc=%s path=%s err=%s" % (
            proc.returncode, remote_path,
            proc.stderr.decode("utf-8", "replace")[:200]))
    lines = proc.stdout.decode("utf-8", "replace").strip().splitlines()
    remote_hash = lines[-1].strip().lower() if lines else ""
    if remote_hash != local_hash:
        raise SyncError("sha mismatch %s remote=%s local=%s" % (
            remote_path, remote_hash[:12], local_hash[:12]))
    return local_hash


def write_state(state: Dict[str, Any], path: Path = STATE_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    tmp.replace(path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--signal-dir", default=str(DEFAULT_SIGNAL_DIR))
    ap.add_argument("--staging-dir", default=str(DEFAULT_OUT_DIR))
    ap.add_argument("--as-of", default=date.today().isoformat())
    ap.add_argument("--build", action="store_true",
                    help="rebuild staging from signals before syncing")
    ap.add_argument("--max-age-days", type=int, default=3)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=2222)
    ap.add_argument("--user", default="Administrator")
    ap.add_argument("--key", default="/root/.ssh/id_rsa")
    ap.add_argument("--state", default=str(STATE_FILE))
    args = ap.parse_args()
    as_of = date.fromisoformat(args.as_of)
    staging = Path(args.staging_dir)
    state_path = Path(args.state)
    state: Dict[str, Any] = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "date": as_of.isoformat(), "ok": False, "skipped": None,
        "error": None, "signal_dates": None, "files": {},
    }
    try:
        if not is_trading_day(as_of):
            state.update(ok=True, skipped="non_trading_day")
            write_state(state, state_path)
            logger.info("non-trading day {}, skip basket sync", as_of)
            return 0
        cfg_reason = capital_config_blocked()
        if cfg_reason:
            raise SyncError(cfg_reason)
        local_lock = (ROOT / "logs" / "manual_exec_lock.json").exists()
        remote_state = remote_lock_state(args.host, args.port, args.user,
                                         args.key)
        lock_reason = manual_lock_blocked(local_lock, remote_state)
        if lock_reason:
            raise SyncError(lock_reason)
        if args.build:
            try:
                build(Path(args.signal_dir), staging, as_of,
                      args.max_age_days)
            except BasketError as exc:
                raise SyncError("build failed: %s" % exc)
        manifest = validate_manifest(staging, require_date=as_of.isoformat())
        state["signal_dates"] = manifest.get("signal_dates")
        ensure_remote_dirs(args.host, args.port, args.user, args.key)
        for name, src, remote in plan_uploads(staging):
            if not src.exists():
                raise SyncError("local file missing: %s" % src)
            digest = upload_bytes(remote, src.read_bytes(),
                                  args.host, args.port, args.user, args.key)
            state["files"][name] = {"remote": remote, "sha256": digest}
            logger.info("synced {} -> {} sha256={}", name, remote,
                        digest[:12])
        state["ok"] = True
        write_state(state, state_path)
        logger.info("BASKET_SYNC_PASS as_of={} files={}", as_of,
                    len(state["files"]))
        return 0
    except Exception as exc:  # noqa: BLE001
        state["ok"] = False
        state["error"] = str(exc)[:300]
        write_state(state, state_path)
        logger.error("BASKET_SYNC_FAIL: {}", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
