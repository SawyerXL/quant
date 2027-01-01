"""预测前的消息面完整性检查（2026-11-01 漏检后新增）。

为什么：11-01 15:12 的央行/证监会座谈会已在 news_feed 里，但分析时
只看了 10-31 的事件文件 + news_feed 尾部 15 行；11-01 事件台账尚未生成，
且旧分类器被标题里的“证券公司/基金公司”触发 EXCLUDE“公司”判 material=0。
本脚本对指定日期（可 lookback）做全量扫描，输出 material 与政策会议
关键词命中；**没有 material 也必须写 no_material_event**。

用法：python scripts/news_precheck.py --date 2026-11-01
输出：logs/news_precheck_YYYYMMDD.json/.md；只读，不改预测/信号。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import news_event_ledger as nel

FEED = ROOT / "logs" / "news_feed.csv"
OUT_DIR = ROOT / "logs"
POLICY_PAT = (
    "座谈会", "召开会议", "资本市场工具", "回购增持再贷款",
    "央行", "人民银行", "证监会", "金融监管总局", "财政部", "发改委",
    "全国人大常委会", "国务院", "国常会", "政治局", "交易所", "上交所",
    "深交所", "北交所", "社保基金", "社会保障基金", "人社部",
    "先行赔付", "金融法", "证券法", "注册会计师", "注册制", "做市",
    "REITs", "LOF", "创业板", "科创板", "中长期资金", "长期资金",
    "稳市", "平准基金", "汇金", "印花税", "退市", "减持", "分红",
    "回购", "并购重组", "再融资", "市值管理", "投资者保护", "基金投顾",
    "公募基金", "改革", "新规", "管理办法", "指导意见", "实施细则",
    "公开征求意见", "规则", "指引", "指南", "资本市场")
CAPTURE_STATE = ROOT / "logs" / "news_capture_state.json"
REQUIRED_SOURCES = ("sina_global", "csrc", "sse", "szse", "mof", "gov_cn")
OFFICIAL_SOURCES = ("csrc", "sse", "szse", "mof", "gov_cn")
FOCUS_TERMS = ("先行赔付", "金融法", "证券法", "注册会计师", "社保基金",
               "社会保障基金", "资本市场", "证监会", "交易所", "做市",
               "REITs", "LOF", "注册制", "再融资", "并购重组", "市值管理",
               "中长期资金", "长期资金", "稳市", "平准基金", "汇金",
               "印花税", "退市", "减持", "分红", "公募基金", "基金投顾",
               "国常会", "国务院", "创业板", "科创板", "北交所", "改革")


def _norm_pub_time(v) -> str:
    s = str(v or "").strip()
    if len(s) >= 8 and s[:8].isdigit():
        base = f"{s[:4]}-{s[4:6]}-{s[6:8]}"
        rest = s[8:].strip()
        return base + (" " + rest[:8] if rest else " 00:00:00")
    return s[:19]


def scan(days: list[str], capture_state: Path | None = None) -> dict:
    rows = []
    n_feed_rows = 0
    feed_latest = ""
    if FEED.exists():
        with FEED.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                pt = _norm_pub_time(r.get("pub_time", ""))
                if pt:
                    feed_latest = max(feed_latest, pt)
                if pt[:10] not in days:
                    continue
                n_feed_rows += 1
                title = (r.get("title") or "").strip()
                if not title:
                    continue
                cat, hits = nel._classify(title)
                if not cat:
                    continue
                mat = bool(nel._material(title, cat))
                policy_hit = any(x in title for x in POLICY_PAT)
                if mat or policy_hit:
                    rows.append({
                        "pub_time": pt, "source": r.get("source", ""),
                        "category": cat, "material": int(mat),
                        "policy_hit": int(policy_hit),
                        "keywords": ",".join(hits),
                        "title": title[:300],
                    })
    rows.sort(key=lambda x: x["pub_time"])
    material = [r for r in rows if r["material"]]
    now = datetime.now()
    stale_h = None
    if feed_latest:
        try:
            stale_h = round((now - datetime.strptime(
                feed_latest[:19], "%Y-%m-%d %H:%M:%S")).total_seconds() / 3600, 2)
        except ValueError:
            stale_h = None
    state_path = Path(capture_state or CAPTURE_STATE)
    cov = {}
    cov_errors = []
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        srcs = state.get("sources") or {}
        now = datetime.now()
        def _age_h(ts):
            try:
                return (now - datetime.fromisoformat(str(ts))).total_seconds() / 3600.0
            except Exception:
                return None
        state_age = _age_h(state.get("ts"))
        if state_age is None:
            cov_errors.append("capture state ts missing/unparseable")
        elif state_age > 12:
            cov_errors.append(f"capture state stale: {state_age:.1f}h > 12h")
        for name in REQUIRED_SOURCES:
            ent = srcs.get(name) or {}
            ok = bool(ent.get("ok"))
            cov[name] = {"ok": ok, "last_success_at": ent.get("last_success_at"),
                         "error": ent.get("error")}
            if not ok:
                cov_errors.append(f"{name}: {ent.get('error') or 'not ok'}")
            else:
                last_age = _age_h(ent.get("last_success_at"))
                if last_age is None:
                    cov_errors.append(f"{name}: last_success_at missing")
                elif last_age > 12:
                    cov_errors.append(f"{name}: last success stale {last_age:.1f}h > 12h")
    except Exception as e:  # noqa: BLE001
        cov_errors.append(f"capture state unreadable: {type(e).__name__}: {str(e)[:80]}")
    return {
        "days": days,
        "n_feed_rows": n_feed_rows,
        "n_scanned": len(rows),
        "n_material": len(material),
        "n_policy_hit": sum(r["policy_hit"] for r in rows),
        "material": material,
        "policy_hits": [r for r in rows if r["policy_hit"]],
        "no_material_event": len(material) == 0,
        "feed_latest": feed_latest,
        "feed_stale_hours": stale_h,
        "feed_stale": bool(stale_h is not None and stale_h > 12),
        "no_data": n_feed_rows == 0,
        "source_coverage": cov,
        "coverage_errors": cov_errors,
        "feed_incomplete": bool(cov_errors),
        "official_highlights": [
            {k: r.get(k) for k in ("pub_time", "source", "category", "title")}
            for r in rows if r.get("source") in OFFICIAL_SOURCES],
        "policy_focus": [
            {k: r.get(k) for k in ("pub_time", "source", "category", "material", "title")}
            for r in rows if r.get("policy_hit")
            and any(k in r.get("title", "") for k in FOCUS_TERMS)],
    }


def _previous_trading_day(target: date):
    """Return last trading day strictly before target, or None if unavailable."""
    try:
        import pandas as pd
        p = ROOT / "data_store" / "meta" / "trade_calendar.parquet"
        df = pd.read_parquet(p)
        col = "trade_date" if "trade_date" in df.columns else df.columns[0]
        days = sorted({str(x)[:10] for x in df[col] if str(x)[:10] < target.isoformat()})
        return date.fromisoformat(days[-1]) if days else None
    except Exception:
        return None


def effective_lookback(target: date, requested: int) -> int:
    """Expand lookback across weekends/holidays and to a weekly policy window.

    Minimum 7 natural days so a Monday precheck sees the prior week's reforms
    (e.g. 2026-12-29 SSE/SZSE market-making rules) and not only Friday's file.
    """
    prev = _previous_trading_day(target)
    gap = max(0, (target - prev).days) if prev else 0
    return max(int(requested), gap, 7)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=date.today().isoformat())
    ap.add_argument("--lookback", type=int, default=1,
                    help="同时扫描前 N 个自然日（默认 1）")
    args = ap.parse_args()
    d0 = datetime.strptime(args.date, "%Y-%m-%d").date()
    eff_lb = effective_lookback(d0, args.lookback)
    days = [(d0 - timedelta(days=i)).isoformat()
            for i in range(eff_lb + 1)]
    out = scan(days)
    out["requested_lookback"] = args.lookback
    out["effective_lookback"] = eff_lb
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    p = OUT_DIR / f"news_precheck_{d0.strftime('%Y%m%d')}.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [
        f"# 消息面预检 {args.date}（lookback={args.lookback}）",
        "",
        f"- 扫描日：{', '.join(days)}；feed行：{out['n_feed_rows']}；"
        f"候选/关键词命中：{out['n_scanned']}；"
        f"material=1：{out['n_material']}；policy_hit：{out['n_policy_hit']}；"
        f"feed_latest={out['feed_latest']}；"
        f"stale={out['feed_stale_hours']}h。",
    ]
    if out["no_data"]:
        lines.append("- **NO_DATA**：目标窗口 feed 无行，不能声称“无事件”。")
    elif out["feed_stale"]:
        lines.append("- **FEED_STALE**：feed 超过 12h 未更新，不能声称“无事件”。")
    if out.get("feed_incomplete"):
        lines.append("- **FEED_INCOMPLETE**：官方源未全部覆盖成功，"
                     "不能声称“无事件”：")
        for x in out.get("coverage_errors") or []:
            lines.append(f"  - {x}")
    else:
        lines.append(f"- source coverage ok: {', '.join(REQUIRED_SOURCES)}")
    if out.get("official_highlights"):
        lines += ["", "**官方源命中（证监会/上交所/深交所/财政部/中国政府网，优先人工复核）**："]
        for r in out["official_highlights"][:40]:
            lines.append(f"- `{r['pub_time']}` [{r['source']}] {r['title'][:160]}")
    if out.get("policy_focus"):
        lines += ["", "**改革/资本市场重点关键词命中（前40条）**："]
        for r in out["policy_focus"][:40]:
            lines.append(f"- `{r['pub_time']}` [{r['source']}/{r['category']}] "
                         f"material={r['material']} {r['title'][:160]}")
    if out["no_material_event"]:
        lines.append("- **no_material_event**：未发现重大国内政策事件。")
    else:
        lines += ["", "| 时间 | 类别 | material | policy_hit | 标题 |",
                  "|---|---|---:|---:|---|"]
        for r in out["material"]:
            lines.append(f"| {r['pub_time']} | {r['category']} | "
                         f"{r['material']} | {r['policy_hit']} | "
                         f"{r['title'][:100]} |")
    if out["policy_hits"]:
        lines += ["", "**政策关键词命中（含 material=0，需人工复核）**："]
        for r in out["policy_hits"]:
            lines.append(f"- `{r['pub_time']}` [{r['category']}] "
                         f"material={r['material']} {r['title'][:160]}")
    lines += ["", f"JSON: `{p}`"]
    md = OUT_DIR / f"news_precheck_{d0.strftime('%Y%m%d')}.md"
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
