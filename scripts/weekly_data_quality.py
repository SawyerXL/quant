"""
周度全量数据质量检查 — 覆盖五大域：行情 / 财务 / 成分股 / 停复牌 / 分红除权。

只读扫描，不删历史数据。产出结构化 findings JSON，报告由人工撰写。
用途：补 daily_data_quality.py（每日窄范围新鲜度/跳变）之不足 —— 每周对全库
做一次 缺失/重复/异常 三向扫描。

检查项（五大域）:
  D1 行情 daily/YYYY/*.parquet
     - 目录/文件清单异常（空年目录、.bak 杂散文件、未来年份）
     - csi800 宇宙: 最新日期落后、近 N 交易日缺失、文件内重复日期
     - 近一年 OHLC 一致性 / 零负价 / 涨跌停外跳变 / 量价比值
  D2 财务 financial/*.parquet + meta/financial_quarterly.parquet
     - 覆盖缺口、report_date 重复/乱序、极端值
  D3 成分股 meta/csi800_members_official / csi800_pit_weights / members_history
     - 数量、重复、权重和、日期覆盖
  D4 停复牌（无专表，从日线推断）
     - close<=0 停牌占位行、长缺口
  D5 分红除权 meta/dividends_sina + adjust_basis_registry
     - 重复、负派息、未来日期、非交易日除权、as_of 陈旧、code 覆盖

用法: python scripts/weekly_data_quality.py [--out logs/weekly_dq_YYYYMMDD.json]
"""
import sys
from pathlib import Path
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import json, glob, os
import pandas as pd
import numpy as np
from datetime import date, timedelta

DATA = ROOT / "data_store"
META = DATA / "meta"
UNIVERSE = "csi800_members_official"
RECENT_TRADE_DAYS = 20          # 覆盖/落后检查的近端窗口
ANOMALY_YEARS = 1               # 异常扫描的行情年跨度
PRICE_JUMP = 0.30               # 单日|收益|超此值=疑似异常(30% 覆盖创业板/科创板 30cm)


def _load_meta(name):
    p = META / f"{name}.parquet"
    return pd.read_parquet(p) if p.exists() else pd.DataFrame()


def _verified_suspensions():
    """独立源核验停牌集合 {(code, date)}（baostock tradestatus=0）。"""
    d = _load_meta("verified_suspensions")
    if d.empty or "code" not in d.columns or "date" not in d.columns:
        return set()
    return set(zip(d["code"].astype(str).str.zfill(6),
                   pd.to_datetime(d["date"]).dt.strftime("%Y-%m-%d")))


def _verified_no_dividend():
    d = _load_meta("verified_no_dividend")
    if d.empty or "code" not in d.columns:
        return set()
    return set(d["code"].astype(str).str.zfill(6))


def _dividend_exdate_exceptions():
    """已知源缺失的现金分红除权日例外（需带独立源证据的 JSON）。"""
    p = META / "dividend_exdate_exceptions.json"
    if not p.exists():
        return set()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return {(str(x["code"]).zfill(6), str(x["ann_date"])[:10],
                 round(float(x["dividend"]), 5))
                for x in d.get("cash_missing_exceptions", [])}
    except Exception:
        return set()


def ratio_bad_recent(df, n: int = 60) -> int:
    """近期 n 根 bar 的 amount/volume 偏离 [low,high]±20% 的行数。

    历史段 qfq 价与未复权成交额口径不同（除权因子）会天然偏离，
    单位错误/量额混写只需在最新 n 根（qfq as-of≈原始价）上抓。
    """
    need = {"open", "high", "low", "close", "volume", "amount"}
    if not need <= set(df.columns):
        return 0
    d = df.dropna(subset=["open", "high", "low", "close"]).tail(n)
    if d.empty:
        return 0
    pos = d["volume"] > 0
    if not pos.any():
        return 0
    r = d.loc[pos, "amount"] / d.loc[pos, "volume"]
    lo = np.minimum(d.loc[pos, "open"], d.loc[pos, "close"])
    hi = np.maximum(d.loc[pos, "open"], d.loc[pos, "close"])
    return int(((r < lo * 0.8) | (r > hi * 1.2)).sum())


def _load_calendar():
    cal = _load_meta("trade_calendar")
    if cal.empty:
        return []
    return sorted(pd.to_datetime(cal["trade_date"]).dt.strftime("%Y-%m-%d").tolist())


def _universe_codes():
    df = _load_meta(UNIVERSE)
    return sorted(df["code"].astype(str).str.zfill(6).tolist()) if not df.empty else []


def _daily_path(code, year):
    return DATA / "daily" / str(year) / f"{code}.parquet"


# ── D1b 身份一致性（2026-12-26 新增：MCP 初始建库错配实锤）────────
def identity_issue(path):
    """检查单文件行内代码/币种与文件名是否一致；返回 issue 字符串或 None。"""
    import pyarrow.parquet as pq
    code = Path(path).stem
    if not (len(code) == 6 and code.isdigit()):
        return None
    try:
        sch = set(pq.read_schema(path).names)
    except Exception:
        return None
    cols = [c for c in ("股票代码", "证券代码", "币种", "code") if c in sch]
    if not cols:
        return None
    try:
        d = pd.read_parquet(path, columns=cols)
    except Exception:
        return None
    issues = []
    if "股票代码" in d.columns:
        sc = pd.to_numeric(d["股票代码"], errors="coerce").dropna()
        if len(sc) and (sc.astype(int).astype(str).str.zfill(6) != code).any():
            issues.append("股票代码≠文件名")
    if "证券代码" in d.columns:
        sc = d["证券代码"].dropna().astype(str).str.upper()
        if len(sc) and (sc != code).any():
            issues.append("证券代码≠文件名")
    if "币种" in d.columns:
        cur = d["币种"].dropna().astype(str).str.upper()
        if len(cur) and (cur != "CNY").mean() > 0.5:
            issues.append("币种非CNY")
    if "code" in d.columns:
        sc = d["code"].dropna().astype(str).str.zfill(6)
        if len(sc) and (sc != code).any():
            issues.append("code列≠文件名")
    return ";".join(issues) if issues else None


def scan_identity(universe):
    """身份一致性检查：近两年全部文件 + 宇宙全历史（2019+）。"""
    f = {"domain": "身份一致性", "items": []}
    targets = set()
    cur = int(date.today().year)
    for y in (cur - 1, cur):
        targets.update(glob.glob(str(DATA / "daily" / str(y) / "*.parquet")))
    for c in universe:
        for y in range(2019, cur + 1):
            p = DATA / "daily" / str(y) / f"{c}.parquet"
            if p.exists():
                targets.add(str(p))
    bad = []
    for p in sorted(targets):
        iss = identity_issue(p)
        if iss:
            bad.append([Path(p).stem, Path(p).parent.name, iss])
    f["items"].append({
        "check": "行内代码/币种与文件名一致",
        "ok": len(bad) == 0,
        "detail": f"扫描{len(targets)}文件, 身份错配{len(bad)}个",
        "bad": bad[:50],
    })
    return f


# ── D1 行情 ──────────────────────────────────────────────
def scan_daily(cal, universe):
    f = {"domain": "行情", "items": []}

    # 1.1 目录/文件清单
    year_dirs = sorted([y for y in os.listdir(DATA / "daily") if y.isdigit()], key=int)
    empty_future = [y for y in year_dirs if int(y) > int(date.today().year)]
    empty_future_nonempty = [y for y in empty_future
                             if len(glob.glob(str(DATA / "daily" / y / "*.parquet"))) > 0]
    empty_zero = [y for y in year_dirs if len(glob.glob(str(DATA / "daily" / y / "*.parquet"))) == 0]
    stray = []
    for root, _, files in os.walk(DATA / "daily"):
        for fn in files:
            if not fn.endswith(".parquet"):
                stray.append(os.path.join(root, fn))
    f["items"].append({"check": "目录清单", "ok": not stray and not empty_future_nonempty,
                       "detail": f"年目录{len(year_dirs)}个(1990..{year_dirs[-1]}), 空目录{len(empty_zero)}个(2027+), 杂散非parquet文件{len(stray)}个",
                       "stray": stray, "empty_future_nonempty": empty_future_nonempty})

    # 1.2 宇宙覆盖与落后
    latest = []
    dup_dates = []
    missing_recent = []
    susp_verified = _verified_suspensions()
    susp_exempt = []
    for code in universe:
        frames = []
        dups = 0
        for year in range(int(date.today().year) - ANOMALY_YEARS - 2, int(date.today().year) + 1):
            p = _daily_path(code, year)
            if p.exists():
                try:
                    d = pd.read_parquet(p, columns=["date"])
                    frames.append(d)
                    dups += int(d["date"].duplicated().sum())
                except Exception:
                    pass
        if not frames:
            missing_recent.append(code)
            continue
        all_d = pd.concat(frames)
        dts = pd.to_datetime(all_d["date"]).dt.strftime("%Y-%m-%d")
        latest.append((code, dts.max()))
        if dups:
            dup_dates.append((code, dups))
        # 近端缺失交易日
        recent_cal = [d for d in cal if d <= date.today().strftime("%Y-%m-%d")][-RECENT_TRADE_DAYS:]
        have = set(dts)
        miss = [d for d in recent_cal if d not in have]
        raw_n = len(miss)
        miss = [d for d in miss if (code, d) not in susp_verified]
        if raw_n > len(miss):
            susp_exempt.append((code, raw_n - len(miss)))
        if miss:
            missing_recent.append((code, len(miss), miss[-1]))

    today_str = date.today().strftime("%Y-%m-%d")
    past_cal = [d for d in cal if d <= today_str]
    last_td = past_cal[-1] if past_cal else cal[-1]
    stale = [(c, d) for c, d in latest if d < last_td]
    no_file = sum(1 for x in missing_recent if isinstance(x, str))
    f["items"].append({"check": "宇宙日线文件存在性", "ok": no_file == 0,
                       "detail": f"宇宙{len(universe)}只, 无任何日线文件{no_file}只"})
    f["items"].append({"check": "最新日期落后", "ok": len(stale) == 0,
                       "detail": f"最近交易日{last_td}, 落后{len(stale)}只", "stale": stale[:20]})
    f["items"].append({"check": "文件内重复日期", "ok": len(dup_dates) == 0,
                       "detail": f"{len(dup_dates)}只存在重复date", "dup_dates": dup_dates[:20]})
    f["items"].append({"check": "近{N}交易日缺失".format(N=RECENT_TRADE_DAYS), "ok": len(missing_recent) == 0,
                       "detail": f"{len(missing_recent)}只缺失近{RECENT_TRADE_DAYS}交易日数据"
                                 + (f"（已核验停牌豁免{sum(n for _, n in susp_exempt)}日）" if susp_exempt else ""),
                       "missing_recent": missing_recent[:30],
                       "suspension_exempt": susp_exempt[:30]})

    # 1.3 近一年 OHLC/量价异常
    ohlc_bad, zero_price, jump, ratio_bad = [], [], [], []
    for code in universe:
        frames = []
        for year in range(int(date.today().year) - ANOMALY_YEARS, int(date.today().year) + 1):
            p = _daily_path(code, year)
            if p.exists():
                try:
                    frames.append(pd.read_parquet(p))
                except Exception:
                    pass
        if not frames:
            continue
        df = pd.concat(frames)
        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values("date")
        for col in ["open", "high", "low", "close", "volume", "amount"]:
            if col not in df.columns:
                continue
        df = df.dropna(subset=["open", "high", "low", "close"])
        if df.empty:
            continue
        o, h, l, c = df["open"], df["high"], df["low"], df["close"]
        bad = (l > np.minimum(o, c) + 1e-6) | (h < np.maximum(o, c) - 1e-6)
        if bad.any():
            ohlc_bad.append((code, int(bad.sum())))
        if (c <= 0).any():
            zero_price.append((code, int((c <= 0).sum())))
        ret = c.pct_change().abs()
        j = ret[ret > PRICE_JUMP]
        if len(j):
            jump.append((code, int(len(j)), float(j.max())))
        rb_n = ratio_bad_recent(df, 60)
        if rb_n:
            ratio_bad.append((code, rb_n))

    f["items"].append({"check": "OHLC一致性", "ok": len(ohlc_bad) == 0,
                       "detail": f"{len(ohlc_bad)}只存在 low>min(O,C) 或 high<max(O,C)", "ohlc_bad": ohlc_bad[:30]})
    f["items"].append({"check": "零/负收盘", "ok": len(zero_price) == 0,
                       "detail": f"{len(zero_price)}只存在 close<=0 行(停牌占位/脏值)", "zero_price": zero_price[:30]})
    f["items"].append({"check": "超{:.0%}跳变".format(PRICE_JUMP), "ok": len(jump) == 0,
                       "detail": f"{len(jump)}只存在单日|收益|>{PRICE_JUMP:.0%}(含新股首日)", "jump": jump[:30]})
    f["items"].append({"check": "量价比值(近60日)", "ok": len(ratio_bad) == 0,
                       "detail": f"{len(ratio_bad)}只近60交易日 amount/volume 偏离均价±20%（历史 qfq/未复权口径差不算）",
                       "ratio_bad": ratio_bad[:30]})
    return f


# ── D2 财务 ──────────────────────────────────────────────
def scan_financial(universe):
    f = {"domain": "财务", "items": []}
    files = glob.glob(str(DATA / "financial" / "*.parquet"))
    codes_with = {os.path.basename(p)[:6] for p in files}
    missing = [c for c in universe if c not in codes_with]
    f["items"].append({"check": "财务文件覆盖", "ok": len(missing) == 0,
                       "detail": f"财务文件{len(files)}个, 宇宙内缺财务{len(missing)}只", "missing": missing[:30]})

    dup_rpt, disorder, extreme = [], [], []
    for p in files:
        try:
            df = pd.read_parquet(p)
        except Exception as e:
            f["items"].append({"check": "文件可读", "ok": False, "detail": f"{p} 读取失败: {e}"})
            continue
        code = os.path.basename(p)[:6]
        if "report_date" not in df.columns:
            continue
        if df["report_date"].duplicated().any():
            dup_rpt.append((code, int(df["report_date"].duplicated().sum())))
        rd = pd.to_datetime(df["report_date"]).sort_values()
        if not rd.is_monotonic_increasing:
            disorder.append(code)
        for col in ["eps_ttm", "bvps", "roe_annualized"]:
            if col in df.columns:
                v = pd.to_numeric(df[col], errors="coerce")
                if (v.abs() > 1e6).any():
                    extreme.append((code, col, float(v.abs().max())))
    f["items"].append({"check": "report_date重复", "ok": len(dup_rpt) == 0,
                       "detail": f"{len(dup_rpt)}只存在重复报告期", "dup_rpt": dup_rpt[:20]})
    f["items"].append({"check": "report_date乱序", "ok": len(disorder) == 0,
                       "detail": f"{len(disorder)}只报告期非单调", "disorder": disorder[:20]})
    f["items"].append({"check": "极端财务值", "ok": len(extreme) == 0,
                       "detail": f"{len(extreme)}处 |值|>1e6", "extreme": extreme[:20]})

    fq = _load_meta("financial_quarterly")
    if not fq.empty:
        dup = fq.duplicated(subset=["code", "report_date"]).sum()
        rd_max = fq["report_date"].max()
        f["items"].append({"check": "financial_quarterly重复", "ok": dup == 0,
                           "detail": f"{len(fq)}行, (code,report_date)重复{dup}行, 最新报告期{rd_max}"})
    return f


# ── D3 成分股 ────────────────────────────────────────────
def scan_constituents():
    f = {"domain": "成分股", "items": []}
    off = _load_meta(UNIVERSE)
    if not off.empty:
        dup = off["code"].duplicated().sum()
        n = off["code"].nunique()
        f["items"].append({"check": "csi800_members_official", "ok": n == 800 and dup == 0,
                           "detail": f"{n}只(去重), 重复{dup}, as_of={off['as_of'].unique().tolist() if 'as_of' in off.columns else 'N/A'}"})

    w = _load_meta("csi800_pit_weights")
    if not w.empty:
        dup = w.duplicated(subset=["code", "trade_date"]).sum()
        ws = w.groupby("trade_date")["weight"].sum()
        off_sum = int((np.abs(ws - 100) > 1).sum())
        nneg = int((w["weight"] < 0).sum())
        ncode = w.groupby("trade_date")["code"].nunique()
        bad_count = int((ncode != 800).sum())
        f["items"].append({"check": "pit_weights重复", "ok": dup == 0,
                           "detail": f"{len(w)}行, 重复(码,日){dup}行"})
        f["items"].append({"check": "pit_weights权重和", "ok": off_sum == 0,
                           "detail": f"{len(ws)}个日期, 权重和偏离100%超过1pp的有{off_sum}天, 负权重{nneg}"})
        f["items"].append({"check": "pit_weights成分数", "ok": bad_count == 0,
                           "detail": f"每日期成分数!=800 的有{bad_count}天, 日期范围 {w['trade_date'].min().date()}~{w['trade_date'].max().date()}"})

    mh = sorted(glob.glob(str(META / "members_history" / "*.parquet")))
    counts = []
    for p in mh:
        try:
            d = pd.read_parquet(p)
            counts.append((os.path.basename(p), len(d)))
        except Exception:
            counts.append((os.path.basename(p), -1))
    f["items"].append({"check": "members_history周快照", "ok": all(c == 800 for _, c in counts),
                       "detail": f"{len(mh)}个周快照: {counts}"})
    return f


# ── D4 停复牌（推断）─────────────────────────────────────
def scan_suspension(cal, universe):
    f = {"domain": "停复牌", "items": []}
    vs = _load_meta("verified_suspensions")
    if not vs.empty:
        vs_codes = vs["code"].astype(str).str.zfill(6).nunique() if "code" in vs.columns else 0
        f["items"].append({"check": "停复牌独立核验表", "ok": True,
                           "detail": f"baostock tradestatus=0 核验 {len(vs)}行/{vs_codes}只；仅覆盖查过的缺口，其余仍靠推断（盲区）"})
    else:
        f["items"].append({"check": "停复牌独立核验表", "ok": False,
                           "detail": "无独立停复牌核验表；停牌只能从日线缺失/close<=0推断"})
    susp_verified = _verified_suspensions()
    # 长缺口：近90个交易日缺失>10天的宇宙票（排除已退市/长期停牌，仅报告）
    long_gap = []
    for code in universe:
        frames = []
        for year in range(int(date.today().year) - 1, int(date.today().year) + 1):
            p = _daily_path(code, year)
            if p.exists():
                try:
                    frames.append(pd.read_parquet(p, columns=["date", "close"]))
                except Exception:
                    pass
        if not frames:
            continue
        df = pd.concat(frames)
        dts = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        recent = [d for d in cal if d <= date.today().strftime("%Y-%m-%d")][-90:]
        miss_dates = [d for d in recent if d not in set(dts)]
        raw_n = len(miss_dates)
        miss = len([d for d in miss_dates if (code, d) not in susp_verified])
        if miss > 10:
            long_gap.append((code, miss, raw_n - miss))
    f["items"].append({"check": "近90交易日长缺口(推断停牌)", "ok": len(long_gap) == 0,
                       "detail": f"{len(long_gap)}只缺>10个交易日(停牌/退市/数据断更)", "long_gap": long_gap[:30]})
    return f


# ── D5 分红除权 ──────────────────────────────────────────
def scan_dividends(cal, universe):
    f = {"domain": "分红除权", "items": []}
    div = _load_meta("dividends_sina")
    if not div.empty:
        div["code"] = div["code"].astype(str).str.zfill(6)
        ex0 = pd.to_datetime(div["除权除息日"], errors="coerce")
        dup = int((ex0.notna() & div.duplicated(subset=["code", "除权除息日"], keep=False)).sum())
        neg = int((pd.to_numeric(div["派息"], errors="coerce") < 0).sum())
        ex = pd.to_datetime(div["除权除息日"], errors="coerce")
        today_ts = pd.Timestamp(date.today())
        future = int((ex > today_ts).sum())
        future_far = int((ex > today_ts + pd.Timedelta(days=30)).sum())
        none_ex = int(ex.isna().sum())
        ann_str = pd.to_datetime(div["公告日期"], errors="coerce").dt.strftime("%Y-%m-%d")
        paid = pd.to_numeric(div["派息"], errors="coerce").fillna(0)
        ex_missing = ex.isna()
        zero_missing = ex_missing & (paid == 0)
        cash_missing = ex_missing & (paid > 0)
        exc = _dividend_exdate_exceptions()
        known_cash = []
        unknown_cash = []
        for i in div.index[cash_missing]:
            key = (str(div.at[i, "code"]).zfill(6), str(ann_str.at[i])[:10],
                   round(float(paid.at[i]), 5))
            (known_cash if key in exc else unknown_cash).append(key)
        exstr = ex.dt.strftime("%Y-%m-%d")
        # 日历仅覆盖 2019-01-02 起，仅统计日历范围内的除权日是否交易日
        in_cal_range = (ex >= pd.Timestamp("2019-01-01")) & (ex <= pd.Timestamp(date.today()))
        not_td = int(((~exstr.isin(set(cal))) & in_cal_range).sum()) if cal else -1
        asof = div["as_of"].max() if "as_of" in div.columns else None
        codes_covered = div["code"].nunique()
        missing = [c for c in universe if c not in set(div["code"])]
        nodiv = _verified_no_dividend()
        missing_unverified = [c for c in missing if c not in nodiv]
        f["items"].append({"check": "分红除权重复", "ok": dup == 0,
                           "detail": f"{len(div)}行, 重复(码,除权日){dup}行"})
        f["items"].append({"check": "负/未来/非交易日", "ok": neg == 0 and future_far == 0 and not_td == 0,
                           "detail": f"负派息{neg}, 未来除权日{future}(>30天{future_far}), 除权日缺失{none_ex}, 除权日非交易日(2019+){not_td}"})
        f["items"].append({"check": "除权日缺失", "ok": len(unknown_cash) == 0,
                           "detail": f"现金分红(派息>0)缺除权日{int(cash_missing.sum())}行"
                                     f"(已知源缺失例外{len(known_cash)}行, 未解释{len(unknown_cash)}行); "
                                     f"非现金转增记录缺源除权日{int(zero_missing.sum())}行(派息=0, 不计)",
                           "known_exceptions": sorted(known_cash),
                           "unknown": sorted(unknown_cash)})
        f["items"].append({"check": "非现金转增记录", "ok": True,
                           "detail": f"{int(zero_missing.sum())}行派息=0且无除权日(原始新浪/Tushare核验为转增/送股，非现金分红事件)"})
        f["items"].append({"check": "分红覆盖与新鲜度", "ok": len(missing_unverified) == 0,
                           "detail": f"覆盖{codes_covered}只, 宇宙内无分红记录{len(missing)}只"
                                     f"(独立源核验无分红{len(missing) - len(missing_unverified)}只, 未核验{len(missing_unverified)}只), as_of={asof}",
                           "missing": missing_unverified[:30]})

    reg = _load_meta("adjust_basis_registry")
    if not reg.empty:
        dup = reg["code"].duplicated().sum()
        src = reg["source"].value_counts().to_dict() if "source" in reg.columns else {}
        f["items"].append({"check": "adjust_basis_registry", "ok": dup == 0,
                           "detail": f"{len(reg)}行, 重复码{dup}, source分布{src}"})
    return f


def main():
    out = ROOT / "logs" / f"weekly_data_quality_{date.today().strftime('%Y%m%d')}.json"
    if len(sys.argv) > 2 and sys.argv[1] == "--out":
        out = Path(sys.argv[2])
    cal = _load_calendar()
    universe = _universe_codes()
    results = {
        "as_of": date.today().strftime("%Y-%m-%d"),
        "trade_calendar": {"min": cal[0], "max": cal[-1], "n": len(cal)} if cal else None,
        "universe": {"name": UNIVERSE, "n": len(universe)},
        "domains": [scan_daily(cal, universe), scan_identity(universe),
                    scan_financial(universe), scan_constituents(),
                    scan_suspension(cal, universe), scan_dividends(cal, universe)],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    # 终端汇总
    n_bad = 0
    for d in results["domains"]:
        print(f"\n### {d['domain']}")
        for it in d["items"]:
            mark = "OK " if it["ok"] else "FAIL"
            if not it["ok"]:
                n_bad += 1
            print(f"  [{mark}] {it['check']}: {it['detail']}")
    print(f"\n===== 共 {n_bad} 项未通过，结果已写 {out} =====")


if __name__ == "__main__":
    main()
