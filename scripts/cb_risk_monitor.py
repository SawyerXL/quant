#!/usr/bin/env python3
# coding: utf-8
"""CB 腿左尾/信用/集中度只读监控（2027-01-02，研究项目 #2）。

只读当前内置快照中的 CB 持仓，输出：
- 集中度（单券/前3/前5、行业）
- 信用（评级、当前 ST 正股）
- 到期/强赎观察（cb_expiry_watch 最后交易日/到期日）
- 价格/流动性描述（20日收益、20日均量、回撤）
不接信号、不改仓位、不下单；阈值是描述性未回测，不作交易规则。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import pandas as pd  # noqa: E402

from builtin_snapshot import load_builtin_snapshot  # noqa: E402

SNAPSHOT = ROOT / "logs" / "qmt_snapshot_latest.json"
META = ROOT / "data_store" / "meta"
CB_DAILY = ROOT / "data_store" / "convertible_bonds" / "daily"
OUT_DIR = ROOT / "reports" / "desk"
CB_PREFIX = ("110", "111", "113", "118", "123", "127", "128")


def _asof(ts: str) -> pd.Timestamp:
    return pd.Timestamp(str(ts)[:10])


def build(snapshot_path: Path | str = SNAPSHOT) -> dict:
    bs = load_builtin_snapshot(snapshot_path)
    if bs.get("status") != "ok":
        raise RuntimeError(f"builtin snapshot unavailable: {bs.get('status')} "
                           f"{bs.get('error')}")
    snap = bs.get("snapshot") or {}
    asof = _asof(snap.get("ts", ""))
    pos = {c: v for c, v in (bs.get("positions") or {}).items()
           if str(c)[:3] in CB_PREFIX and v.get("volume", 0) > 0}
    uni = pd.read_parquet(META / "cb_universe.parquet")
    uni["code"] = uni["code"].astype(str).str.zfill(6)
    uni["stock_code"] = uni["stock_code"].astype(str).str.zfill(6)
    uni_map = uni.set_index("code").to_dict("index")
    info = pd.read_parquet(META / "stock_info_full.parquet")
    info["code"] = info["code"].astype(str).str.zfill(6)
    info_map = info.set_index("code").to_dict("index")
    snaps = pd.read_parquet(META / "cb_snapshots.parquet")
    snaps["snap_date"] = pd.to_datetime(snaps["snap_date"])
    latest = snaps["snap_date"].max()
    snap_rows = snaps[snaps["snap_date"] == latest].copy()
    snap_rows["code"] = snap_rows["code"].astype(str).str.zfill(6)
    rating_map = snap_rows.set_index("code")["rating"].to_dict()
    try:
        ew = pd.read_parquet(META / "cb_expiry_watch.parquet")
    except Exception:
        ew = pd.DataFrame()
    expiry_map = {}
    if not ew.empty:
        for _, r in ew.iterrows():
            c = str(r["代码"]).zfill(6)
            expiry_map[c] = {
                "last_trade": (str(r["最后交易日"])[:10]
                               if pd.notna(r.get("最后交易日")) else None),
                "maturity": (str(r["到期日"])[:10]
                             if pd.notna(r.get("到期日")) else None),
            }

    mv_total = sum(float(v.get("market_value") or 0) for v in pos.values())
    rows, flags = [], []
    industry_value = {}
    for c, v in sorted(pos.items()):
        u = uni_map.get(c, {})
        sc = str(u.get("stock_code") or "")
        inf = info_map.get(sc, {})
        mv = float(v.get("market_value") or 0)
        w = mv / mv_total if mv_total else 0.0
        rating = rating_map.get(c) or u.get("rating")
        industry = inf.get("industry_l1")
        is_st = bool(inf.get("is_st")) or ("ST" in str(u.get("stock_name", "")).upper())
        if industry:
            industry_value[industry] = industry_value.get(industry, 0.0) + w
        px, ret20, vol20, dd60 = None, None, None, None
        fpath = CB_DAILY / f"{c}.parquet"
        if fpath.exists():
            df = pd.read_parquet(fpath)
            df["date"] = pd.to_datetime(df["date"])
            df = df.sort_values("date").tail(60)
            if len(df):
                px = float(df["close"].iloc[-1])
                if len(df) >= 21:
                    ret20 = float(df["close"].iloc[-1] / df["close"].iloc[-21] - 1.0)
                    vol20 = float(df["volume"].iloc[-20:].mean())
                if len(df) >= 2:
                    peak = df["close"].cummax()
                    dd60 = float((df["close"] / peak - 1.0).min())
        ex = expiry_map.get(c, {})
        last_trade = ex.get("last_trade")
        days_left = ((pd.Timestamp(last_trade) - asof).days
                     if last_trade else None)
        row = {
            "code": c, "name": u.get("name"), "stock_code": sc or None,
            "stock_name": u.get("stock_name"), "industry": industry,
            "rating": rating, "is_st": is_st,
            "volume": v.get("volume"), "cost_price": v.get("cost_price"),
            "last_price": v.get("last_price", px), "market_value": round(mv, 2),
            "weight": round(w, 4), "price_close_60d": px,
            "ret20_pct": round(ret20 * 100, 2) if ret20 is not None else None,
            "vol20_avg": round(vol20, 0) if vol20 is not None else None,
            "dd60_pct": round(dd60 * 100, 2) if dd60 is not None else None,
            "last_trade_date": last_trade, "days_to_last_trade": days_left,
        }
        rows.append(row)
        if is_st:
            flags.append(f"{c} ST正股({u.get('stock_name')})")
        if rating and str(rating) not in ("AAA", "AA+", "AA", "AA-", "A+"):
            flags.append(f"{c} 评级偏低({rating})")
        if days_left is not None and days_left <= 35:
            flags.append(f"{c} 临近最后交易日({last_trade}, 剩{days_left}天)")
        if px is not None and px < 90:
            flags.append(f"{c} 价格<90({px:.2f})")
        if ret20 is not None and ret20 < -0.10:
            flags.append(f"{c} 20日跌幅>10%({ret20*100:.1f}%)")
    weights = sorted([r["weight"] for r in rows], reverse=True)
    conc = {
        "top1": round(weights[0], 4) if weights else None,
        "top3": round(sum(weights[:3]), 4) if weights else None,
        "top5": round(sum(weights[:5]), 4) if weights else None,
    }
    top_ind = (max(industry_value.items(), key=lambda kv: kv[1])
               if industry_value else (None, 0.0))
    if top_ind[1] > 0.20:
        flags.append(f"行业集中度>20%: {top_ind[0]} {top_ind[1]*100:.1f}%")
    report = {
        "as_of_snapshot": snap.get("ts"), "as_of_date": str(asof.date()),
        "cb_positions_n": len(rows), "cb_market_value": round(mv_total, 2),
        "concentration": conc, "industry_weights": {
            k: round(v, 4) for k, v in sorted(industry_value.items(),
                                              key=lambda kv: -kv[1])},
        "industry_top": {"name": top_ind[0], "weight": round(top_ind[1], 4)},
        "st_holdings": [r["code"] for r in rows if r["is_st"]],
        "rating_counts": pd.Series([r["rating"] for r in rows if r["rating"]]).value_counts().to_dict(),
        "expiry_watch": [r for r in rows if r["days_to_last_trade"] is not None
                         and r["days_to_last_trade"] <= 60],
        "flags": flags,
        "positions": rows,
        "snapshot_source_snapshot_date": str(latest.date()),
        "limitations": [
            "current stock_info_full industry/ST snapshot, not PIT",
            "descriptive thresholds uncalibrated, not a trading rule",
            "CB daily price basis and snapshot market value may differ slightly",
        ],
    }
    return report


def render_md(r: dict) -> str:
    lines = [f"# CB 腿风险监控（只读） {r['as_of_date']}", "",
             f"- 快照时间: {r['as_of_snapshot']}",
             f"- CB 持仓: {r['cb_positions_n']} 只，市值 {r['cb_market_value']:,.2f}",
             f"- 集中度: top1={r['concentration']['top1']:.1%} "
             f"top3={r['concentration']['top3']:.1%} "
             f"top5={r['concentration']['top5']:.1%}",
             f"- 行业: {r['industry_weights']}",
             f"- ST: {r['st_holdings']}",
             f"- 评级: {r['rating_counts']}",
             f"- 描述性风险标记: {r['flags'] or '无'}",
             "", "## 持仓明细", "",
             "| code | 名称 | 正股 | 行业 | 评级 | 权重 | 收盘 | 20日% | 60日DD% | 最后交易日 |",
             "|---|---|---|---|---|---:|---:|---:|---:|---|"]
    for p in r["positions"]:
        lines.append(
            f"| {p['code']} | {p['name']} | {p['stock_name']} | {p['industry']} | "
            f"{p['rating']} | {p['weight']:.1%} | {p['price_close_60d']} | "
            f"{p['ret20_pct']} | {p['dd60_pct']} | {p['last_trade_date']} |")
    lines += ["", "> 只读风险监控：阈值未回测，不构成交易指令，不自动调仓。", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", default=str(SNAPSHOT))
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    a = ap.parse_args()
    rep = build(a.snapshot)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    day = rep["as_of_date"].replace("-", "")
    jp = out / f"cb_risk_monitor_{day}.json"
    mp = out / f"cb_risk_monitor_{day}.md"
    jp.write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    mp.write_text(render_md(rep), encoding="utf-8")
    print(mp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
