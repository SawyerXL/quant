"""修复日线库身份错配（2026-12-26）。

背景（周检 2026-12-26 实锤）:
  - MCP FinQuery 初始建库（2026-09-02）把另一只股票的历史行情写进了
    部分代码的日线文件（行内 股票代码/股票名称 与文件名不符）:
    例: 001257 盛龙股份 2019-2026.6.2 实为波导股份 600130;
        002181 粤传媒 2019-2026.5 实为马应龙 600993;
        603012 创力集团 2022-2026 实为美股 LTRX 创力(币种 USD)。
  - 同一代码 2026 年的正常段是新浪 qfq（日更主源），与修复源同源。

修复原则（P0 证据先行 + 闸门八/十五）:
  1. 全量扫描 1990-2026 日线文件，凡行内 股票代码/证券代码 != 文件名 或
     币种非 CNY（占比>50%），判为污染代码；
  2. 从新浪 qfq 重拉全历史（与日更同一数据源、同一单位契约 万股/万元），
     逐项校验: OHLC 一致性 / 量价比值 / 近期正常段收益相关 / baostock
     2024-2025 收益相关 / 无异常跳变；
  3. 旧文件先复制备份到 backup_daily_identity_20261226/，再按年写回；
     重拉后不存在的年份（如新股上市前的错配年份）删除；
  4. adjust_basis_registry 标记 basis=qfq, source=sina_qfq_repair_20261226。

用法: python scripts/repair_daily_identity_20261226.py [--apply]
默认 dry-run（只拉取+校验，不写库）。
"""
import argparse
import glob
import json
import shutil
import sys
import time
from collections import defaultdict
from pathlib import Path

import akshare as ak
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from loguru import logger

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

DAILY = ROOT / "data_store" / "daily"
BS = ROOT / "data_store" / "baostock" / "daily"
REG = ROOT / "data_store" / "meta" / "adjust_basis_registry.parquet"
BAK = ROOT / "data_store" / "backup_daily_identity_20261226"
OUT = ROOT / "logs" / "repair_daily_identity_20261226.json"
AS_OF_20261226 = "2026-12-26"   # 工件 as_of 冻结（闸门十三）


def _detect_bad_codes():
    """扫描全历史，返回 {code: sorted years}（身份错配/非CNY）。"""
    bad = defaultdict(set)
    for y in range(1990, 2027):
        for f in glob.glob(str(DAILY / str(y) / "*.parquet")):
            code = Path(f).stem
            if not (len(code) == 6 and code.isdigit()):
                continue
            try:
                sch = set(pq.read_schema(f).names)
                cols = [c for c in ("股票代码", "证券代码", "币种")
                        if c in sch]
                if not cols:
                    continue
                d = pd.read_parquet(f, columns=cols)
                flagged = False
                if "股票代码" in d.columns:
                    sc = pd.to_numeric(d["股票代码"], errors="coerce").dropna()
                    if len(sc) and (sc.astype(int).astype(str).str.zfill(6)
                                    != code).any():
                        flagged = True
                if "证券代码" in d.columns:
                    sc = d["证券代码"].dropna().astype(str).str.upper()
                    if len(sc) and (sc != code).any():
                        flagged = True
                if "币种" in d.columns:
                    cur = d["币种"].dropna().astype(str).str.upper()
                    if len(cur) and (cur != "CNY").mean() > 0.5:
                        flagged = True
                if flagged:
                    bad[code].add(y)
            except Exception:
                continue
    return {k: sorted(v) for k, v in sorted(bad.items())}


def _fetch_sina(code):
    prefix = "sh" if code.startswith("6") else (
        "bj" if code[:1] in "489" else "sz")
    last_err = None
    for attempt in range(3):
        try:
            raw = ak.stock_zh_a_daily(
                symbol=f"{prefix}{code}", start_date="19900101",
                end_date=AS_OF_20261226.replace("-", ""), adjust="qfq")
            if raw is not None and len(raw):
                return raw
            last_err = "empty"
        except Exception as e:
            last_err = str(e)[:100]
        time.sleep(1.0 + attempt)
    raise RuntimeError(f"sina fetch failed: {last_err}")


def _clean(raw, code):
    df = raw.copy()
    df["date"] = pd.to_datetime(df["date"])
    for c in ("open", "high", "low", "close", "volume", "amount"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["date", "close", "open", "high", "low"])
    df = df[(df["close"] > 0) & (df["open"] > 0)].sort_values("date")
    df = df.drop_duplicates("date", keep="last").reset_index(drop=True)
    df["code"] = code
    df["volume"] = df["volume"] / 1e4
    df["amount"] = df["amount"] / 1e4
    df["pct_chg"] = (df["close"].pct_change() * 100).round(4)
    cols = ["date", "code", "open", "high", "low", "close",
            "volume", "amount", "pct_chg"]
    return df[cols]


def _validate(code, df, old_files):
    """返回 (ok, metrics, errors)."""
    errs = []
    if len(df) < 20:
        errs.append(f"rows<20 ({len(df)})")
    # OHLC 一致性（qfq 价格）
    bad_ohlc = ((df["high"] < df[["open", "close"]].max(axis=1) * 0.999)
                | (df["low"] > df[["open", "close"]].min(axis=1) * 1.001)).sum()
    if bad_ohlc:
        errs.append(f"OHLC不一致 {int(bad_ohlc)}行")
    # 量价比值: 最近 20 根（qfq as-of=最新，价格≈原始价）amount/volume
    # 应落在 [low,high] 附近（历史段 qfq 价与未复权成交额不可直接比）
    recent = df.tail(20)
    pos = recent["volume"] > 0
    ratio_ok = 1.0
    if pos.any():
        ratio = recent.loc[pos, "amount"] / recent.loc[pos, "volume"]
        ratio_ok = float(((ratio >= recent.loc[pos, "low"] * 0.95)
                          & (ratio <= recent.loc[pos, "high"] * 1.05)).mean())
        if ratio_ok < 0.90:
            errs.append(f"近期量价比值带内率 {ratio_ok:.3f}")
    # 绝对量级: 中位成交额(万元)
    med_amt = float(df["amount"].median()) if len(df) else 0.0
    if not (100 <= med_amt <= 5e6):
        errs.append(f"中位成交额异常 {med_amt:.1f}万元")
    # 跳变检查: 1997 年涨跌停制度后（首日新股豁免 1 次）
    ret = df["close"].pct_change()
    ret97 = ret[df["date"] >= pd.Timestamp("1997-01-01")]
    jumps = int((ret97.abs() > 0.5).sum())
    if jumps > 1:
        errs.append(f"跳变>50% {jumps}次")
    # 近期段锚: 2026-07 以后与库内正常段收益一致（单日除权陈旧差异
    # 用 bad_days 计数隔离，不能被单日异常拉低 corr 误杀）
    recent_n, recent_corr, recent_med, recent_bad = 0, None, None, None
    p26 = DAILY / "2026" / f"{code}.parquet"
    if p26.exists():
        ex = pd.read_parquet(p26, columns=["date", "close"])
        ex["date"] = pd.to_datetime(ex["date"])
        ex = ex.sort_values("date")
        ex = ex[ex["date"] >= pd.Timestamp("2026-07-01")]
        m = ex.merge(df[["date", "close"]], on="date", suffixes=("_o", "_n"))
        recent_n = len(m)
        if recent_n >= 20:
            r_o = m["close_o"].pct_change()
            r_n = m["close_n"].pct_change()
            recent_corr = float(r_o.corr(r_n))
            recent_med = float((r_o - r_n).abs().median())
            recent_bad = int(((r_o - r_n).abs() > 0.02).sum())
            if not (recent_med < 0.005 and recent_bad <= 2):
                errs.append(f"近期锚不过 corr={recent_corr:.3f} "
                            f"med={recent_med:.4f} bad={recent_bad} n={recent_n}")
    # baostock 2024-2025 收益锚
    bs_n, bs_corr, bs_bad = 0, None, None
    bp = BS / f"{code}.parquet"
    if bp.exists():
        b = pd.read_parquet(bp, columns=["date", "close"])
        b["date"] = pd.to_datetime(b["date"])
        b["close"] = pd.to_numeric(b["close"], errors="coerce")
        b = b.dropna().sort_values("date")
        m = b.merge(df[["date", "close"]], on="date", suffixes=("_b", "_n"))
        bs_n = len(m)
        if bs_n >= 60:
            rb = m["close_b"].pct_change().abs()
            rn = m["close_n"].pct_change().abs()
            bs_corr = float(m["close_b"].pct_change().corr(
                m["close_n"].pct_change()))
            bs_bad = int(((m["close_b"].pct_change()
                           - m["close_n"].pct_change()).abs() > 0.02).sum())
            if not (bs_corr > 0.95 and bs_bad <= 8):
                errs.append(f"baostock锚不过 corr={bs_corr:.3f} "
                            f"bad={bs_bad} n={bs_n}")
    metrics = {
        "rows": int(len(df)),
        "start": str(df["date"].min().date()) if len(df) else None,
        "end": str(df["date"].max().date()) if len(df) else None,
        "median_amount_wan": round(med_amt, 1),
        "recent_ratio_inband": round(ratio_ok, 3),
        "jumps_gt50": jumps,
        "recent_overlap_n": recent_n,
        "recent_corr": None if recent_corr is None else round(recent_corr, 4),
        "recent_med_abs_ret_diff": None if recent_med is None else round(recent_med, 5),
        "recent_bad_days": recent_bad,
        "baostock_overlap_n": bs_n,
        "baostock_corr": None if bs_corr is None else round(bs_corr, 4),
        "baostock_bad_days": bs_bad,
        "old_years": [int(Path(p).parent.name) for p in old_files],
    }
    return (len(errs) == 0), metrics, errs


def _apply_write(code, df, old_files, backup=True):
    # 备份旧文件并移出（重拉后不存在的年份也要清掉，闸门十五）
    for p in old_files:
        pp = Path(p)
        dest = BAK / pp.parent.name / pp.name
        if backup:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pp, dest)
        pp.unlink()
    for yr, grp in df.groupby(df["date"].dt.year):
        d = DAILY / str(yr)
        d.mkdir(parents=True, exist_ok=True)
        grp.to_parquet(d / f"{code}.parquet", index=False)


def _update_registry(codes):
    reg = pd.read_parquet(REG)
    if "code" not in reg.columns:
        reg = pd.DataFrame(columns=["code", "basis", "source"])
    reg["code"] = reg["code"].astype(str).str.zfill(6)
    reg = reg.set_index("code")
    for c in codes:
        reg.loc[c, "basis"] = "qfq"
        reg.loc[c, "source"] = "sina_qfq_repair_20261226"
    reg.reset_index().to_parquet(REG, index=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    logger.remove()
    logger.add(sys.stderr, level="INFO")

    bad = _detect_bad_codes()
    logger.info(f"检测到身份错配代码 {len(bad)} 只")
    results, failed = {}, []
    for i, (code, years) in enumerate(bad.items()):
        old_files = sorted(glob.glob(str(DAILY / "*" / f"{code}.parquet")))
        try:
            raw = _fetch_sina(code)
            df = _clean(raw, code)
            ok, metrics, errs = _validate(code, df, old_files)
            results[code] = {"ok": ok, "errors": errs, "bad_years": years,
                             **metrics}
            status = "OK" if ok else "FAIL"
            print(f"[{i+1}/{len(bad)}] {code} {status} rows={metrics['rows']} "
                  f"{metrics['start']}..{metrics['end']} "
                  f"recent_corr={metrics['recent_corr']} bs_corr={metrics['baostock_corr']} "
                  f"{errs if errs else ''}", flush=True)
            if ok and args.apply:
                _apply_write(code, df, old_files)
        except Exception as e:
            failed.append(code)
            results[code] = {"ok": False, "errors": [str(e)], "bad_years": years}
            print(f"[{i+1}/{len(bad)}] {code} ERROR {e}", flush=True)

    ok_codes = [c for c, r in results.items() if r["ok"]]
    if args.apply and ok_codes:
        _update_registry(ok_codes)
    summary = {
        "as_of": AS_OF_20261226,
        "applied": bool(args.apply),
        "n_bad_codes": len(bad),
        "n_ok": len(ok_codes),
        "n_failed": len(failed),
        "failed": failed,
        "results": results,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\n汇总: bad={len(bad)} ok={len(ok_codes)} failed={len(failed)} "
          f"applied={args.apply} -> {OUT}")


if __name__ == "__main__":
    main()
