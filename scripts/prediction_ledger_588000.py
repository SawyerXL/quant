#!/usr/bin/env python3
# coding: utf-8
"""高波动 ETF 专项预测台账（588000 / 000688 / 159530 / 588170；2026-12-18）。

主台账只预测上证 SH000001，无法评估用户重点交易的科创50/机器人/半导体 ETF。
本台账复用 prediction_ledger v2 三腿口径（close/gap/intra）+ 自适应校准，
新增 target 列；特征记录 MA20/MA200 距离、vol20 及 09:03 preopen snapshot
的 SOX/USDCNH 等；额外记录每日 high/low/range 供后续做T研究。
只做测量；不接策略、不下单。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import prediction_ledger as pl  # noqa: E402

LEDGER = ROOT / "logs" / "prediction_ledger_588000.csv"
SCORE = ROOT / "logs" / "prediction_score_588000.json"
TARGETS = ("588000", "000688", "159530", "588170")
TARGET_INFO = {
    "588000": {"name": "科创50ETF华夏", "local": "588000"},
    "000688": {"name": "科创50指数", "local": "SH000688"},  # 不能读同名个股 000688
    "159530": {"name": "机器人ETF易方达", "sina": "sz159530"},
    "588170": {"name": "科创半导体ETF华夏", "sina": "sh588170",
               "splits": [("2026-07-06", 3.0)]},  # 新浪未复权 1:3 拆分
}
# 000688 在 daily/ 与个股 000688(国城矿业) 同名；指数必须用 SH000688 键，
# 防止读到个股价格（闸门十五/身份检查）。
FILE_CODE = {"588000": "588000", "000688": "SH000688"}
COLS = pl.COLS + pl.COLS_V3 + ["target", "target_name",
                               "outcome_high_pct", "outcome_low_pct",
                               "outcome_range_pct"]


def _read(path: Path | None = None) -> pd.DataFrame:
    path = Path(path or LEDGER)
    if not path.exists():
        return pd.DataFrame(columns=COLS)
    df = pd.read_csv(path, dtype={"target": str})
    if "target" in df.columns:
        df["target"] = df["target"].astype(str).str.zfill(6)
    for c in COLS:
        if c not in df.columns:
            df[c] = ""
        df[c] = df[c].astype(object)
    return df.reindex(columns=COLS)


def _append_today_from_sina(d: pd.DataFrame, sym: str, code: str) -> pd.DataFrame:
    """新浪 ETF 日线 T-1 滞后；收盘后(>=15:30)用实时快照补当日 bar。"""
    import requests
    try:
        r = requests.get(f"http://hq.sinajs.cn/list={sym}",
                         headers={"Referer": "https://finance.sina.com.cn"},
                         timeout=6)
        r.encoding = "gb2312"
        parts = r.text.split('"')[1].split(",")
        if len(parts) < 32 or not parts[30]:
            return d
        snap_date, t_str = parts[30], parts[31] if len(parts) > 31 else ""
        if t_str and t_str < "15:30:00":
            return d
        t = pd.Timestamp(snap_date)
        if t in d.index:
            return d
        o, hi, lo, cur = float(parts[1]), float(parts[4]), float(parts[5]), float(parts[3])
        if not (o > 0 and hi >= lo and cur > 0):
            return d
        row = pd.DataFrame([{"date": t, "open": o, "high": hi, "low": lo,
                             "close": cur, "code": code}])
        row = row.set_index("date")
        return pd.concat([d, row]).sort_index()
    except Exception:
        return d


def _apply_splits(d: pd.DataFrame, code: str) -> pd.DataFrame:
    """按公告把拆分日前价格除以比例；新浪 ETF 日线未做份额复权。"""
    for split_date, ratio in TARGET_INFO.get(str(code), {}).get("splits", []):
        mask = d.index < pd.Timestamp(split_date)
        for c in ("open", "high", "low", "close"):
            if c in d.columns:
                d.loc[mask, c] = d.loc[mask, c] / ratio
    return d


def _ohlc(code: str, end: str | None = None) -> pd.DataFrame:
    code = str(code)
    info = TARGET_INFO.get(code, {})
    if "local" in info:
        file_code = info["local"]
        frames = []
        for yr in range(2018, date.today().year + 2):
            p = Path(f"/data/quant_data_store/daily/{yr}/{file_code}.parquet")
            if p.exists():
                frames.append(pd.read_parquet(p))
        if not frames:
            return pd.DataFrame(columns=["open", "high", "low", "close"])
        d = pd.concat(frames, ignore_index=True).drop_duplicates("date")
        d["date"] = pd.to_datetime(d["date"])
        for c in ("open", "high", "low", "close"):
            if c in d.columns:
                d[c] = pd.to_numeric(d[c], errors="coerce")
        d = d.dropna(subset=["open", "close"]).set_index("date").sort_index()
    elif "sina" in info:
        import akshare as ak
        d = ak.fund_etf_hist_sina(symbol=info["sina"])
        d["date"] = pd.to_datetime(d["date"])
        for c in ("open", "high", "low", "close"):
            d[c] = pd.to_numeric(d[c], errors="coerce")
        d = d.sort_values("date").drop_duplicates("date").set_index("date")
        # 588170 拆分前价格必须除以比例；否则出现 -66.7% 假跌污染 MA/基准率
        d = _apply_splits(d, code)
        d = d.dropna(subset=["open", "close"]).sort_index()
        d = _append_today_from_sina(d, info["sina"], code)
    else:
        return pd.DataFrame(columns=["open", "high", "low", "close"])
    if end:
        d = d[d.index <= pd.Timestamp(end)]
    return d


def _next_trade_day(today: str) -> str | None:
    from data.storage import load_meta
    cal = load_meta("trade_calendar")
    if cal is None or cal.empty:
        return None
    ds = sorted(pd.to_datetime(cal["trade_date"]).dt.strftime("%Y-%m-%d").unique())
    return next((d for d in ds if d > today), None)


def _snapshot_feats(market_date: str) -> dict:
    p = ROOT / "logs" / f"preopen_snapshot_{str(market_date).replace('-', '')}.json"
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for k in ("sox", "nasdaq", "a50"):
        v = (d.get(k) or {}).get("chg_pct")
        if v is not None:
            out[f"{k}_prev_pct"] = round(float(v), 2)
    u = (d.get("usdcnh") or {}).get("last")
    if u is not None:
        out["usdcnh"] = round(float(u), 4)
    return out


def _past_auto(df: pd.DataFrame, code: str, leg: str, before_date: str):
    h = df[df["target"].astype(str) == str(code)].copy()
    h["market_date"] = h["market_date"].astype(str)
    h = h[h["market_date"] < str(before_date)]
    h = h[pd.to_numeric(h["horizon_d"], errors="coerce") == 1]
    h = h[h["valid"].astype(str) == "ok"]
    auto = h["features"].fillna("").astype(str)
    h = h[auto.str.contains("auto=base", regex=False)]
    if h.empty:
        return [], []
    h["registered_at"] = pd.to_datetime(h["registered_at"], errors="coerce")
    h = h.sort_values("registered_at").drop_duplicates("market_date", keep="last")
    pcol, ycol, rawcol = {
        "close": ("p_up", "outcome_up", "p_up_raw"),
        "gap": ("p_gap_up", "outcome_gap_up", "p_gap_up_raw"),
        "intra": ("p_intra_up", "outcome_intra_up", "p_intra_up_raw"),
    }[leg]
    p = pd.to_numeric(h[pcol], errors="coerce")
    if rawcol in h.columns:
        p = pd.to_numeric(h[rawcol], errors="coerce").fillna(p)
    y = pd.to_numeric(h[ycol], errors="coerce")
    z = pd.DataFrame({"p": p, "y": y}).dropna()
    return z["p"].tolist(), z["y"].tolist()


def _append(rec: dict, path: Path | None = None) -> int:
    path = Path(path or LEDGER)
    old = _read(path)
    new = pd.DataFrame([rec], columns=COLS)
    df = new if old.empty else pd.concat([old, new], ignore_index=True)
    df.reindex(columns=COLS).to_csv(path, index=False)
    return len(df)


def auto_base(ledger_path: Path | None = None) -> list[dict]:
    hist = _read(ledger_path)
    today = str(date.today())
    target = _next_trade_day(today)
    if not target:
        print("无下一交易日，跳过")
        return []
    out = []
    snap = _snapshot_feats(today)
    for code in TARGETS:
        info = TARGET_INFO[code]
        o = _ohlc(code)
        if len(o) < 200 or str(o.index[-1].date()) != today:
            print(f"{code} {info['name']}: 最新bar {str(o.index[-1].date()) if len(o) else '?'} != 今天 {today} → 跳过")
            continue
        has = hist[(hist["target"].astype(str) == code)
                   & (hist["market_date"].astype(str) == target)
                   & (pd.to_numeric(hist["horizon_d"], errors="coerce") == 1)]
        if len(has):
            print(f"{code} {target} 已有登记，跳过")
            continue
        s = o["close"]
        r = s.pct_change()
        ma20 = s.rolling(20).mean()
        ma200 = s.rolling(200).mean()
        dist = s / ma200 - 1
        vol20 = float(r.tail(20).std() * np.sqrt(252) * 100)
        below = bool(dist.iloc[-1] < 0)
        raw_p, n = pl.base_rate(s, dist, 1, below)
        if raw_p is None:
            continue
        pg_raw, ng = pl.leg_base_rate(o, dist, "gap", below)
        pi_raw, ni = pl.leg_base_rate(o, dist, "intra", below)
        ph, py = _past_auto(hist, code, "close", target)
        p, cdiag = pl.apply_adaptive_shrink(raw_p, ph, py)
        gh, gy = _past_auto(hist, code, "gap", target)
        pg, gdiag = pl.apply_adaptive_shrink(pg_raw, gh, gy)
        ih, iy = _past_auto(hist, code, "intra", target)
        pi, idiag = pl.apply_adaptive_shrink(pi_raw, ih, iy)
        feats = {
            "ma20_dist_pct": round(float(s.iloc[-1] / ma20.iloc[-1] - 1) * 100, 2),
            "ma200_dist_pct": round(float(dist.iloc[-1]) * 100, 2),
            "vol20": round(vol20, 2),
        }
        feats.update(snap)
        feat_str = (";".join(f"{k}={v}" for k, v in feats.items()) +
                    ";auto=base" +
                    f";p_raw={raw_p:.3f};calib_shrink={cdiag['shrink']:.2f};calib_n={cdiag['n']}")
        rationale = (
            f"ETF专项 auto base rate: target={code}({info['name']}) "
            f"MA200{'下方' if below else '上方'} "
            f"h=1 raw P(close up)={raw_p:.1%} (n={n}); calibrated={p:.1%} "
            f"(shrink={cdiag['shrink']:.2f}, n={cdiag['n']}); "
            f"P(gap up)={pg_raw:.1%} (n={ng})→{pg:.1%}; "
            f"P(intra up)={pi_raw:.1%} (n={ni})→{pi:.1%}；"
            f"NO_EDGE：基准率不是方向观点"
        )
        rec = pl.make_record(
            market_date=target, horizon=1, p_up=round(p, 3),
            direction=pl._dir(p), confidence="low", rationale=rationale,
            features=feat_str, edge_status="NO_EDGE",
            p_gap_up=round(pg, 3), p_intra_up=round(pi, 3),
            breadth=pl.latest_breadth(target), valid="ok",
            p_up_raw=round(raw_p, 3), p_gap_up_raw=pg_raw,
            p_intra_up_raw=pi_raw, calibration_shrink=cdiag["shrink"],
            calibration_n=cdiag["n"])
        rec["target"] = code
        rec["target_name"] = info["name"]
        _append(rec, ledger_path)
        out.append(rec)
        print(f"登记 {code}({info['name']}) {target}: close={p:.3f} "
              f"raw={raw_p:.3f} shrink={cdiag['shrink']:.2f} "
              f"gap={pg:.3f} intra={pi:.3f}")
    return out


def score(ledger_path: Path | None = None) -> int:
    path = Path(ledger_path or LEDGER)
    if not path.exists():
        print("台账为空")
        return 0
    df = _read(path)
    cache = {}
    for i, r in df.iterrows():
        code = str(r.get("target", ""))
        if code not in TARGETS:
            continue
        if str(r.get("valid", "ok")) != "ok":
            continue
        if code not in cache:
            cache[code] = _ohlc(code)
        o = cache[code]
        t = pd.Timestamp(r["market_date"])
        if t not in o.index:
            continue
        pos = o.index.get_loc(t)
        if pos < 1 or pd.notna(r.get("outcome_up")) and str(r.get("outcome_up")) != "":
            continue
        prev_close = float(o["close"].iloc[pos - 1])
        op = float(o["open"].iloc[pos])
        cl = float(o["close"].iloc[pos])
        hi = float(o["high"].iloc[pos]) if "high" in o.columns else np.nan
        lo = float(o["low"].iloc[pos]) if "low" in o.columns else np.nan
        if all(np.isfinite(x) and x > 0 for x in (prev_close, op, cl)):
            df.at[i, "outcome_pct"] = round((cl / prev_close - 1) * 100, 2)
            df.at[i, "outcome_up"] = int(cl > prev_close)
            df.at[i, "outcome_date"] = str(t.date())
            df.at[i, "outcome_gap_pct"] = round((op / prev_close - 1) * 100, 2)
            df.at[i, "outcome_gap_up"] = int(op > prev_close)
            df.at[i, "outcome_intra_pct"] = round((cl / op - 1) * 100, 2)
            df.at[i, "outcome_intra_up"] = int(cl > op)
            if np.isfinite(hi) and np.isfinite(lo) and lo > 0:
                df.at[i, "outcome_high_pct"] = round((hi / prev_close - 1) * 100, 2)
                df.at[i, "outcome_low_pct"] = round((lo / prev_close - 1) * 100, 2)
                df.at[i, "outcome_range_pct"] = round((hi / lo - 1) * 100, 2)
            df.at[i, "scored_at"] = datetime.now().isoformat(timespec="seconds")
    df.to_csv(path, index=False)
    n = int(pd.to_numeric(df["outcome_up"], errors="coerce").notna().sum())
    print(f"588000台账已结算 {n}/{len(df)}")
    return n


def report(ledger_path: Path | None = None, out: Path | None = None) -> dict:
    path = Path(ledger_path or LEDGER)
    df = _read(path)
    out_d = {"as_of": date.today().isoformat(), "targets": {}}
    for code in TARGETS:
        x = df[(df["target"].astype(str) == code)].copy()
        if x.empty:
            out_d["targets"][code] = {"n": 0}
            continue
        x["registered_at"] = pd.to_datetime(x["registered_at"], errors="coerce")
        x = x.sort_values("registered_at").drop_duplicates("market_date", keep="last")
        x = x[x["valid"].astype(str) == "ok"]
        legs = {
            "close": pl.leg_stats(x, "p_up", "outcome_up"),
            "gap": pl.leg_stats(x, "p_gap_up", "outcome_gap_up"),
            "intra": pl.leg_stats(x, "p_intra_up", "outcome_intra_up"),
        }
        out_d["targets"][code] = {"n": int(len(x)), "legs": legs,
                                  "latest": x["market_date"].max() if len(x) else None,
                                  "name": TARGET_INFO[code]["name"]}
        if "outcome_range_pct" in x.columns:
            rng = pd.to_numeric(x["outcome_range_pct"], errors="coerce").dropna()
            if len(rng):
                out_d["targets"][code]["mean_range_pct"] = round(float(rng.mean()), 2)
    if out:
        Path(out).write_text(json.dumps(out_d, ensure_ascii=False, indent=1) + "\n",
                             encoding="utf-8")
    return out_d


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("auto-base"); p.add_argument("--ledger", default=str(LEDGER))
    p = sub.add_parser("score"); p.add_argument("--ledger", default=str(LEDGER))
    p = sub.add_parser("report"); p.add_argument("--ledger", default=str(LEDGER))
    p.add_argument("--out", default=str(SCORE))
    args = ap.parse_args()
    if args.cmd == "auto-base":
        auto_base(Path(args.ledger))
    elif args.cmd == "score":
        score(Path(args.ledger))
    else:
        d = report(Path(args.ledger), Path(args.out))
        print(json.dumps(d, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
