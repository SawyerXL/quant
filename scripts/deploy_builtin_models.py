#!/usr/bin/env python3
# coding: utf-8
"""Deploy built-in QMT model files by file-drop (no GUI, no model run).

Why: QMT's "new strategy" dialog is a Qt owned modal that CUA cannot enumerate;
its Python model list is backed by flat .py files under the terminal's python
directory.  Copying uniquely named files there is equivalent to import but
requires no GUI click.  This script never starts a model and never places an
order; --dry-run is the default, --apply is explicit.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE_FILE = ROOT / "logs" / "qmt_model_deploy_state.json"
MODELS = {
    "MODEL_P3_STOCK_EXECUTE_DAILY.py":
        ROOT / "qmt_builtin" / "model_p3_stock_execute_ready.py",
    "MODEL_P2_CB_EXECUTE_DAILY.py":
        ROOT / "qmt_builtin" / "model_p2_cb_execute_ready.py",
}
SSH = ["ssh", "-T", "-p", "2222", "-i", "/root/.ssh/id_rsa",
       "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
       "Administrator@127.0.0.1"]
WILD_DIR = r"F:\*交易端模拟\python"


def _ps(script: str, stdin: bytes | None = None,
        timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        SSH + ['powershell -NoProfile -Command "%s"' % script],
        input=stdin, capture_output=True, timeout=timeout)


def _remote_states() -> dict[str, str | None]:
    names = list(MODELS)
    ps = (
        "$ErrorActionPreference='Stop'; "
        "$d=(Get-ChildItem -Path '%s' -Directory | Select-Object -First 1); "
        "if (-not $d) { Write-Output 'NO_DIR'; exit 3 }; "
        "foreach ($n in @(%s)) { "
        "$p=Join-Path $d.FullName $n; "
        "if (Test-Path -LiteralPath $p) { "
        "$h=(Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash.ToLower(); "
        "Write-Output ($n+' EXISTS '+$h) } else { "
        "Write-Output ($n+' ABSENT') } }"
        % (WILD_DIR, ",".join("'%s'" % n for n in names)))
    r = _ps(ps)
    if r.returncode != 0:
        raise RuntimeError("resolve QMT python dir failed: %s" %
                           r.stderr.decode("utf-8", "replace")[:300])
    out: dict[str, str | None] = {}
    for line in r.stdout.decode("utf-8", "replace").splitlines():
        for n in names:
            if line.startswith(n + " "):
                tail = line[len(n) + 1:].strip()
                out[n] = tail.split()[-1].lower() if tail.startswith(
                    "EXISTS") else None
    return out


def _upload(remote_name: str, data: bytes) -> str:
    local_hash = hashlib.sha256(data).hexdigest()
    b64 = base64.b64encode(data)
    ps = (
        "$ErrorActionPreference='Stop'; "
        "$d=(Get-ChildItem -Path '%s' -Directory | Select-Object -First 1); "
        "if (-not $d) { Write-Output 'NO_DIR'; exit 3 }; "
        "$p=Join-Path $d.FullName '%s'; "
        "$b=[Console]::In.ReadToEnd(); "
        "[IO.File]::WriteAllBytes(($p+'.tmp'), [Convert]::FromBase64String($b)); "
        "Move-Item -Force -LiteralPath ($p+'.tmp') -Destination $p; "
        "(Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash.ToLower()"
        % (WILD_DIR, remote_name))
    r = _ps(ps, stdin=b64, timeout=90)
    if r.returncode != 0:
        raise RuntimeError("upload %s failed rc=%s %s" % (
            remote_name, r.returncode,
            r.stderr.decode("utf-8", "replace")[:300]))
    lines = r.stdout.decode("utf-8", "replace").strip().splitlines()
    got = lines[-1].strip().lower() if lines else ""
    if got != local_hash:
        raise RuntimeError("sha mismatch %s remote=%s local=%s" % (
            remote_name, got[:12], local_hash[:12]))
    return local_hash


def write_state(state: dict, path: Path = STATE_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    tmp.replace(path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true",
                    help="actually copy files into QMT python dir")
    ap.add_argument("--force", action="store_true",
                    help="overwrite a different existing target file")
    args = ap.parse_args()
    state = {"ts": datetime.now().isoformat(timespec="seconds"),
             "date": date.today().isoformat(), "ok": False,
             "mode": "apply" if args.apply else "dry_run",
             "files": {}, "error": None,
             "warning": ("QMT 现有模型文件在磁盘上是 base64url 加密存储；"
                         "plaintext .py 投放后是否出现在模型列表未经证实，"
                         "若 QMT 未识别需用 GUI 导入/用户确认")}
    try:
        remote = _remote_states()
        local = {n: p for n, p in MODELS.items()}
        for n, p in local.items():
            data = p.read_bytes()
            lh = hashlib.sha256(data).hexdigest()
            rh = remote.get(n)
            entry = {"local_sha256": lh, "remote_sha256": rh,
                     "remote_name": n, "action": None}
            if rh is None:
                entry["action"] = "copy"
            elif rh == lh:
                entry["action"] = "already_same"
            elif args.force:
                entry["action"] = "overwrite"
            else:
                raise RuntimeError(
                    "remote %s exists with different sha (%s != %s); "
                    "refusing without --force" % (n, rh[:12], lh[:12]))
            state["files"][n] = entry
            print("%s: %s remote=%s local=%s" % (
                n, entry["action"], (rh or "ABSENT")[:12], lh[:12]))
        if args.apply:
            for n, p in local.items():
                entry = state["files"][n]
                if entry["action"] in ("copy", "overwrite"):
                    entry["remote_sha256"] = _upload(n, p.read_bytes())
                    entry["action"] = "copied"
                    print("%s: copied sha=%s" % (
                        n, entry["remote_sha256"][:12]))
        state["ok"] = True
        write_state(state)
        return 0
    except Exception as exc:  # noqa: BLE001
        state["error"] = str(exc)[:400]
        write_state(state)
        print("DEPLOY_FAIL: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
