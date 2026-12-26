"""重建 689009 日线（2026-12-26）。

背景:
  - 2026-10-10 fix3_tx 用腾讯 qfq 全史覆写 689009 时把列名/单位写错
    （amount 存成成交量，volume/pct_chg 缺失）；
  - 2026-12-04 起新浪源对 sh689009 报 "No value to decode"，日更断供，
    12-03 后 36 个交易日缺失（周检实锤 689009 落后 17/20 日、长缺口 36 日）。
修复:
  - 从 baostock qfq(adjustflag=2) 重拉 2019-01-01~2026-12-25 全史，
    单位归一 万股/万元，列契约与日更一致；
  - 用 2026-10-12~12-03 库内正常段做锚（close 应逐位一致）；
  - 备份旧文件后按年写回，缺失年份清掉；更新 adjust_basis_registry。
用法: python scripts/repair_689009_baostock_20261226.py [--apply]
"""
import argparse
import glob
import json
import shutil
import sys
from pathlib import Path

import baostock as bs
import pandas as pd
from loguru import logger

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
DAILY = ROOT / "data_store" / "daily"
BAK = ROOT / "data_store" / "backup_689009_20261226"
REG = ROOT / "data_store" / "meta" / "adjust_basis_registry.parquet"
OUT = ROOT / "logs" / "repair_689009_20261226.json"
AS_OF_20261226 = "2026-12-26"
CODE = "689009"


def fetch():
    lg = bs.login()
    if lg.error_code != "0":
        raise RuntimeError(f"baostock login failed: {lg.error_msg}")
    fields = ("date,open,high,low,close,preclose,volume,amount,"
              "tradestatus,pctChg,isST")
    rows = []
    rs = bs.query_history_k_data_plus(
        "sh.689009", fields, start_date="2019-01-01",
        end_date="2026-12-25", frequency="d", adjustflag="2")
    while rs.error_code == "0" and rs.next():
        rows.append(rs.get_row_data())
    bs.logout()
    b = pd.DataFrame(rows, columns=rs.fields)
    for c in ("open", "high", "low", "close", "volume", "amount", "pctChg"):
        b[c] = pd.to_numeric(b[c], errors="coerce")
    b["date"] = pd.to_datetime(b["date"])
    b["tradestatus"] = pd.to_numeric(b["tradestatus"], errors="coerce")
    n_susp = int((b["tradestatus"] != 1).sum())
    b = b[b["tradestatus"] == 1].copy()
    df = pd.DataFrame({
        "date": b["date"],
        "code": CODE,
        "open": b["open"], "high": b["high"], "low": b["low"],
        "close": b["close"],
        "volume": b["volume"] / 1e4,
        "amount": b["amount"] / 1e4,
        "pct_chg": b["pctChg"],
    }).sort_values("date").reset_index(drop=True)
    return df, n_susp


def validate(df, old_files):
    errs = []
    if len(df) < 1000:
        errs.append(f"rows<1000 ({len(df)})")
    bad_ohlc = int(((df["high"] < df[["open", "close"]].max(axis=1) * 0.999)
                    | (df["low"] > df[["open", "close"]].min(axis=1) * 1.001)).sum())
    if bad_ohlc:
        errs.append(f"OHLC不一致 {bad_ohlc}")
    # 量价比值: qfq 收盘与未复权成交额仅近期（qfq as-of=最新）可直接比
    recent = df.tail(250)
    pos = recent["volume"] > 0
    ratio = recent.loc[pos, "amount"] / recent.loc[pos, "volume"]
    inband = float(((ratio >= recent.loc[pos, "low"] * 0.95)
                    & (ratio <= recent.loc[pos, "high"] * 1.05)).mean())
    if inband < 0.95:
        errs.append(f"近期量价比值带内率 {inband:.3f}")
    jumps = int((df["close"].pct_change().abs() > 0.5).sum())
    if jumps > 0:
        errs.append(f"跳变>50% {jumps}")
    # 锚: 2026-10-12..12-03 库内正常段 close 必须逐位一致
    p = DAILY / "2026" / f"{CODE}.parquet"
    anchor_n, anchor_close_diff, anchor_vol_diff = 0, None, None
    if p.exists():
        old = pd.read_parquet(p)
        old["date"] = pd.to_datetime(old["date"])
        old = old[(old["date"] >= "2026-10-12") & (old["date"] <= "2026-12-03")]
        m = old.merge(df, on="date", suffixes=("_o", "_n"))
        anchor_n = len(m)
        if anchor_n:
            anchor_close_diff = float((m["close_o"] - m["close_n"]).abs().max())
            if "volume_o" in m.columns:
                anchor_vol_diff = float(
                    (m["volume_o"] - m["volume_n"]).abs().max())
            if anchor_close_diff > 0.005:
                errs.append(f"锚 close 偏差 {anchor_close_diff}")
    # 2026-12 日历完整性（对照交易日历，缺日只能是停牌）
    cal = pd.read_parquet(ROOT / "data_store" / "meta" / "trade_calendar.parquet")
    cal["trade_date"] = pd.to_datetime(cal["trade_date"])
    cal26 = cal[(cal["trade_date"] >= "2026-01-01")
                & (cal["trade_date"] <= "2026-12-25")]["trade_date"]
    have = set(df["date"])
    miss26 = [str(d.date()) for d in cal26 if d not in have]
    if miss26:
        errs.append(f"2026缺交易日 {len(miss26)}: {miss26[:5]}")
    return (len(errs) == 0), {
        "rows": int(len(df)),
        "start": str(df["date"].min().date()),
        "end": str(df["date"].max().date()),
        "ratio_inband": round(inband, 4),
        "jumps_gt50": jumps,
        "anchor_days": anchor_n,
        "anchor_close_maxdiff": anchor_close_diff,
        "anchor_vol_maxdiff": anchor_vol_diff,
        "missing_2026_days": len(miss26),
        "old_years": [int(Path(x).parent.name) for x in old_files],
    }, errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    df, n_susp = fetch()
    old_files = sorted(glob.glob(str(DAILY / "*" / f"{CODE}.parquet")))
    ok, metrics, errs = validate(df, old_files)
    print("validate:", "OK" if ok else "FAIL", metrics, errs)
    if not ok:
        print("中止：校验未通过")
        sys.exit(1)
    if args.apply:
        for p in old_files:
            pp = Path(p)
            dest = BAK / pp.parent.name / pp.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pp, dest)
            pp.unlink()
        for yr, grp in df.groupby(df["date"].dt.year):
            d = DAILY / str(yr)
            d.mkdir(parents=True, exist_ok=True)
            grp.to_parquet(d / f"{CODE}.parquet", index=False)
        reg = pd.read_parquet(REG)
        reg["code"] = reg["code"].astype(str).str.zfill(6)
        reg = reg.set_index("code")
        reg.loc[CODE, "basis"] = "qfq"
        reg.loc[CODE, "source"] = "baostock_qfq_rebuild_20261226"
        reg.reset_index().to_parquet(REG, index=False)
    OUT.write_text(json.dumps({
        "as_of": AS_OF_20261226, "applied": bool(args.apply),
        "suspended_days_excluded": n_susp, "metrics": metrics,
    }, ensure_ascii=False, indent=2))
    print("done applied=", args.apply)


if __name__ == "__main__":
    main()
