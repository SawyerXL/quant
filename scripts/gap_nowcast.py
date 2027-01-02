#!/usr/bin/env python3
# coding: utf-8
"""09:05 盘前 gap 模型 nowcast（2026-12-18，接在 preopen_check 09:03 后）。

模型：scripts/gap_multifeature_20261218.py（预登记
logs/research_registration_gap_multifeature_20261218.md；OOS n=1444，
Brier 0.1931 vs coin 0.25，命中 69.6%）。

只更新当日 h=1 台账的 gap 腿（追加一条盘前修订行，评分按 registered_at
取最后一条）；不改 close/intra 的 NO_EDGE 口径，不接策略、不下单。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime
from pathlib import Path

import akshare as ak
import numpy as np
import pandas as pd
from loguru import logger

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import prediction_ledger as pl  # noqa: E402

MODEL_JSON = ROOT / "config" / "gap_model_20261218.json"
OFFSHORE = ROOT / "logs" / "offshore_etf_cache.parquet"
SNAP_DIR = ROOT / "logs"
LEDGER = pl.LEDGER
FEATURES = ["a50_ret", "sox", "ndx", "spy",
            "fxi_resid", "kweb_resid", "ashr_resid"]
CAL_PATH = ROOT / "data_store" / "meta" / "trade_calendar.parquet"


def _is_trading_day(day: str) -> bool:
    """Why: weekday cron still fires on weekday holidays (e.g. 2027-01-01);
    without the calendar gate gap_nowcast crashes looking for a missing preopen
    snapshot instead of cleanly skipping."""
    df = pd.read_parquet(CAL_PATH)
    col = "trade_date" if "trade_date" in df.columns else df.columns[0]
    d8 = str(day).replace("-", "")[:8]
    return d8 in {str(x).replace("-", "")[:8] for x in df[col]}


def _us_overnight_features(target_date: str) -> dict:
    """从 preopen snapshot + offshore 缓存取上一已收盘美股日特征。"""
    snap_p = SNAP_DIR / f"preopen_snapshot_{str(target_date).replace('-', '')}.json"
    snap = json.loads(snap_p.read_text(encoding="utf-8"))
    sox = (snap.get("sox") or {}).get("chg_pct")
    ndx = (snap.get("nasdaq") or {}).get("chg_pct")
    if sox is None or ndx is None:
        raise ValueError("preopen snapshot 缺少 sox/nasdaq")
    c = pd.read_parquet(OFFSHORE)
    c.index = pd.to_datetime(c.index)
    c = c[c.index < pd.Timestamp(target_date)]
    r = c.pct_change(fill_method=None)
    spy = r["SPY"]
    last = c.index[-1]
    feats = {"sox": float(sox) / 100.0, "ndx": float(ndx) / 100.0,
             "spy": float(spy.loc[last])}
    for sym in ("FXI", "KWEB", "ASHR"):
        cov = r[sym].rolling(252, min_periods=120).cov(spy)
        var = spy.rolling(252, min_periods=120).var()
        beta = cov / var
        feats[f"{sym.lower()}_resid"] = float(r[sym].loc[last] - beta.loc[last] * spy.loc[last])
    return {"features": feats, "us_date": str(last.date()),
            "snapshot_as_of": snap.get("as_of")}


def _a50_feature(target_date: str) -> float:
    """与训练一致：A50 当日 open / 前一交易日 close - 1。"""
    a = ak.futures_foreign_hist(symbol="CHA50CFD")
    a["date"] = pd.to_datetime(a["date"])
    a = a.sort_values("date").drop_duplicates("date").set_index("date")
    a["open"] = pd.to_numeric(a["open"], errors="coerce")
    a["close"] = pd.to_numeric(a["close"], errors="coerce")
    t = pd.Timestamp(target_date)
    if t not in a.index:
        raise ValueError(f"A50 历史无目标日 {target_date} 行")
    prev = a.index[a.index < t]
    if len(prev) == 0:
        raise ValueError("A50 无前一日收盘")
    prev = prev[-1]
    return float(a.loc[t, "open"] / a.loc[prev, "close"] - 1.0)


def predict(features: dict, model: dict | None = None) -> float:
    if model is None:
        model = json.loads(MODEL_JSON.read_text(encoding="utf-8"))
    x = np.array([float(features[f]) for f in model["features"]], float)
    z = (x - np.array(model["mu"], float)) / np.array(model["sd"], float)
    logit = float(model["intercept"] + np.dot(model["coef"], z))
    return float(1.0 / (1.0 + np.exp(-logit)))


def build_nowcast(target_date: str) -> dict:
    us = _us_overnight_features(target_date)
    feats = dict(us["features"])
    feats["a50_ret"] = _a50_feature(target_date)
    p = predict(feats)
    return {"as_of": datetime.now().isoformat(timespec="seconds"),
            "market_date": str(target_date),
            "model": "gap_multifeature_full_v1",
            "p_gap_up": round(p, 4),
            "gap_dir": pl._dir(p),
            "features": {k: round(float(feats[k]), 6) for k in FEATURES},
            "us_date": us["us_date"],
            "preopen_snapshot_as_of": us["snapshot_as_of"]}


def apply_revision(nowcast: dict, ledger_path: Path | None = None,
                   registered_at: str | None = None) -> dict:
    """把 gap nowcast 追加为当日 h=1 的盘前修订行，保留其他腿不变。"""
    path = Path(ledger_path or LEDGER)
    df = pl._read_ledger(path)
    if df.empty:
        raise ValueError("台账为空")
    sub = df[(df["market_date"].astype(str) == str(nowcast["market_date"]))
             & (pd.to_numeric(df["horizon_d"], errors="coerce") == 1)]
    if sub.empty:
        raise ValueError(f"台账无 {nowcast['market_date']} h=1 基准行")
    sub = sub.copy()
    sub["registered_at"] = pd.to_datetime(sub["registered_at"], errors="coerce")
    base = sub.sort_values("registered_at").iloc[-1].to_dict()
    reg_at = registered_at or datetime.now().isoformat(timespec="seconds")
    t_open = datetime.fromisoformat(f"{nowcast['market_date']}T09:30:00")
    reg_dt = datetime.fromisoformat(reg_at)
    rec = {c: base.get(c, "") for c in pl.COLS + pl.COLS_V3}
    rec["registered_at"] = reg_at
    rec["p_gap_up"] = round(float(nowcast["p_gap_up"]), 3)
    rec["gap_dir"] = pl._dir(float(nowcast["p_gap_up"]))
    rec["p_gap_up_raw"] = round(float(nowcast["p_gap_up"]), 3)
    rec["valid"] = "ok" if reg_dt < t_open else "late"
    rec["preopen_confirmed"] = "yes"
    rec["preopen_note"] = (f"gap_nowcast {nowcast['model']} p={nowcast['p_gap_up']:.3f} "
                           f"snap={nowcast.get('preopen_snapshot_as_of')}")
    feat_str = f"{base.get('features','')};gap_model={nowcast['model']};" + \
               ";".join(f"{k}={v}" for k, v in nowcast["features"].items())
    rec["features"] = feat_str
    rec["features_hash"] = hashlib.sha256(feat_str.encode()).hexdigest()[:12]
    rec["rationale"] = (str(base.get("rationale", "")) +
                        f"；gap nowcast={nowcast['p_gap_up']:.3f} "
                        f"(model {nowcast['model']}, OOS Brier 0.1931 n=1444)")
    new = pd.DataFrame([rec], columns=pl.COLS + pl.COLS_V3)
    out = pd.concat([df, new], ignore_index=True).reindex(columns=pl.COLS + pl.COLS_V3)
    out.to_csv(path, index=False)
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=date.today().isoformat())
    ap.add_argument("--apply", action="store_true",
                    help="写入台账（默认仅输出 nowcast，不写）")
    ap.add_argument("--ledger", default=str(LEDGER))
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    if not _is_trading_day(a.date):
        logger.info(f"{a.date} 非交易日，跳过 gap nowcast")
        return 0
    nc = build_nowcast(a.date)
    if a.out:
        Path(a.out).write_text(json.dumps(nc, ensure_ascii=False, indent=1) + "\n",
                               encoding="utf-8")
    print(json.dumps(nc, ensure_ascii=False))
    if a.apply:
        rec = apply_revision(nc, Path(a.ledger))
        print(f"已追加修订: {rec['market_date']} p_gap={rec['p_gap_up']} "
              f"dir={rec['gap_dir']} valid={rec['valid']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
