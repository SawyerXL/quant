#!/usr/bin/env python3
# coding: utf-8
"""达瓦斯箱体突破日线版回测（H20261227_box_breakout, N=121）。

预注册：docs/research_registration_box_breakout_20261227.json/.md
规则（出数前锁定，不调参）：
- 宇宙：CSI800 PIT 月度成员（csi800_pit_weights，最新快照<=T），剔除当前ST、
  上市不足60个交易日（按可用日线bar数）、T+1开盘涨停/停牌；
- 箱体：前20交易日的 high 最大值=上沿、low 最小值=下沿；
- 信号 T 收盘：close_T > 上沿 且 volume_T >= 1.5×前20日均量；
- 入场：T+1 开盘；主口径 T+1 开盘→T+20 收盘；单边20bp，另压30bp/边；
- 主口径不加大盘MA200过滤；benchmark=同一信号日 CSI800 PIT 等权（T+1开盘→T+20收盘），
  另做同规模(指数权重)/同20日动量/同20日均成交额五分位匹配基准；
- IS 2019-01-02~2022-12-31；OOS 2023-01-02~2026-10-30 只用一次。
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DAILY_DIR = ROOT / "data_store" / "daily"
WEIGHTS = ROOT / "data_store" / "meta" / "csi800_pit_weights.parquet"
STOCK_INFO = ROOT / "data_store" / "meta" / "stock_info_full.parquet"
INDEX = ROOT / "data_store" / "meta" / "csi800_index.parquet"
CALENDAR = ROOT / "data_store" / "meta" / "trade_calendar.parquet"

CAL_START = "2018-01-02"
SIGNAL_START = "2019-01-02"
IS_END = "2022-12-31"
OOS_START = "2023-01-02"
OOS_END = "2026-10-30"
DATA_END = "2026-12-25"

LOOKBACK = 20
VOL_MULT = 1.5
HORIZON = 20
COST_SIDE = 0.0020
COST_STRESS_SIDE = 0.0030
MIN_BARS = 60
MIN_MATCH = 5


def _calendar() -> list[str]:
    idx = pd.read_parquet(INDEX, columns=["date"])
    idx_d = pd.to_datetime(idx["date"]).dt.strftime("%Y-%m-%d")
    cal = pd.read_parquet(CALENDAR)
    ccol = "trade_date" if "trade_date" in cal.columns else cal.columns[0]
    cal_d = pd.to_datetime(cal[ccol]).dt.strftime("%Y-%m-%d")
    dates = sorted(set(idx_d[(idx_d >= CAL_START) & (idx_d <= DATA_END)])
                   | set(cal_d[(cal_d >= CAL_START) & (cal_d <= DATA_END)]))
    return dates


def _load_daily(code: str, cols: list[str]) -> pd.DataFrame:
    parts = []
    for y in range(2018, 2027):
        p = DAILY_DIR / str(y) / f"{code}.parquet"
        if not p.exists():
            continue
        try:
            d = pd.read_parquet(p)
        except Exception:
            continue
        keep = [c for c in cols if c in d.columns]
        if "date" not in keep:
            continue
        parts.append(d[keep])
    if not parts:
        return pd.DataFrame()
    d = pd.concat(parts, ignore_index=True)
    d["date"] = pd.to_datetime(d["date"]).dt.strftime("%Y-%m-%d")
    d = d[(d["date"] >= CAL_START) & (d["date"] <= DATA_END)]
    d = d.drop_duplicates("date", keep="last").sort_values("date")
    for c in cols:
        if c in d.columns and c != "date":
            d[c] = pd.to_numeric(d[c], errors="coerce")
    return d


def _band_matrix(codes: list[str], cal: list[str]) -> np.ndarray:
    """涨跌停幅度矩阵；创业板2020-08-24前10%之后20%。"""
    dates = np.array(cal)
    b = np.full((len(cal), len(codes)), 0.10, dtype=np.float64)
    chi_next = dates >= "2020-08-24"
    for j, c in enumerate(codes):
        if c.startswith(("688", "689")):
            b[:, j] = 0.20
        elif c.startswith(("300", "301")):
            b[:, j] = np.where(chi_next, 0.20, 0.10)
        elif c.startswith(("8", "4", "920")):
            b[:, j] = 0.30
    return b


def build_matrices() -> tuple[list[str], list[str], dict]:
    cal = _calendar()
    cal_map = {d: i for i, d in enumerate(cal)}
    w = pd.read_parquet(WEIGHTS)
    w["code"] = w["code"].astype(str).str.zfill(6)
    w["trade_date"] = pd.to_datetime(w["trade_date"]).dt.strftime("%Y-%m-%d")
    codes = sorted(w["code"].unique())
    nd, nc = len(cal), len(codes)
    cidx = {c: j for j, c in enumerate(codes)}

    info = pd.read_parquet(STOCK_INFO)
    info["code"] = info["code"].astype(str).str.zfill(6)
    st = set(info.loc[info["is_st"].astype(bool), "code"])

    # PIT membership + weight matrix
    snaps = sorted(w["trade_date"].unique())
    member = np.zeros((nd, nc), dtype=bool)
    weight = np.full((nd, nc), np.nan, dtype=np.float64)
    snap_di = []
    for s in snaps:
        pos = np.searchsorted(cal, s)
        if pos < nd:
            snap_di.append((pos, s))
    for k, (pos, s) in enumerate(snap_di):
        nxt = snap_di[k + 1][0] if k + 1 < len(snap_di) else nd
        g = w[w["trade_date"] == s]
        for r in g.itertuples(index=False):
            j = cidx.get(r.code)
            if j is None:
                continue
            member[pos:nxt, j] = True
            weight[pos:nxt, j] = float(r.weight)

    open_m = np.full((nd, nc), np.nan, dtype=np.float64)
    close_m = np.full((nd, nc), np.nan, dtype=np.float64)
    mom_m = np.full((nd, nc), np.nan, dtype=np.float64)
    amt_m = np.full((nd, nc), np.nan, dtype=np.float64)
    sig_m = np.zeros((nd, nc), dtype=bool)
    box_hi_m = np.full((nd, nc), np.nan, dtype=np.float64)
    box_lo_m = np.full((nd, nc), np.nan, dtype=np.float64)

    for j, code in enumerate(codes):
        d = _load_daily(code, ["date", "open", "high", "low", "close", "volume", "amount"])
        if len(d) < 80:
            continue
        d = d[d["date"].isin(cal_map)]
        pos = d["date"].map(cal_map).to_numpy()
        def series(name: str) -> pd.Series:
            s = pd.Series(np.nan, index=np.arange(nd), dtype=np.float64)
            if name in d.columns:
                s.iloc[pos] = d[name].to_numpy(dtype=float)
            return s
        op = series("open")
        hi = series("high")
        lo = series("low")
        cl = series("close")
        vol = series("volume")
        amt = series("amount")
        open_m[:, j] = op.to_numpy()
        close_m[:, j] = cl.to_numpy()
        mom_m[:, j] = (cl / cl.shift(LOOKBACK) - 1.0).to_numpy()
        amt_m[:, j] = amt.rolling(LOOKBACK, min_periods=LOOKBACK).mean().to_numpy()
        box_hi = hi.rolling(LOOKBACK, min_periods=LOOKBACK).max().shift(1)
        box_lo = lo.rolling(LOOKBACK, min_periods=LOOKBACK).min().shift(1)
        vol_avg = vol.rolling(LOOKBACK, min_periods=LOOKBACK).mean().shift(1)
        nbar = cl.notna().cumsum()
        sig = ((cl > box_hi) & (vol >= VOL_MULT * vol_avg)
               & (nbar >= MIN_BARS) & cl.notna()
               & box_hi.notna() & vol_avg.notna())
        sig_m[:, j] = sig.fillna(False).to_numpy(dtype=bool)
        box_hi_m[:, j] = box_hi.to_numpy()
        box_lo_m[:, j] = box_lo.to_numpy()

    # T+1 entry open / T+20 exit close aligned on signal day T
    entry_open = np.full((nd, nc), np.nan, dtype=np.float64)
    exit_close = np.full((nd, nc), np.nan, dtype=np.float64)
    entry_open[:-1, :] = open_m[1:, :]
    exit_close[:-HORIZON, :] = close_m[HORIZON:, :]
    prev_close = close_m
    band = _band_matrix(codes, cal)
    limit_up_px = np.round(prev_close * (1.0 + band), 2)
    entry_limit_up = entry_open >= (limit_up_px - 1e-9)
    fwd = exit_close / entry_open - 1.0
    fwd[~np.isfinite(fwd)] = np.nan

    return cal, codes, {
        "member": member, "weight": weight, "open": open_m, "close": close_m,
        "mom": mom_m, "amt": amt_m, "sig": sig_m, "box_hi": box_hi_m,
        "box_lo": box_lo_m, "entry_open": entry_open, "exit_close": exit_close,
        "entry_limit_up": entry_limit_up, "fwd": fwd, "st": st,
        "codes": codes, "cal": cal,
    }


def _quintile(x: np.ndarray) -> np.ndarray:
    s = pd.Series(x)
    if s.notna().sum() < 5:
        return np.zeros(len(x), dtype=int)
    r = s.rank(method="average")
    try:
        q = pd.qcut(r, 5, labels=False, duplicates="drop")
    except Exception:
        q = pd.Series(np.zeros(len(x), dtype=int))
    return q.fillna(0).astype(int).to_numpy()


def _summ(ev: pd.DataFrame, col: str, bench_col: str | None = None) -> dict:
    if ev.empty:
        return {"n": 0, "n_days": 0}
    x = ev.dropna(subset=[col])
    if x.empty:
        return {"n": 0, "n_days": 0}
    daily = x.groupby("signal_date")[col].mean()
    nd = len(daily)
    mean_ev = float(x[col].mean())
    mean_day = float(daily.mean())
    se = float(daily.std(ddof=1) / math.sqrt(nd)) if nd > 1 else float("nan")
    t = float(mean_day / se) if nd > 1 and se > 0 else None
    out = {
        "n": int(len(x)), "n_days": int(nd),
        "mean_event": mean_ev, "mean_day": mean_day,
        "median_event": float(x[col].median()),
        "win_rate": float((x[col] > 0).mean()),
        "se_day": se, "t_day": t,
        "mde80": float(2.802 * se) if np.isfinite(se) else None,
    }
    if bench_col is not None and bench_col in x.columns:
        ex = x[col] - x[bench_col]
        # note: callers pass already-net excess column; this helper not used for that
        out["bench_mean"] = float(x[bench_col].mean())
    return out


def _excess_summary(ev: pd.DataFrame, excess_col: str) -> dict:
    if ev.empty:
        return {"n": 0, "n_days": 0}
    x = ev.dropna(subset=[excess_col])
    if x.empty:
        return {"n": 0, "n_days": 0}
    daily = x.groupby("signal_date")[excess_col].mean()
    nd = len(daily)
    mean_ev = float(x[excess_col].mean())
    mean_day = float(daily.mean())
    se = float(daily.std(ddof=1) / math.sqrt(nd)) if nd > 1 else float("nan")
    t = float(mean_day / se) if nd > 1 and se > 0 else None
    return {
        "n": int(len(x)), "n_days": int(nd),
        "mean_event": mean_ev, "mean_day": mean_day,
        "median_event": float(x[excess_col].median()),
        "win_rate": float((x[excess_col] > 0).mean()),
        "se_day": se, "t_day": t,
        "mde80": float(2.802 * se) if np.isfinite(se) else None,
    }


def run(write_events: bool = True) -> dict:
    cal, codes, M = build_matrices()
    cal_map = {d: i for i, d in enumerate(cal)}
    nd, nc = len(cal), len(codes)
    st_mask = np.array([c in M["st"] for c in codes], dtype=bool)
    member = M["member"] & (~st_mask)[None, :]
    sig = M["sig"]
    fwd = M["fwd"]
    entry_open = M["entry_open"]
    exit_close = M["exit_close"]
    limit_up = M["entry_limit_up"]
    mom = M["mom"]
    amt = M["amt"]
    weight = M["weight"]

    # 信号日候选（T收盘信号，T属于 [SIGNAL_START, OOS_END]）
    signal_rows = []
    skip_global = {"missing_entry": 0, "entry_limit_up": 0, "missing_exit": 0}
    signal_count = 0
    for di, d in enumerate(cal):
        if d < SIGNAL_START or d > OOS_END:
            continue
        js = np.where(sig[di] & member[di])[0]
        for j in js:
            signal_count += 1
            if not np.isfinite(entry_open[di, j]) or entry_open[di, j] <= 0:
                skip_global["missing_entry"] += 1
                continue
            if bool(limit_up[di, j]):
                skip_global["entry_limit_up"] += 1
                continue
            if not np.isfinite(fwd[di, j]) or not np.isfinite(exit_close[di, j]):
                skip_global["missing_exit"] += 1
                continue
            signal_rows.append((di, j, d))
    print(f"universe={nc} signal_events={signal_count} effective={len(signal_rows)} skipped={skip_global}",
          file=sys.stderr)

    # 基准：每日 CSI800 PIT 等权（所有成员 valid fwd）
    bench_ew_by_di: dict[int, float] = {}
    bench_ew_exec_by_di: dict[int, float] = {}
    eligible_by_di: dict[int, dict] = {}
    for di, d in enumerate(cal):
        if d < SIGNAL_START or d > OOS_END:
            continue
        m = member[di] & np.isfinite(fwd[di])
        if m.any():
            bench_ew_by_di[di] = float(np.nanmean(fwd[di, m]))
        me = m & (~limit_up[di]) & np.isfinite(entry_open[di])
        if me.any():
            bench_ew_exec_by_di[di] = float(np.nanmean(fwd[di, me]))

    # 事件与匹配基准
    events = []
    # 只对有事件的日期做匹配，避免重复计算
    sig_by_di: dict[int, list[tuple[int, int]]] = {}
    for di, j, d in signal_rows:
        sig_by_di.setdefault(di, []).append((j, d))

    for di, d in enumerate(cal):
        if di not in sig_by_di:
            continue
        # controls: 成员、非ST、非信号、特征/入场/出场有效、T+1开盘非涨停
        m = (member[di] & (~sig[di]) & np.isfinite(mom[di]) & np.isfinite(amt[di])
             & np.isfinite(weight[di]) & np.isfinite(fwd[di])
             & np.isfinite(entry_open[di]) & (~limit_up[di]))
        cjs = np.where(m)[0]
        events_today = sig_by_di[di]
        ejs = np.array([j for j, _ in events_today], dtype=int)
        if len(cjs) == 0:
            for j, _ in events_today:
                events.append({"signal_date": d, "code": codes[j],
                               "entry_date": cal[di + 1] if di + 1 < nd else None,
                               "exit_date": cal[di + HORIZON] if di + HORIZON < nd else None,
                               "fwd20": float(fwd[di, j]),
                               "bench_ew": float(bench_ew_by_di.get(di, np.nan)),
                               "matched": np.nan, "match_level": "none", "n_controls": 0})
            continue
        # features combined for quantile edges (controls + today's events)
        allj = np.concatenate([cjs, ejs])
        qs = _quintile(weight[di, allj])
        qm = _quintile(mom[di, allj])
        qa = _quintile(amt[di, allj])
        cq_s, cq_m, cq_a = qs[:len(cjs)], qm[:len(cjs)], qa[:len(cjs)]
        eq_s, eq_m, eq_a = qs[len(cjs):], qm[len(cjs):], qa[len(cjs):]
        cfwd = fwd[di, cjs]

        # group cells
        def cell_mean(mask: np.ndarray):
            return float(np.mean(cfwd[mask])) if mask.any() else np.nan, int(mask.sum())
        for k, (j, _) in enumerate(events_today):
            s0, m0, a0 = eq_s[k], eq_m[k], eq_a[k]
            sel = (cq_s == s0) & (cq_m == m0) & (cq_a == a0)
            level = "exact"
            ret, cnt = cell_mean(sel)
            if cnt < MIN_MATCH:
                sel = (cq_s == s0) & (cq_a == a0)
                level, (ret, cnt) = "size_amt", cell_mean(sel)
            if cnt < MIN_MATCH:
                sel = (cq_s == s0)
                level, (ret, cnt) = "size", cell_mean(sel)
            if cnt < MIN_MATCH:
                level, ret, cnt = "all", float(np.mean(cfwd)), len(cjs)
            events.append({
                "signal_date": d, "code": codes[j],
                "entry_date": cal[di + 1] if di + 1 < nd else None,
                "exit_date": cal[di + HORIZON] if di + HORIZON < nd else None,
                "fwd20": float(fwd[di, j]),
                "weight": float(weight[di, j]),
                "mom20": float(mom[di, j]),
                "amt20": float(amt[di, j]),
                "bench_ew": float(bench_ew_by_di.get(di, np.nan)),
                "bench_ew_exec": float(bench_ew_exec_by_di.get(di, np.nan)),
                "matched": ret, "match_level": level, "n_controls": int(cnt),
                "box_high": float(M["box_hi"][di, j]),
                "box_low": float(M["box_lo"][di, j]),
            })

    ev = pd.DataFrame(events)
    if len(ev):
        ev["signal_date"] = ev["signal_date"].astype(str)
        ev["entry_date"] = ev["entry_date"].astype(str)
        ev["exit_date"] = ev["exit_date"].astype(str)
        ev["gross"] = ev["fwd20"]
        ev["net20"] = ev["gross"] - 2 * COST_SIDE
        ev["net30"] = ev["gross"] - 2 * COST_STRESS_SIDE
        ev["ex_ew"] = ev["net20"] - ev["bench_ew"]
        ev["ex_matched"] = ev["net20"] - ev["matched"]
        ev["ex_ew_gross"] = ev["gross"] - ev["bench_ew"]
        ev["ex_matched_gross"] = ev["gross"] - ev["matched"]
        ev["year"] = ev["signal_date"].str[:4]

    if len(ev):
        ev["net30_ew"] = ev["net30"] - ev["bench_ew"]
        ev["net30_matched"] = ev["net30"] - ev["matched"]

    def period(evt: pd.DataFrame) -> dict:
        if evt.empty:
            return {"n": 0, "n_days": 0}
        return {
            "gross": _excess_summary(evt, "gross"),
            "net20_ew": _excess_summary(evt, "ex_ew"),
            "net30_ew": _excess_summary(evt, "net30_ew"),
            "net20_matched": _excess_summary(evt, "ex_matched"),
            "net30_matched": _excess_summary(evt, "net30_matched"),
            "gross_ew": _excess_summary(evt, "ex_ew_gross"),
            "gross_matched": _excess_summary(evt, "ex_matched_gross"),
        }

    if len(ev):
        is_m = ev["signal_date"] <= IS_END
        oos_m = ev["signal_date"] >= OOS_START
        out = {
            "hypothesis_id": "H20261227_box_breakout",
            "multiple_testing_n": 121,
            "data_as_of": DATA_END,
            "universe": "CSI800 PIT (monthly csi800_pit_weights); current ST excluded; <60 bars excluded",
            "locked_params": {"lookback": LOOKBACK, "vol_mult": VOL_MULT,
                              "horizon": HORIZON, "cost_side": COST_SIDE,
                              "cost_stress_side": COST_STRESS_SIDE},
            "counts": {
                "universe_codes": nc, "signal_events": int(signal_count),
                "effective_events": len(ev),
                "skipped_total": skip_global,
                "skipped_by_reason_pct": {
                    k: (round(v / signal_count * 100, 3) if signal_count else None)
                    for k, v in skip_global.items()},
                "match_level": ev["match_level"].value_counts().to_dict(),
            },
            "all": period(ev),
            "is": period(ev[is_m]),
            "oos": period(ev[oos_m]),
            "yearly_gross_mean": {
                str(y): float(ev.loc[ev["year"] == str(y), "gross"].mean())
                for y in range(2019, 2027) if (ev["year"] == str(y)).any()
            },
            "yearly_count": {str(y): int((ev["year"] == str(y)).sum())
                             for y in range(2019, 2027) if (ev["year"] == str(y)).any()},
        }
        # 判据（按预注册）
        o = out["oos"]
        eff_oos = int((ev["signal_date"] >= OOS_START).sum())
        oos_days = o["net20_ew"]["n_days"] if eff_oos else 0
        mde_actual = o["net20_ew"].get("mde80") if eff_oos else None
        mde_gate = max(0.0050, mde_actual) if mde_actual is not None else 0.0050
        out["criteria_eval"] = {
            "oos_effective_events_ge_500": bool(eff_oos >= 500),
            "oos_days_ge_200": bool(oos_days >= 200),
            "oos_net_ew_event_mean_pos": bool(o["net20_ew"]["mean_event"] > 0) if eff_oos else False,
            "oos_net_ew_day_t_ge_2": bool((o["net20_ew"]["t_day"] or -99) >= 2.0) if eff_oos else False,
            "oos_net_ew_above_mde": bool(o["net20_ew"]["mean_event"] >= mde_gate) if eff_oos else False,
            "oos_cost30_ew_mean_pos": bool(o["net30_ew"]["mean_event"] > 0) if eff_oos else False,
            "oos_matched_excess_pos": bool(o["net20_matched"]["mean_event"] > 0) if eff_oos else False,
            "oos_matched_t_ge_1": bool((o["net20_matched"]["t_day"] or -99) >= 1.0) if eff_oos else False,
            "mde_gate": mde_gate,
            "mde_actual": mde_actual,
        }
        out["verdict_suggested"] = (
            "PASS" if all([
                out["criteria_eval"]["oos_effective_events_ge_500"],
                out["criteria_eval"]["oos_days_ge_200"],
                out["criteria_eval"]["oos_net_ew_event_mean_pos"],
                out["criteria_eval"]["oos_net_ew_day_t_ge_2"],
                out["criteria_eval"]["oos_net_ew_above_mde"],
                out["criteria_eval"]["oos_cost30_ew_mean_pos"],
                out["criteria_eval"]["oos_matched_excess_pos"],
                out["criteria_eval"]["oos_matched_t_ge_1"],
            ]) else "FAIL"
        )
        if write_events:
            outdir = ROOT / "reports" / "research"
            outdir.mkdir(parents=True, exist_ok=True)
            ev.to_parquet(outdir / "box_breakout_20261227_events.parquet", index=False)
    else:
        out = {"hypothesis_id": "H20261227_box_breakout", "multiple_testing_n": 121,
               "counts": {"universe_codes": nc, "signal_events": int(signal_count),
                          "effective_events": 0, "skipped_total": skip_global},
               "verdict_suggested": "UNDERPOWERED"}
    return out


def main() -> int:
    res = run()
    outp = ROOT / "reports" / "research" / "box_breakout_20261227_result.json"
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
