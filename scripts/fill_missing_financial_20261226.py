"""补 CSI800 宇宙缺失的个股财务文件（2026-12-26）。

背景: 12-21 成分股更新后周检显示宇宙内缺财务 89 只（11-29 为 60）。
口径沿用 scripts/init_financial.py（东财 stock_financial_analysis_indicator，
report_date/roe_annualized/eps_ttm/bvps），只补缺失文件、不覆盖已有。
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import pandas as pd  # noqa: E402
from data.storage import save_financial  # noqa: E402
import init_financial as inf  # noqa: E402

OUT = ROOT / "logs" / "fill_missing_financial_20261226.json"


def main():
    uni = pd.read_parquet(ROOT / "data_store/meta/csi800_members_official.parquet")
    codes = sorted(uni["code"].astype(str).str.zfill(6).unique())
    existing = {p.stem[:6] for p in (ROOT / "data_store/financial").glob("*.parquet")}
    todo = [c for c in codes if c not in existing]
    print(f"universe={len(codes)} existing={len(existing)} todo={len(todo)}", flush=True)
    ok, failed = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = {pool.submit(inf._download_one, c): c for c in todo}
        for i, fut in enumerate(as_completed(futs)):
            code = futs[fut]
            try:
                c, df = fut.result()
                if df is not None and len(df):
                    save_financial(c, df)
                    ok.append(c)
                else:
                    failed.append(c)
            except Exception:
                failed.append(code)
            if (i + 1) % 20 == 0:
                print(f"progress {i+1}/{len(todo)} ok={len(ok)} fail={len(failed)}",
                      flush=True)
    OUT.write_text(json.dumps({"ok": ok, "failed": failed}, ensure_ascii=False,
                              indent=2))
    print(f"done ok={len(ok)} failed={len(failed)} failed_list={failed}")


if __name__ == "__main__":
    main()
