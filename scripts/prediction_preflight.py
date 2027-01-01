# coding: utf-8
"""预测登记前的硬前置检查（2026-11-02 复盘后新增）。

为什么：11-01 的新闻预检文件 mtime=19:52，晚于 19:37/19:44 两次预测登记；
15:12/16:22 的央行/证监会会议靠人工补入，不是预检送入。charter §6.4 已写
“预检 mtime 必须早于登记”，本脚本把该规则变成可执行检查。

只读；输出 logs/prediction_preflight_YYYYMMDD.json。失败返回非零，不登记预测。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"
LEDGER = LOGS / "prediction_ledger.csv"


def _load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        return {"_read_error": repr(e)}


def _manual_rows(market_date: str, ledger: Path) -> list[dict]:
    if not ledger.exists():
        return []
    out = []
    with ledger.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if str(r.get("market_date", "")) != market_date:
                continue
            # auto-base 是兜底登记，不要求预检；只检查人工/覆盖登记。
            if "auto=base" in str(r.get("features", "")):
                continue
            out.append(r)
    return out


def _parse_ts(value: str):
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _preopen_confirmation(market_date: str, manual: list[dict]) -> tuple[bool, str | None]:
    """预测若在目标日 09:00 前登记，必须有 09:00 后的确认/修订。

    2026-11-03/04 两连错：两次预测都在美股收盘前登记，09:03 已知
    SOX/ADR 后没有回填；这里把“preopen 未确认”变成可见告警。
    auto-base 不参与（已由 _manual_rows 排除）。
    """
    if not manual:
        return True, None
    cutoff = datetime.fromisoformat(market_date + "T09:00:00")
    latest = max((_parse_ts(r.get("registered_at", "")) for r in manual),
                 default=None)
    if latest is None:
        return False, "人工预测登记时间无法解析"
    if latest < cutoff:
        return False, (
            "preopen_unconfirmed: 最后人工登记 %s 早于目标日 09:00；"
            "需在 09:00 后登记确认或修订" % latest.isoformat(timespec="seconds")
        )
    return True, None


def _preopen_snapshot(market_date: str, logs_dir: Path) -> tuple[dict | None, str]:
    """09:03 外围快照的存在性/新鲜度；缺失不 fail，但必须可见。

    快照由 preopen_check.py 写盘。没有快照的“确认”只是时间戳，不是
    真正看过 A50/ADR/SOX；所以单独给 preopen_snapshot_* 告警。
    """
    p = logs_dir / ("preopen_snapshot_%s.json" % market_date.replace("-", ""))
    if not p.exists():
        return None, "missing"
    data = _load_json(p)
    if data.get("_read_error"):
        return None, "unreadable"
    cutoff = datetime.fromisoformat(market_date + "T09:00:00")
    mtime = datetime.fromtimestamp(p.stat().st_mtime)
    as_of = _parse_ts(data.get("as_of", ""))
    if (as_of and as_of < cutoff) or (not as_of and mtime < cutoff):
        return data, "stale"
    return data, "ok"


def check(
    market_date: str,
    news_date: str | None = None,
    logs_dir: Path | None = None,
    ledger: Path | None = None,
    now: datetime | None = None,
) -> dict:
    """检查 target 的公告日预检是否早于所有人工预测登记。

    news_date 默认 = market_date 前一个自然日（与 11-01→11-02 的实际口径一致）。
    """
    logs_dir = Path(logs_dir or LOGS)
    ledger = Path(ledger or (logs_dir / "prediction_ledger.csv"))
    now = now or datetime.now()
    if news_date is None:
        news_date = (date.fromisoformat(market_date) - timedelta(days=1)).isoformat()

    stamp = market_date.replace("-", "")
    news_stamp = news_date.replace("-", "")
    precheck = logs_dir / ("news_precheck_%s.json" % news_stamp)
    fails, warns = [], []
    manual = _manual_rows(market_date, ledger)

    data = {}
    mtime = None
    if not precheck.exists():
        fails.append("缺少预检文件 %s" % precheck.name)
    else:
        mtime = datetime.fromtimestamp(precheck.stat().st_mtime)
        data = _load_json(precheck)
        if data.get("_read_error"):
            fails.append("预检文件读取失败: %s" % data["_read_error"])
        if data.get("no_data"):
            fails.append("预检 NO_DATA：窗口无新闻行，不能声称无事件")
        if data.get("feed_stale"):
            fails.append("预检 FEED_STALE：feed 超过 12h 未更新")
        if data.get("feed_incomplete"):
            detail = "; ".join(str(x) for x in (data.get("coverage_errors") or []))[:300]
            fails.append("预检 FEED_INCOMPLETE：官方新闻源覆盖不完整，"
                         "不能声称无事件" + (f" ({detail})" if detail else ""))
        # 预检必须早于最终（最新）人工预测登记；同目标日更早的登记可被
        # 盘前确认/修订行取代，夜间自动重跑 precheck 不应把有效修订判晚。
        late = []
        latest = None
        for r in manual:
            ts = _parse_ts(r.get("registered_at", ""))
            if ts and (latest is None or ts > latest[0]):
                latest = (ts, r.get("registered_at"))
        if latest and mtime and mtime > latest[0]:
            late.append(latest[1])
        if late:
            fails.append(
                "预检 mtime=%s 晚于预测登记 %s；必须重跑预检并重新登记"
                % (mtime.isoformat(timespec="seconds"), late)
            )

    material = data.get("material") or []
    policy_hits = data.get("policy_hits") or []
    if material:
        warns.append("存在 %d 条 material 事件；预测卡必须显式处理" % len(material))
    if policy_hits:
        warns.append(
            "存在 %d 条 policy_hit（含 material=0）；必须人工复核"
            % len(policy_hits)
        )
    preopen_ok, preopen_msg = _preopen_confirmation(market_date, manual)
    if not preopen_ok and preopen_msg:
        warns.append(preopen_msg)
    snap, snap_state = _preopen_snapshot(market_date, logs_dir)
    if manual and snap_state == "missing":
        warns.append("preopen_snapshot_missing: 缺少 09:03 外围快照；"
                     "确认没有真正看过 A50/ADR/SOX")
    elif manual and snap_state == "stale":
        warns.append("preopen_snapshot_stale: 09:03 外围快照早于目标日 09:00")
    elif manual and snap_state == "unreadable":
        warns.append("preopen_snapshot_unreadable: 09:03 外围快照无法解析")

    out = {
        "market_date": market_date,
        "news_date": news_date,
        "precheck": str(precheck),
        "precheck_mtime": mtime.isoformat(timespec="seconds") if mtime else None,
        "status": "pass" if not fails else "fail",
        "fails": fails,
        "warns": warns,
        "n_material": len(material),
        "n_policy_hit": len(policy_hits),
        "preopen_confirmed": preopen_ok,
        "preopen_snapshot_state": snap_state,
        "preopen_snapshot": {
            "as_of": (snap or {}).get("as_of"),
            "a50_chg_pct": ((snap or {}).get("a50") or {}).get("chg_pct"),
            "usdcnh": ((snap or {}).get("usdcnh") or {}).get("last"),
            "sox_chg_pct": ((snap or {}).get("sox") or {}).get("chg_pct"),
            "errors": (snap or {}).get("errors", []),
        } if snap else None,
        "material_titles": [r.get("title", "")[:160] for r in material],
        "policy_titles": [r.get("title", "")[:160] for r in policy_hits],
        "manual_predictions": [
            {"registered_at": r.get("registered_at"), "p_up": r.get("p_up"),
             "direction": r.get("direction")}
            for r in manual
        ],
        "as_of": now.isoformat(timespec="seconds"),
    }
    logs_dir.mkdir(parents=True, exist_ok=True)
    out_path = logs_dir / ("prediction_preflight_%s.json" % stamp)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--market-date", required=True,
                    help="目标交易日 YYYY-MM-DD")
    ap.add_argument("--news-date", default=None,
                    help="公告日 YYYY-MM-DD；默认目标日前一自然日")
    a = ap.parse_args()
    res = check(a.market_date, a.news_date)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if res["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
