#!/usr/bin/env python3
# coding: utf-8
"""科创50专项预测台账（588000 / 000688；2026-12-18 立项）。

主台账只预测上证 SH000001，无法评估 588000/科创50 的预测准确率。
本台账复用 prediction_ledger v2 的三腿口径（close/gap/intra）+ 自适应校准，
新增 target 列支持 588000 ETF 与 000688 指数；特征记录 MA20/MA200 距离、
vol20 及当日 09:03 preopen snapshot 的 SOX/USDCNH 等。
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
TARGETS = ("588000", "000688")
# 000688 在 daily/ 与个股 000688(国城矿业) 同名；指数必须用 SH000688 键，
# 防止读到个股价格（闸门十五/身份检查）。
FILE_CODE = {"588000": "588000", "000688": "SH000688"}
COLS = pl.COLS + pl.COLS_V3 + ["target"]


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


def _ohlc(code: str, end: str | None = None) -> pd.DataFrame:
    file_code = FILE_CODE.get(str(code), str(code))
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
        o = _ohlc(code)
        if len(o) < 200 or str(o.index[-1].date()) != today:
            print(f"{code}: 最新bar {str(o.index[-1].date()) if len(o) else '?'} != 今天 {today} → 跳过")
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
            f"588000专项 auto base rate: target={code} MA200{'下方' if below else '上方'} "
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
        _append(rec, ledger_path)
        out.append(rec)
        print(f"登记 {code} {target}: close={p:.3f} raw={raw_p:.3f} "
              f"shrink={cdiag['shrink']:.2f} gap={pg:.3f} intra={pi:.3f}")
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
        if all(np.isfinite(x) and x > 0 for x in (prev_close, op, cl)):
            df.at[i, "outcome_pct"] = round((cl / prev_close - 1) * 100, 2)
            df.at[i, "outcome_up"] = int(cl > prev_close)
            df.at[i, "outcome_date"] = str(t.date())
            df.at[i, "outcome_gap_pct"] = round((op / prev_close - 1) * 100, 2)
            df.at[i, "outcome_gap_up"] = int(op > prev_close)
            df.at[i, "outcome_intra_pct"] = round((cl / op - 1) * 100, 2)
            df.at[i, "outcome_intra_up"] = int(cl > op)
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
                                  "latest": x["market_date"].max() if len(x) else None}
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
