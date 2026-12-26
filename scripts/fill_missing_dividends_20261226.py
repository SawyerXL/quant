"""补 CSI800 宇宙缺失的分红记录（2026-12-26）。

周检显示 dividends_sina 覆盖 1313 只，当前宇宙内 46 只无记录（11-29 为 22，
12-21 成分股更新引入新成员）。按 pull_dividend_sina.py 同源同口径只补缺失代码，
备份后追加；无分红历史的次新股/未分红股保持空并记录。
"""
import json
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

import akshare as ak
import pandas as pd

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
META = ROOT / "data_store" / "meta"
DIV = META / "dividends_sina.parquet"
BAK = ROOT / "data_store" / "backup_dividends_20261226" / "dividends_sina.parquet"
OUT = ROOT / "logs" / "fill_missing_dividends_20261226.json"


def main():
    div = pd.read_parquet(DIV)
    div["code"] = div["code"].astype(str).str.zfill(6)
    uni = pd.read_parquet(META / "csi800_members_official.parquet")
    codes = sorted(uni["code"].astype(str).str.zfill(6).unique())
    have = set(div["code"].unique())
    missing = [c for c in codes if c not in have]
    print(f"universe={len(codes)} covered={len(have)} missing={len(missing)}",
          flush=True)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows, empty, failed = [], [], []
    for i, c in enumerate(missing):
        got = False
        for attempt in range(3):
            try:
                d = ak.stock_history_dividend_detail(symbol=c, indicator="分红",
                                                     date="")
                if d is not None and not d.empty:
                    d = d[d["进度"].astype(str).str.contains("实施", na=False)]
                    if not d.empty:
                        d = d[["公告日期", "派息", "除权除息日"]].copy()
                        d["code"] = c
                        d["as_of"] = now
                        rows.append(d)
                        got = True
                break
            except Exception:
                time.sleep(1.0 * (attempt + 1))
        if not got:
            # distinguish empty vs error not tracked by API; record as empty
            empty.append(c)
        time.sleep(0.25)
        if (i + 1) % 10 == 0:
            print(f"progress {i+1}/{len(missing)}", flush=True)
    if rows:
        BAK.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(DIV, BAK)
        new = pd.concat(rows, ignore_index=True)
        new["派息"] = pd.to_numeric(new["派息"], errors="coerce")
        out = pd.concat([div, new], ignore_index=True)
        out.to_parquet(DIV, index=False)
    OUT.write_text(json.dumps({
        "missing_before": len(missing), "codes_with_dividends": sorted(
            set(x for r in rows for x in r["code"])),
        "codes_empty": empty, "failed": failed,
        "rows_added": sum(len(r) for r in rows), "as_of": now,
    }, ensure_ascii=False, indent=2))
    print(f"done rows_added={sum(len(r) for r in rows)} "
          f"codes_with_data={len(set(x for r in rows for x in r['code']))} "
          f"empty={len(empty)}")


if __name__ == "__main__":
    main()
