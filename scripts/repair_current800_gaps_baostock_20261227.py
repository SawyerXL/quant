#!/usr/bin/env python3
# coding: utf-8
"""修复当前 CSI800 2026 日线洞（baostock 独立源，2026-12-27）。

背景：12-21 新纳入/回归 CSI800 的成员（600236/601126/001248/001399 等）
在 2026 年存在本地缺失交易日；baostock 对应日 tradestatus=1 且 OHLCV 有值，
本地/源重叠日价格一致 → 本地洞，不是停牌。其余缺失日期 baostock
tradestatus=0 → 停牌，不补数据，只写入 verified_suspensions 表。

约束：
- 只补本地缺失且 baostock 有交易(tradestatus=1)的日期；已有行一律保留；
- 补前校验：重叠日 close 比值中位数在 1±0.5%、量额单位=万股/万元、身份/OHLC
  括号/量价比值/无>50%跳变；不满足则跳过并记录；
- 备份：原 2026 parquet 首次写入前复制到
  data_store/backup_current800_gaps_20261227/；verified_suspensions 备份到
  data_store/backup_verified_suspensions_20261227.parquet；
- 日志：logs/repair_current800_gaps_20261227.json。
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DAILY = ROOT / "data_store" / "daily" / "2026"
META = ROOT / "data_store" / "meta"
OFFICIAL = META / "csi800_members_official.parquet"
CAL = META / "trade_calendar.parquet"
VS = META / "verified_suspensions.parquet"
BAK_DIR = ROOT / "data_store" / "backup_current800_gaps_20261227"
BAK_VS = ROOT / "data_store" / "backup_verified_suspensions_20261227.parquet"
LOG = ROOT / "logs" / "repair_current800_gaps_20261227.json"
START, END = "2026-01-01", "2026-12-25"
CHECKED = "2026-12-27"


def bs_symbol(code: str) -> str:
    if code.startswith(("6", "9")):
        return "sh." + code
    if code.startswith(("4", "8", "920")):
        return "bj." + code
    return "sz." + code


def _calendar() -> list[str]:
    d = pd.read_parquet(CAL)
    col = "trade_date" if "trade_date" in d.columns else d.columns[0]
    s = pd.to_datetime(d[col]).dt.strftime("%Y-%m-%d")
    return sorted(x for x in s.unique() if START <= x <= END)


def _query_bs(code: str) -> pd.DataFrame:
    import baostock as bs  # lazy: only venv has baostock

    rs = bs.query_history_k_data_plus(
        bs_symbol(code),
        "date,open,high,low,close,preclose,volume,amount,tradestatus",
        start_date=START, end_date=END, frequency="d", adjustflag="3")
    rows = []
    while rs.error_code == "0" and rs.next():
        rows.append(rs.get_row_data())
    cols = ["date", "open", "high", "low", "close", "preclose",
            "volume", "amount", "tradestatus"]
    d = pd.DataFrame(rows, columns=cols)
    if d.empty:
        return d
    for c in ["open", "high", "low", "close", "preclose", "volume", "amount"]:
        d[c] = pd.to_numeric(d[c], errors="coerce")
    return d


def _local(code: str) -> pd.DataFrame:
    p = DAILY / f"{code}.parquet"
    if not p.exists():
        return pd.DataFrame()
    d = pd.read_parquet(p)
    d["date"] = pd.to_datetime(d["date"]).dt.strftime("%Y-%m-%d")
    return d.sort_values("date").reset_index(drop=True)


def _anchor_ok(loc: pd.DataFrame, bs: pd.DataFrame, miss: list[str]) -> tuple[bool, dict]:
    """洞前后最近3个重叠日 local_close/bs_close 须在 1±0.5%。"""
    l = loc[["date", "close"]].copy()
    l["close"] = pd.to_numeric(l["close"], errors="coerce")
    b = bs[["date", "close"]].rename(columns={"close": "close_b"})
    m = l.merge(b, on="date", how="inner")
    m = m[(m["close"] > 0) & (m["close_b"] > 0)]
    m["ratio"] = m["close"] / m["close_b"]
    common = sorted(m["date"])
    miss_set = set(miss)
    anchors = {}
    for name, pool in (
        ("pre", [d for d in common if d < min(miss_set)][-3:]),
        ("post", [d for d in common if d > max(miss_set)][:3]),
    ):
        if pool:
            anchors[name] = float(np.median(m[m["date"].isin(pool)]["ratio"]))
    bad = [k for k, v in anchors.items() if abs(v - 1.0) > 0.005]
    return (len(bad) == 0 and bool(anchors)), {"anchors": anchors, "bad": bad}


def _new_rows(loc: pd.DataFrame, bs: pd.DataFrame, fill_dates: list[str], code: str) -> pd.DataFrame:
    cols = list(loc.columns)
    b = bs.set_index("date")
    # need previous close for pct_chg etc; compute after merge
    out = []
    for dt in fill_dates:
        r = b.loc[dt]
        row = {c: np.nan for c in cols}
        row["date"] = dt
        row["code"] = code if loc["code"].dtype == object else float(code)
        row["open"] = float(r["open"])
        row["high"] = float(r["high"])
        row["low"] = float(r["low"])
        row["close"] = float(r["close"])
        row["volume"] = float(r["volume"]) / 1e4       # 股 -> 万股
        row["amount"] = float(r["amount"]) / 1e4       # 元 -> 万元
        if "股票代码" in cols:
            row["股票代码"] = float(code) if pd.api.types.is_numeric_dtype(loc["股票代码"]) else code
        if "股票名称" in cols:
            names = loc["股票名称"].dropna()
            row["股票名称"] = names.iloc[0] if len(names) else ""
        if "前收盘（元）" in cols:
            row["前收盘（元）"] = float(r["preclose"]) if np.isfinite(r["preclose"]) else np.nan
        if "均价（元）" in cols:
            row["均价（元）"] = float(r["amount"]) / float(r["volume"]) if r["volume"] > 0 else np.nan
        if "is_suspended" in cols:
            row["is_suspended"] = None if loc["is_suspended"].dtype == object else np.nan
        out.append(row)
    return pd.DataFrame(out, columns=cols)


def _validate_merged(m: pd.DataFrame, new_dates: set[str]) -> list[str]:
    errs = []
    for c in ["open", "high", "low", "close", "volume", "amount"]:
        m[c] = pd.to_numeric(m[c], errors="coerce")
    x = m[m["date"].isin(new_dates)]
    if len(x):
        ok = (x[["open", "high", "low", "close"]].notna().all(axis=1)
              & (x[["open", "high", "low", "close"]] > 0).all(axis=1)
              & (x["high"] >= x[["open", "close", "low"]].max(axis=1))
              & (x["low"] <= x[["open", "close", "high"]].min(axis=1))
              & (x["volume"] > 0) & (x["amount"] > 0))
        if not ok.all():
            errs.append(f"new_row_ohlc_invalid={int((~ok).sum())}")
        avg = x["amount"] / x["volume"]
        if not ((avg >= x["low"] * 0.98) & (avg <= x["high"] * 1.02)).all():
            errs.append("new_row_amount_volume_price_out_of_range")
    # >50% jump check on new rows (uses merged sorted)
    mm = m.sort_values("date").reset_index(drop=True)
    chg = pd.to_numeric(mm["close"], errors="coerce").pct_change()
    bad = mm[mm["date"].isin(new_dates) & (chg.abs() > 0.5)]
    if len(bad):
        errs.append(f"jump_gt50={len(bad)}")
    return errs


def main() -> int:
    import baostock as bs
    login = bs.login()
    if login.error_code != "0":
        raise SystemExit(f"baostock login failed: {login.error_code} {login.error_msg}")
    try:
        cal = _calendar()
        off = pd.read_parquet(OFFICIAL)
        codes = sorted(set(off["code"].astype(str).str.zfill(6)))
        # 候选 = 本地2026首末之间缺 cal 日期的 current800 + 本地晚于1月首个交易日的
        cands: dict[str, list[str]] = {}
        first_cal = cal[0]
        for code in codes:
            loc = _local(code)
            if loc.empty:
                continue
            local_dates = set(loc["date"])
            first, last = loc["date"].min(), loc["date"].max()
            miss = [d for d in cal if first <= d <= last and d not in local_dates]
            if miss or first > first_cal:
                cands[code] = miss
        print(f"current800={len(codes)} candidates={len(cands)}: {sorted(cands)}", flush=True)

        repairs, susp_rows, skipped = [], [], []
        for code in sorted(cands):
            loc = _local(code)
            bsdf = _query_bs(code)
            if bsdf.empty:
                skipped.append({"code": code, "reason": "baostock_empty"})
                continue
            bs_first = bsdf["date"].min()
            local_dates = set(loc["date"])
            local_first, local_last = loc["date"].min(), loc["date"].max()
            # 从 baostock 首个交易记录日到本地最后日，找出本地缺失的所有日历交易日
            span_dates = [d for d in cal if bs_first <= d <= local_last and d not in local_dates]
            bmap = bsdf.set_index("date").to_dict("index")
            trading_miss, susp_miss, other = [], [], []
            for d in span_dates:
                r = bmap.get(d)
                if r is None:
                    other.append(d)
                elif str(r["tradestatus"]) == "1":
                    trading_miss.append(d)
                elif str(r["tradestatus"]) == "0":
                    susp_miss.append(d)
                else:
                    other.append(d)
            for d in susp_miss:
                susp_rows.append({"code": code, "date": d,
                                  "source": "baostock_tradestatus0",
                                  "checked_at": CHECKED})
            if other:
                skipped.append({"code": code, "reason": "not_in_baostock_or_unknown_status",
                                "dates": other[:10]})
            if not trading_miss:
                continue
            ok, ainfo = _anchor_ok(loc, bsdf, trading_miss)
            if not ok:
                skipped.append({"code": code, "reason": "anchor_mismatch",
                                "anchors": ainfo, "dates": trading_miss})
                continue
            # 整段补洞校验（锚按首尾；600236 全部 date 比率=1）
            new = _new_rows(loc, bsdf, trading_miss, code)
            merged = pd.concat([loc, new], ignore_index=True)
            merged = merged.drop_duplicates("date", keep="first").sort_values("date").reset_index(drop=True)
            errs = _validate_merged(merged, set(trading_miss))
            if errs:
                skipped.append({"code": code, "reason": ";".join(errs), "dates": trading_miss})
                continue
            # 重算受洞影响的 pct_chg：新增行 + 原文件中前收跨洞的已有行
            calc = merged["close"].pct_change() * 100
            ds = merged["date"]
            cal_prev = {cal[i]: cal[i - 1] if i else None for i in range(len(cal))}
            orig_dates = set(loc["date"])
            orig_boundary = {
                d for d in orig_dates
                if cal_prev.get(d) not in orig_dates
            }
            new_set = set(trading_miss)
            updated_pct = 0
            for i in range(len(merged)):
                if ds.iloc[i] in new_set or ds.iloc[i] in orig_boundary or pd.isna(merged.at[i, "pct_chg"]):
                    if pd.notna(calc.iloc[i]):
                        merged.at[i, "pct_chg"] = round(float(calc.iloc[i]), 4)
                        updated_pct += 1
            BAK_DIR.mkdir(parents=True, exist_ok=True)
            p = DAILY / f"{code}.parquet"
            bp = BAK_DIR / f"{code}_2026.parquet"
            if not bp.exists():
                shutil.copy2(p, bp)
            merged["date"] = pd.to_datetime(merged["date"])
            merged.to_parquet(p, index=False)
            repairs.append({
                "code": code, "filled": len(trading_miss),
                "dates": trading_miss, "anchors": ainfo,
                "pct_chg_updated": updated_pct,
                "susp_verified_not_filled": len(susp_miss),
            })
            print(f"repaired {code}: filled={len(trading_miss)} susp={len(susp_miss)} anchors={ainfo}",
                  flush=True)

        # 更新 verified_suspensions
        vs = pd.read_parquet(VS)
        vs["code"] = vs["code"].astype(str).str.zfill(6)
        old_n = len(vs)
        add = pd.DataFrame(susp_rows, columns=["code", "date", "source", "checked_at"])
        if len(add):
            vs = pd.concat([vs, add], ignore_index=True).drop_duplicates(
                ["code", "date"], keep="last").sort_values(["code", "date"]).reset_index(drop=True)
        if not BAK_VS.exists():
            shutil.copy2(VS, BAK_VS)
        vs.to_parquet(VS, index=False)
        log = {
            "as_of": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "source": "baostock.query_history_k_data_plus adjustflag=3 (raw) -> 万股/万元",
            "checked": "current CSI800 official 2026-12-21",
            "candidates": sorted(cands),
            "repairs": repairs,
            "skipped": skipped,
            "suspensions_added": len(add),
            "verified_suspensions_before": int(old_n),
            "verified_suspensions_after": int(len(vs)),
            "backup_dir": str(BAK_DIR),
            "backup_verified_suspensions": str(BAK_VS),
        }
        LOG.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({k: log[k] for k in
                          ["candidates", "repairs", "suspensions_added",
                           "verified_suspensions_after"]},
                         ensure_ascii=False, indent=2))
    finally:
        bs.logout()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
