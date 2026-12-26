"""用同花顺财务摘要补东财接口拉不到的缺失财务文件（2026-12-26）。

init_financial._download_one（东财 stock_financial_analysis_indicator）对
25 只新/次新成分股（001257/301611/688xxx 等）返回空；改用
ak.stock_financial_abstract_ths 取 报告期/基本每股收益/每股净资产/
净资产收益率，按同一 _annualize_row 口径年化为
report_date/roe_annualized/eps_ttm/bvps。
"""
import json
import re
import sys
import time
from pathlib import Path

import akshare as ak
import pandas as pd

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from data.storage import save_financial  # noqa: E402
import init_financial as inf  # noqa: E402

OUT = ROOT / "logs" / "fill_missing_financial_ths_20261226.json"
FAILED = ['001221', '001248', '001257', '001280', '001386', '001399',
          '301536', '301606', '301611', '601112', '601136', '603092',
          '603119', '603175', '688347', '688411', '688433', '688548',
          '688563', '688582', '688627', '688629', '688692', '688708',
          '688783']


def _num(v):
    if v is None or v is False:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "").replace("%", "")
    if s in ("", "-", "--", "False", "None", "nan"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _pull(code):
    raw = ak.stock_financial_abstract_ths(symbol=code, indicator="按报告期")
    if raw is None or raw.empty or "报告期" not in raw.columns:
        return None
    rows = []
    for _, r in raw.iterrows():
        rd = pd.to_datetime(r.get("报告期"), errors="coerce")
        if pd.isna(rd) or rd < pd.Timestamp("2018-01-01"):
            continue
        eps = _num(r.get("基本每股收益"))
        bvps = _num(r.get("每股净资产"))
        roe = _num(r.get("净资产收益率"))
        if roe is None:
            roe = _num(r.get("净资产收益率-摊薄"))
        if eps is None or roe is None:
            continue
        rows.append({"report_date": rd, "roe_ytd": roe,
                     "eps_ytd": eps, "bvps": bvps})
    if not rows:
        return None
    df = pd.DataFrame(rows).sort_values("report_date").reset_index(drop=True)
    ann = df.apply(inf._annualize_row, axis=1)
    out = pd.concat([df[["report_date"]], ann], axis=1)
    return out.dropna(subset=["roe_annualized", "eps_ttm"]).reset_index(drop=True)


def main():
    ok, failed = [], []
    for c in FAILED:
        try:
            df = _pull(c)
            if df is not None and len(df):
                save_financial(c, df)
                ok.append(c)
                print(f"{c} OK {len(df)} rows", flush=True)
            else:
                failed.append(c)
                print(f"{c} FAIL empty", flush=True)
        except Exception as e:
            failed.append(c)
            print(f"{c} ERR {e}", flush=True)
        time.sleep(0.4)
    OUT.write_text(json.dumps({"ok": ok, "failed": failed}, ensure_ascii=False,
                              indent=2))
    print(f"done ok={len(ok)} failed={len(failed)} failed={failed}")


if __name__ == "__main__":
    main()
