#!/usr/bin/env python3
# coding: utf-8
"""Check the installed crontab against the China-adapted desk calendar (read-only)."""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CAL = ROOT / "config" / "desk_calendar.json"
DEFAULT_CRON = Path("/var/spool/cron/crontabs/root")


def _field_match(field: str, val: int) -> bool:
    field = field.strip()
    if field == "*":
        return True
    for part in field.split(","):
        part = part.strip()
        if "/" in part:
            base, step = part.split("/", 1)
            try:
                step = int(step)
            except ValueError:
                continue
            if base == "*":
                if val % step == 0:
                    return True
            elif "-" in base:
                lo, hi = base.split("-", 1)
                try:
                    if int(lo) <= val <= int(hi) and (val - int(lo)) % step == 0:
                        return True
                except ValueError:
                    pass
        elif "-" in part:
            try:
                lo, hi = part.split("-", 1)
                if int(lo) <= val <= int(hi):
                    return True
            except ValueError:
                pass
        else:
            try:
                if int(part) == val:
                    return True
            except ValueError:
                pass
    return False


def _days_match(field: str, days: str) -> bool:
    if days == "daily":
        return field.strip() == "*"
    if days == "trading":
        # 周一到周五：接受 1-5 或等价的逗号列表
        tok = field.strip()
        if tok == "1-5":
            return True
        if "," in tok:
            return all(_field_match(tok, d) for d in range(1, 6))
        return False
    if days == "monday":
        return _field_match(field, 1)
    if days == "sunday":
        return _field_match(field, 0)
    return True


def parse_cron(text: str) -> list[dict]:
    out = []
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        parts = s.split()
        if len(parts) < 6:
            continue
        if "=" in parts[0]:
            continue
        minute, hour, dom, mon, dow = parts[:5]
        if not all(c in "0123456789*/,-" for c in minute + hour + dow):
            continue
        out.append({"minute": minute, "hour": hour, "dom": dom,
                    "mon": mon, "dow": dow, "cmd": " ".join(parts[5:])})
    return out


def check(calendar_path: Path | str = DEFAULT_CAL,
          crontab_path: Path | str = DEFAULT_CRON) -> dict:
    cal = json.loads(Path(calendar_path).read_text(encoding="utf-8"))
    cpath = Path(crontab_path)
    if not cpath.exists():
        return {"ok": False, "error": f"crontab missing: {cpath}",
                "checkpoints": [], "missing": ["crontab"]}
    rows = parse_cron(cpath.read_text(encoding="utf-8", errors="ignore"))
    results = []
    for cp in cal.get("checkpoints", []):
        script = cp.get("script", "")
        hh, mm = [int(x) for x in cp.get("time", "00:00").split(":")]
        matched = None
        for row in rows:
            if Path(script).name not in row["cmd"]:
                continue
            if (_field_match(row["minute"], mm)
                    and _field_match(row["hour"], hh)
                    and _days_match(row["dow"], cp.get("days", "trading"))):
                matched = row
                break
        results.append({**cp, "ok": matched is not None,
                        "matched": matched})
    missing = [r for r in results if not r["ok"]]
    return {"ok": not missing, "calendar_version": cal.get("version"),
            "crontab": str(cpath), "n_checkpoints": len(results),
            "n_missing": len(missing),
            "missing": [f"{r['time']} {r['script']}" for r in missing],
            "checkpoints": [{"time": r["time"], "script": r["script"],
                             "role": r.get("role"), "days": r.get("days"),
                             "ok": r["ok"]} for r in results]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--calendar", default=str(DEFAULT_CAL))
    ap.add_argument("--crontab", default=str(DEFAULT_CRON))
    ap.add_argument("--out-dir", default=str(ROOT / "reports" / "desk"))
    ap.add_argument("--date", default=None)
    a = ap.parse_args(argv)
    res = check(a.calendar, a.crontab)
    day = a.date or datetime.now().strftime("%Y%m%d")
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    jp = out_dir / f"calendar_check_{day}.json"
    mp = out_dir / f"calendar_check_{day}.md"
    jp.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [f"# A股交易台日历核查 {day}", "",
             f"- calendar: {res.get('calendar_version')}",
             f"- checkpoints: {res.get('n_checkpoints')}；missing: {res.get('n_missing')}",
             f"- ok: {res.get('ok')}"]
    if res.get("missing"):
        lines += ["", "## 缺失检查点"] + [f"- {x}" for x in res["missing"]]
    lines += ["", "## 检查点", "", "| 时间 | 脚本 | 角色 | 状态 |", "|---|---|---|---|"]
    for c in res.get("checkpoints", []):
        lines.append(f"| {c['time']} | {c['script']} | {c['role']} | "
                     f"{'OK' if c['ok'] else 'MISSING'} |")
    mp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"ok": res.get("ok"), "n_missing": res.get("n_missing"),
                      "missing": res.get("missing"), "md": str(mp)},
                     ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
