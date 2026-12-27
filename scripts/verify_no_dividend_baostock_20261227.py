#!/usr/bin/env python3
# coding: utf-8
"""独立源核验 CSI800 无分红记录成员（2026-12-27）。

周检 dividends_sina 覆盖 1338 只，宇宙内 21 只无记录；逐只查 baostock
query_dividend_data(2019-2026) 若均无分红记录 → 写入 verified_no_dividend，
供周检区分"无分红历史"与"数据缺失"。
产物：data_store/meta/verified_no_dividend.parquet
      logs/verify_no_dividend_20261227.json
"""
from __future__ import annotations

import json
from pathlib import Path

import baostock as bs
import pandas as pd

ROOT = Path(__file__).parent.parent
META = ROOT / "data_store" / "meta"
OUT = META / "verified_no_dividend.parquet"
LOG = ROOT / "logs" / "verify_no_dividend_20261227.json"
AS_OF = "2026-12-27"
YEARS = list(range(2019, 2027))


def bs_code(code: str) -> str:
    prefix = "sh" if code.startswith("6") else (
        "bj" if code[:1] in "489" else "sz")
    return f"{prefix}.{code}"


def count_dividend_rows(rows: list[list[str]]) -> int:
    return len(rows)


def main():
    div = pd.read_parquet(META / "dividends_sina.parquet")
    div["code"] = div["code"].astype(str).str.zfill(6)
    uni = pd.read_parquet(META / "csi800_members_official.parquet")
    codes = sorted(uni["code"].astype(str).str.zfill(6).unique())
    missing = [c for c in codes if c not in set(div["code"])]
    verified, has_div, failed = [], [], []
    if missing:
        lg = bs.login()
        if getattr(lg, "error_code", "0") != "0":
            raise SystemExit(f"baostock login failed: {lg.error_msg}")
        for c in missing:
            n = 0
            try:
                for y in YEARS:
                    rs = bs.query_dividend_data(code=bs_code(c), year=str(y),
                                                yearType="report")
                    rows = []
                    while getattr(rs, "error_code", "0") == "0" and rs.next():
                        rows.append(rs.get_row_data())
                    n += count_dividend_rows(rows)
            except Exception:
                failed.append(c)
                continue
            (has_div if n else verified).append((c, n))
        bs.logout()
    vdf = pd.DataFrame([{"code": c, "source": "baostock_query_dividend_data",
                         "years_checked": "2019-2026", "checked_at": AS_OF}
                        for c, _ in verified])
    if verified:
        META.mkdir(parents=True, exist_ok=True)
        vdf.to_parquet(OUT, index=False)
    LOG.write_text(json.dumps({
        "as_of": AS_OF, "missing_before": len(missing),
        "verified_no_dividend": [c for c, _ in verified],
        "has_dividend_in_baostock": has_div, "failed": failed,
    }, ensure_ascii=False, indent=2))
    print(f"missing={len(missing)} verified_no_dividend={len(verified)} "
          f"has_dividend={len(has_div)} failed={len(failed)}")


if __name__ == "__main__":
    main()
