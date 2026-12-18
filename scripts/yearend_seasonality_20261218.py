#!/usr/bin/env python3
# coding: utf-8
"""年底时段历史表现与影响因素（2026-12-18 预登记研究）。

预登记：logs/research_registration_yearend_seasonality_20261218.md
只读研究；不接策略、不下单。样本只用已完成年份（<=2025），2026 仅作当前背景。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import akshare as ak
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from data.storage import load_daily  # noqa: E402
import prediction_ledger_588000 as pl588  # noqa: E402

OUT_JSON = ROOT / "logs" / "yearend_seasonality_20261218.json"
OUT_MD = ROOT / "logs" / "yearend_seasonality_20261218.md"
AS_OF_DEFAULT = "2026-12-17"


def _load_local(code: str, as_of: str) -> pd.DataFrame:
    d = load_daily(code, "1990-01-01", as_of)
    if d is None or d.empty:
        return pd.DataFrame()
    d["date"] = pd.to_datetime(d["date"])
    d = d.sort_values("date").drop_duplicates("date").set_index("date")
    for c in ("open", "high", "low", "close", "volume"):
        if c in d.columns:
            d[c] = pd.to_numeric(d[c], errors="coerce")
    return d.dropna(subset=["close"])


def _stats(x: np.ndarray | list[float]) -> dict:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    n = len(x)
    if n == 0:
        return {"n": 0}
    mean = float(x.mean())
    std = float(x.std(ddof=1)) if n > 1 else float("nan")
    t = mean / (std / np.sqrt(n)) if n > 1 and std > 0 else None
    return {"n": n, "mean_pct": round(mean * 100, 2),
            "median_pct": round(float(np.median(x)) * 100, 2),
            "win_rate": round(float((x > 0).mean()) * 100, 1),
            "std_pct": round(std * 100, 2) if np.isfinite(std) else None,
            "t": round(float(t), 2) if t is not None else None,
            "mde80_pct": round(2.802 * std / np.sqrt(n) * 100, 2) if np.isfinite(std) else None,
            "min_pct": round(float(x.min()) * 100, 2),
            "max_pct": round(float(x.max()) * 100, 2)}


def _window_data(d: pd.DataFrame, years: list[int]) -> pd.DataFrame:
    """按年计算 YE10/YE5/DEC/NY5 与窗口前特征。"""
    idx = d.index
    rows = []
    for y in years:
        yd = idx[idx.year == y]
        if len(yd) < 10:
            continue
        last = yd[-1]
        last_pos = idx.get_loc(last)
        w10 = yd[-10:]
        p10 = idx.get_loc(w10[0])
        if p10 < 21:
            continue
        prev = p10 - 1
        c = d["close"]
        ye10 = float(c.iloc[last_pos] / c.iloc[prev] - 1)
        ye5 = float(c.iloc[last_pos] / c.iloc[idx.get_loc(yd[-5]) - 1] - 1)
        # 12月全月：12月最后一日 / 11月最后一日
        nov = idx[(idx.year == y) & (idx.month == 11)]
        dec = idx[(idx.year == y) & (idx.month == 12)]
        dec_r = float(c.loc[dec[-1]] / c.loc[nov[-1]] - 1) if len(nov) and len(dec) else np.nan
        # 次年前5个交易日
        ny = idx[idx.year == y + 1][:5]
        ny5 = float(c.loc[ny[-1]] / c.loc[last] - 1) if len(ny) >= 5 else np.nan
        # 窗口前特征（用 prev 及之前，严格不含窗口）
        hist = c.iloc[:prev + 1]
        ma200 = float(hist.tail(200).mean()) if len(hist) >= 200 else np.nan
        ma200_dist = float(hist.iloc[-1] / ma200 - 1) * 100 if np.isfinite(ma200) else np.nan
        ret = hist.pct_change().dropna()
        vol20 = float(ret.tail(20).std() * np.sqrt(252) * 100) if len(ret) >= 20 else np.nan
        pre20 = float(hist.iloc[-1] / hist.iloc[-21] - 1) * 100 if len(hist) >= 21 else np.nan
        vol = d["volume"] if "volume" in d.columns else pd.Series(index=idx, dtype=float)
        hvol = pd.to_numeric(vol.iloc[:prev + 1], errors="coerce")
        vol10 = hvol.tail(10).mean()
        vol20m = hvol.tail(20).mean()
        vratio = float(vol10 / vol20m) if np.isfinite(vol10) and np.isfinite(vol20m) and vol20m > 0 else np.nan
        rows.append({"year": int(y), "ye10": ye10, "ye5": ye5, "dec": dec_r, "ny5": ny5,
                     "ma200_dist": ma200_dist, "vol20": vol20, "pre20_ret": pre20,
                     "volume_ratio": vratio, "last_date": str(last.date())})
    return pd.DataFrame(rows)


def _rolling_baseline(d: pd.DataFrame, years: list[int], length: int) -> dict:
    idx = d.index
    mask = (idx.year >= min(years)) & (idx.year <= max(years))
    sub = d[mask]
    r = (sub["close"] / sub["close"].shift(length) - 1).dropna()
    return {"n_windows": int(len(r)), **_stats(r.to_numpy())}


def _study_index(d: pd.DataFrame, years: list[int], length: int = 10) -> dict:
    w = _window_data(d, years)
    out = {"n_years": int(len(w)), "years": [int(x) for x in w["year"]],
           "windows": {}}
    for col in ("ye10", "ye5", "dec", "ny5"):
        vals = w[col].dropna().to_numpy()
        out["windows"][col] = _stats(vals)
        if len(vals):
            out["windows"][col]["years"] = [int(y) for y in w.loc[w[col].notna(), "year"]]
    out["rolling_10d_all"] = _rolling_baseline(d, years, length)
    # IS/OOS（按 pre-registration: 2000-2012 vs 2013-2025）
    for name, lo, hi in (("is_2000_2012", 2000, 2012), ("oos_2013_2025", 2013, 2025),
                         ("modern_2005_2025", 2005, 2025), ("recent_2015_2025", 2015, 2025)):
        z = w[(w["year"] >= lo) & (w["year"] <= hi)]
        out[name] = {"n": int(len(z)), "ye10": _stats(z["ye10"].to_numpy()),
                     "ye5": _stats(z["ye5"].to_numpy()),
                     "ny5": _stats(z["ny5"].dropna().to_numpy()),
                     "dec": _stats(z["dec"].dropna().to_numpy())}
    out["yearly"] = w.to_dict(orient="records")
    return out, w


def _factor_analysis(w: pd.DataFrame, d: pd.DataFrame) -> dict:
    z = w.dropna(subset=["ye10"]).copy()
    out = {"n": int(len(z)), "correlations": {}}
    features = ["ma200_dist", "vol20", "pre20_ret", "volume_ratio"]
    for f in features:
        x = pd.to_numeric(z[f], errors="coerce")
        m = x.notna() & z["ye10"].notna()
        if m.sum() >= 3:
            out["correlations"][f] = {
                "n": int(m.sum()),
                "pearson": round(float(x[m].corr(z.loc[m, "ye10"])), 3),
                "spearman": round(float(x[m].corr(z.loc[m, "ye10"], method="spearman")), 3),
            }
    # MA200 状态分组
    out["by_ma200"] = {}
    for lab, mask in (("below", z["ma200_dist"] < 0), ("above", z["ma200_dist"] >= 0)):
        out["by_ma200"][lab] = _stats(z.loc[mask, "ye10"].to_numpy())
    # 成交活跃度分组（中位数）
    med = z["volume_ratio"].median()
    out["by_volume_ratio"] = {
        "high": _stats(z.loc[z["volume_ratio"] >= med, "ye10"].to_numpy()),
        "low": _stats(z.loc[z["volume_ratio"] < med, "ye10"].to_numpy()),
        "median_ratio": round(float(med), 3) if np.isfinite(med) else None,
    }
    # 标普500 12月同期（描述性同期相关，不是领先信号）
    try:
        sp = ak.index_us_stock_sina(symbol=".INX")
        sp["date"] = pd.to_datetime(sp["date"])
        sp = sp.sort_values("date").set_index("date")
        sp["close"] = pd.to_numeric(sp["close"], errors="coerce")
        sp_ye10 = []
        for y in z["year"].astype(int):
            yd = sp.index[sp.index.year == y]
            if len(yd) < 10:
                continue
            last = yd[-1]
            prior = sp.index[sp.index < yd[-10]]
            if len(prior) == 0:
                continue
            sp_ye10.append(float(sp.loc[last, "close"] / sp.loc[prior[-1], "close"] - 1))
        if len(sp_ye10) >= 3:
            n = min(len(sp_ye10), len(z))
            a = z["ye10"].to_numpy()[-n:]
            b = np.asarray(sp_ye10[-n:])
            out["spx_ye10_same_period"] = {
                "n": int(n), "pearson": round(float(np.corrcoef(a, b)[0, 1]), 3),
                "sh_ye10_mean_pct": round(float(a.mean()) * 100, 2),
                "spx_ye10_mean_pct": round(float(b.mean()) * 100, 2),
                "note": "同期相关，仅供背景；不代表美股领先A股收盘",
            }
    except Exception as e:
        out["spx_error"] = str(e)[:120]
    # Shibor 1W 年末流动性（2017+ 才有完整年份）
    try:
        sh = ak.macro_china_shibor_all()
        sh["date"] = pd.to_datetime(sh["日期"], errors="coerce")
        sh = sh.dropna(subset=["date"]).sort_values("date")
        sh["w1"] = pd.to_numeric(sh["1W-定价"], errors="coerce")
        spread = []
        for _, r in z.iterrows():
            y = int(r["year"])
            yd = sh[sh["date"].dt.year == y]
            if yd.empty:
                continue
            nov = yd[(yd["date"].dt.month == 12) & (yd["date"].dt.day <= 17)]
            late = yd[(yd["date"].dt.month == 12) & (yd["date"].dt.day >= 18)]
            if len(nov) < 5 or len(late) < 3:
                continue
            spread.append((y, float(late["w1"].mean() - nov["w1"].mean()) * 100))
        if len(spread) >= 4:
            sy = np.array([x[0] for x in spread])
            spx = np.array([x[1] for x in spread])
            ry = z[z["year"].isin(sy)].set_index("year").loc[sy, "ye10"].to_numpy()
            out["shibor_1w_late_minus_early_dec_bp"] = {
                "n": int(len(spread)), "years": [int(x) for x in sy],
                "mean_spread_bp": round(float(spx.mean()), 2),
                "pearson": round(float(np.corrcoef(ry, spx)[0, 1]), 3),
                "note": "1W Shibor 12月18日后均值-12月17日前均值(bp)；样本少，仅描述",
            }
    except Exception as e:
        out["shibor_error"] = str(e)[:120]
    return out


def _etf_summary(as_of: str) -> dict:
    out = {}
    for code in ("588000", "159530", "588170"):
        try:
            d = pl588._ohlc(code)
            years = sorted({x.year for x in d.index})
            # 只用已完成年份（当年未结束不纳入）
            end_year = 2025
            ys = [y for y in years if y <= end_year]
            w = _window_data(d, ys)
            out[code] = {
                "name": pl588.TARGET_INFO[code]["name"],
                "n_years": int(len(w)),
                "years": [int(x) for x in w["year"]],
                "ye10_mean_pct": round(float(w["ye10"].mean() * 100), 2) if len(w) else None,
                "ye10_win_rate": round(float((w["ye10"] > 0).mean() * 100), 1) if len(w) else None,
                "ye10_values_pct": [round(float(x) * 100, 2) for x in w["ye10"]],
                "ye5_values_pct": [round(float(x) * 100, 2) for x in w["ye5"]],
                "note": "样本不足，仅描述性，不做季节性推断",
            }
        except Exception as e:
            out[code] = {"error": str(e)[:120]}
    return out


def _range_stats(d: pd.DataFrame, max_year: int = 2025) -> dict:
    """年末10日日均振幅 vs 同年其余交易日振幅（做T关注）。"""
    if "high" not in d.columns or "low" not in d.columns:
        return {"n_years": 0}
    x = d[["high", "low"]].copy()
    x = pd.to_numeric(x["high"], errors="coerce"), pd.to_numeric(x["low"], errors="coerce")
    hi, lo = x
    rng = (hi / lo - 1).replace([np.inf, -np.inf], np.nan)
    ye, rest = [], []
    for y in sorted(set(d.index.year)):
        if y > max_year:
            continue
        mask = rng.index.year == y
        z = rng[mask].dropna()
        if len(z) < 30:
            continue
        ye.append(float(z.tail(10).mean()))
        rest.append(float(z.iloc[:-10].mean()))
    if not ye:
        return {"n_years": 0}
    return {"n_years": len(ye),
            "ye10_mean_range_pct": round(float(np.mean(ye)) * 100, 2),
            "rest_year_mean_range_pct": round(float(np.mean(rest)) * 100, 2),
            "ratio": round(float(np.mean(ye) / np.mean(rest)), 3)}


def _current_context(as_of: str) -> dict:
    d = _load_local("SH000001", as_of)
    if d.empty:
        return {}
    c = d["close"]
    ma200 = c.rolling(200).mean()
    r = c.pct_change()
    last = c.index[-1]
    # 12-18 起剩余交易日数（用本地日历）
    try:
        from data.storage import load_meta
        cal = load_meta("trade_calendar")
        ds = sorted(pd.to_datetime(cal["trade_date"]).dt.strftime("%Y-%m-%d").unique())
        rem = [x for x in ds if x >= "2026-12-18" and x <= "2026-12-31"]
        rem_n = len(rem)
    except Exception:
        rem_n = None
    vol = pd.to_numeric(d["volume"], errors="coerce")
    out = {
        "as_of_bar": str(last.date()),
        "sh_close": round(float(c.iloc[-1]), 2),
        "ma200_dist_pct": round(float(c.iloc[-1] / ma200.iloc[-1] - 1) * 100, 2),
        "vol20_ann_pct": round(float(r.tail(20).std() * np.sqrt(252) * 100), 2),
        "pre20_ret_pct": round(float(c.iloc[-1] / c.iloc[-21] - 1) * 100, 2),
        "volume_ratio_10_20": round(float(vol.tail(10).mean() / vol.tail(20).mean()), 3)
        if vol.tail(20).mean() > 0 else None,
        "remaining_trade_days_1218_1231": rem_n,
    }
    try:
        cal = load_meta("trade_calendar")
        ds = sorted(pd.to_datetime(cal["trade_date"]).dt.strftime("%Y-%m-%d").unique())
        prev_year_end = "2025-12-31"
        ytd = c[c.index <= pd.Timestamp(as_of)]
        out["ytd_2026_pct"] = round(float(ytd.loc[last] / c.loc[prev_year_end] - 1) * 100, 2) if prev_year_end in c.index else None
    except Exception:
        pass
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default=AS_OF_DEFAULT)
    ap.add_argument("--out", default=str(OUT_JSON))
    ap.add_argument("--md", default=str(OUT_MD))
    a = ap.parse_args()
    years = list(range(1991, 2026))
    res = {"as_of": a.as_of, "sample_years": [1991, 2025],
           "registration": "logs/research_registration_yearend_seasonality_20261218.md",
           "indices": {}, "etfs": _etf_summary(a.as_of),
           "range": {}, "current_context": _current_context(a.as_of)}
    _sh = _load_local("SH000001", a.as_of)
    if len(_sh):
        res["range"]["SH000001"] = _range_stats(_sh)
    for code in ("588000", "159530", "588170"):
        try:
            res["range"][code] = _range_stats(pl588._ohlc(code))
        except Exception as e:
            res["range"][code] = {"error": str(e)[:100]}
    ws = {}
    for code, label in (("SH000001", "上证指数"), ("SH000906", "中证800"),
                        ("SH000688", "科创50")):
        d = _load_local(code, a.as_of)
        if d.empty:
            res["indices"][code] = {"error": "no data"}
            continue
        ys = [y for y in years if y >= int(d.index.min().year)]
        # 1991-2025 for SH; others start when data starts
        st, w = _study_index(d, ys)
        st["name"] = label
        st["data_range"] = [str(d.index.min().date()), str(d.index.max().date())]
        res["indices"][code] = st
        ws[code] = w
    if "SH000001" in ws:
        res["factors_sh"] = _factor_analysis(ws["SH000001"], _load_local("SH000001", a.as_of))
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n",
                           encoding="utf-8")
    # Markdown
    lines = ["# 年底时段历史表现与影响因素（2026-12-18）", "",
             f"- 预登记：`{res['registration']}`；as_of={a.as_of}",
             f"- 样本：已完成年份 1991-2025（2026 仅作当前背景）；当前上证状态：{res['current_context']}", ""]
    for code, st in res["indices"].items():
        if not st.get("n_years"):
            continue
        lines += [f"## {code} {st.get('name','')}（n={st['n_years']}，{st['data_range'][0]}~{st['data_range'][1]}）", "",
                  "| 窗口 | n | 均值% | 中位% | 胜率% | t | MDE80% | min/max% |",
                  "|---|---:|---:|---:|---:|---:|---:|---|"]
        for w in ("ye10", "ye5", "dec", "ny5"):
            x = st["windows"][w]
            if not x.get("n"):
                continue
            lines.append(f"| {w} | {x['n']} | {x['mean_pct']} | {x['median_pct']} | {x['win_rate']} | "
                         f"{x['t']} | {x['mde80_pct']} | {x['min_pct']}/{x['max_pct']} |")
        rb = st["rolling_10d_all"]
        lines += [f"- 同年份全样本滚动10日基准：n={rb.get('n_windows')}，均值 {rb.get('mean_pct')}%，"
                  f"胜率 {rb.get('win_rate')}%，MDE80 {rb.get('mde80_pct')}%",
                  f"- IS 2000-2012 YE10：{st.get('is_2000_2012',{}).get('ye10')}",
                  f"- OOS 2013-2025 YE10：{st.get('oos_2013_2025',{}).get('ye10')}",
                  f"- 现代 2005-2025 YE10：{st.get('modern_2005_2025',{}).get('ye10')}",
                  f"- 近十年 2015-2025 YE10：{st.get('recent_2015_2025',{}).get('ye10')}", ""]
    f = res.get("factors_sh", {})
    lines += ["## 影响因素（SH000001）", "",
              f"- 与 YE10 收益相关：{json.dumps(f.get('correlations',{}), ensure_ascii=False)}",
              f"- MA200 位置分组：{json.dumps(f.get('by_ma200',{}), ensure_ascii=False)}",
              f"- 量能分组：{json.dumps(f.get('by_volume_ratio',{}), ensure_ascii=False)}",
              f"- 标普同期：{json.dumps(f.get('spx_ye10_same_period',{}), ensure_ascii=False)}",
              f"- Shibor 1W：{json.dumps(f.get('shibor_1w_late_minus_early_dec_bp',{}), ensure_ascii=False)}", ""]
    lines += ["## ETF 专项（描述性）", ""]
    for code, x in res["etfs"].items():
        lines.append(f"- {code} {x.get('name','')}：n_years={x.get('n_years',0)}，"
                     f"YE10均值={x.get('ye10_mean_pct')}%，值={x.get('ye10_values_pct')}；{x.get('note','')}")
    lines += ["", "## 年末振幅（做T参考，描述性）", "",
              f"{json.dumps(res.get('range',{}), ensure_ascii=False)}"]
    lines += ["", "> 只读研究，不接策略、不下单；样本小/年度窗口独立性有限，结论须按 t/MDE/OOS 解读。", ""]
    Path(a.md).write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"out": a.out, "md": a.md, "current": res["current_context"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
