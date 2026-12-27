#!/usr/bin/env python3
# coding: utf-8
"""分类分红表 48 行除权日缺失（2026-12-27）。

背景：weekly_data_quality 报 dividends_sina 48 行除权除息日为 None。
取证：
- 原始新浪 `stock_history_dividend_detail` 对 46 个涉及代码重拉（2026-12-27）；
- 独立源 Tushare `dividend` 对 46 个代码全量拉取（仅作核验，不改分红数值）。
结论（写入 data_store/meta/dividend_exdate_exceptions.json）：
- 44 行 `派息=0` 全部是转增/送股记录（原始新浪 `转增>0` 或 Tushare
  `stk_co_rate>0`；无现金分红，不产生现金分红除权事件）；
- 4 行 `派息>0` 在原始新浪与 Tushare 均无可用除权日（002192 三条的
  Tushare ex_date=None；600572 2004 记录 Tushare 无对应实施记录）→
  登记为「已知源缺失例外」，需在周检中显式披露而非静默。
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DIV = ROOT / "data_store" / "meta" / "dividends_sina.parquet"
RAW = ROOT / "logs" / "dividends_raw_48codes_20261227.parquet"
TS = ROOT / "logs" / "tushare_dividend_46codes_20261227.parquet"
OUT = ROOT / "data_store" / "meta" / "dividend_exdate_exceptions.json"
LOG = ROOT / "logs" / "dividend_exdate_classification_20261227.json"


def main() -> int:
    div = pd.read_parquet(DIV)
    div["code"] = div["code"].astype(str).str.zfill(6)
    div["公告日期"] = pd.to_datetime(div["公告日期"], errors="coerce").dt.strftime("%Y-%m-%d")
    div["派息"] = pd.to_numeric(div["派息"], errors="coerce")
    ex = pd.to_datetime(div["除权除息日"], errors="coerce")
    miss = div[ex.isna()].copy()

    raw = pd.read_parquet(RAW)
    raw["code"] = raw["code"].astype(str).str.zfill(6)
    for c in ["公告日期", "除权除息日", "股权登记日", "红股上市日"]:
        raw[c] = pd.to_datetime(raw[c], errors="coerce").dt.strftime("%Y-%m-%d")
    for c in ["送股", "转增", "派息"]:
        raw[c] = pd.to_numeric(raw[c], errors="coerce")

    ts = pd.read_parquet(TS)
    for c in ["record_date", "ex_date", "ann_date"]:
        ts[c] = pd.to_datetime(ts[c], errors="coerce").dt.strftime("%Y-%m-%d")

    zero_rows, cash_rows, zero_unverified = [], [], []
    for r in miss.itertuples(index=False):
        code, ann, paid = r.code, r.公告日期, float(r.派息)
        if paid > 0:
            cash_rows.append((code, ann, paid))
            continue
        # 零派息：原始新浪需证明转增/送股 > 0；002354 原始接口临时 XML 失败时用 Tushare
        sub = raw[(raw["code"] == code) & (raw["公告日期"] == ann)]
        ok = False
        ev = {}
        if len(sub):
            x = sub.iloc[0]
            ev = {"raw_song": float(x["送股"] or 0), "raw_zhuan": float(x["转增"] or 0),
                  "raw_reg": x["股权登记日"], "raw_list": x["红股上市日"]}
            ok = (float(x["送股"] or 0) > 0) or (float(x["转增"] or 0) > 0)
        if not ok:
            tt = ts[(ts["ts_code"].str.startswith(code)) & (ts["div_proc"] == "实施")
                    & (ts["stk_co_rate"].fillna(0) > 0)]
            if len(tt):
                x = tt.iloc[0]
                ev = {"tushare_stk_co_rate": float(x["stk_co_rate"] or 0),
                      "tushare_ex_date": x["ex_date"]}
                ok = True
        if ok:
            zero_rows.append({"code": code, "ann_date": ann, "dividend": paid, "evidence": ev})
        else:
            zero_unverified.append({"code": code, "ann_date": ann})
    if zero_unverified:
        raise SystemExit(f"zero-pay non-transfer rows unresolved: {zero_unverified}")

    exceptions, unresolved_cash = [], []
    for code, ann, paid in cash_rows:
        tt = ts[(ts["ts_code"].str.startswith(code)) & (ts["div_proc"] == "实施")].copy()
        # 以原始新浪的股权登记日 / Tushare 记录日尽力匹配；只接受 ex_date 非空
        raw_sub = raw[(raw["code"] == code) & (raw["公告日期"] == ann)]
        reg = (raw_sub.iloc[0]["股权登记日"] if len(raw_sub) else None)
        match = tt[tt["ex_date"].notna()].copy()
        matched = None
        if len(match):
            m2 = match
            if reg:
                m2 = m2[m2["record_date"] == reg]
            if len(m2):
                matched = m2.iloc[0].to_dict()
        if matched is not None:
            unresolved_cash.append({"code": code, "ann_date": ann,
                                    "dividend": paid, "tushare_ex_date": matched["ex_date"]})
            continue
        # 证据：Tushare 同代码同派息/记录日行 ex_date 是否也空
        ts_same = tt
        if reg:
            ts_same = ts_same[ts_same["record_date"] == reg]
        ts_ex = [x for x in ts_same["ex_date"].dropna().unique().tolist()]
        reason = "source_missing_exdate_confirmed_independent"
        if not len(ts_same):
            reason = "source_missing_exdate_no_tushare_matching_record"
        exceptions.append({
            "code": code, "ann_date": ann, "dividend": paid,
            "reason": reason,
            "evidence": {
                "sina_raw_ex_date": None,
                "sina_raw_record_date": reg,
                "tushare_matching_rows": int(len(ts_same)),
                "tushare_ex_dates": ts_ex,
            },
        })

    out = {
        "as_of": "2026-12-27",
        "source_files": [str(DIV.relative_to(ROOT)), str(RAW.relative_to(ROOT)),
                         str(TS.relative_to(ROOT))],
        "cash_missing_exceptions": exceptions,
        "cash_missing_tushare_repairable": unresolved_cash,
        "non_cash_transfer_missing_exdate": {
            "count": len(zero_rows),
            "rows": zero_rows,
            "note": "派息=0，原始新浪/ Tushare 证实为转增/送股；非现金分红事件",
        },
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    LOG.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "cash_missing": len(cash_rows),
        "exceptions": len(exceptions),
        "cash_tushare_repairable": len(unresolved_cash),
        "zero_pay_transfers": len(zero_rows),
    }, ensure_ascii=False, indent=2))
    for e in exceptions:
        print(e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
