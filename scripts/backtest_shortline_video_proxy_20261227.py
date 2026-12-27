#!/usr/bin/env python3
"""头条短线打法日线代理回测（H20261227_shortline_video_proxy, N=122）。

规则（出数前锁定，见 docs/research_registration_shortline_video_proxy_20261227.json）：
- 信号 T 收盘：T日涨幅>=5%、PIT流通市值横截面后30%、T日换手率>=5%
- 入场 T+1 开盘（9:25集合竞价价格代理）：要求开盘>T日收盘且未开盘涨停
- 出场：T+2开盘低于入场价→开盘割；否则T+2~T+6检查SL-6.6%/TP+11%（同日双触止损优先），
  第5个交易日后收盘强平；A股T+1当日不可卖
- 成本：双边0.33%（敏感性0.23%/0.53%）
- 仅使用本地日线+PIT流通股本；不含题材热度/9:25逐笔盘口/午后13:00窗口（数据缺）
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DAILY_DIR = ROOT / "data_store" / "daily"
FLOAT_DIR = ROOT / "data_store" / "meta" / "float_shares"
STOCK_INFO = ROOT / "data_store" / "meta" / "stock_info_full.parquet"
CAL_PATH = ROOT / "data_store" / "meta" / "trade_calendar.parquet"

START = "2019-01-02"
IS_END = "2022-12-31"
OOS_START = "2023-01-01"
END = "2026-12-25"
FLOAT_END = "2026-10-23"

RET_MIN = 0.05
SMALL_Q = 0.30
TURNOVER_MIN = 0.05
TP = 0.11
SL = 0.066
MAX_HOLD = 5
COST = 0.0033


def _load_calendar() -> list[str]:
    cal = pd.read_parquet(CAL_PATH)
    col = "date" if "date" in cal.columns else cal.columns[0]
    d = pd.to_datetime(cal[col]).dt.strftime("%Y-%m-%d").astype(str).unique()
    return sorted(x for x in d if START <= x <= END)


def _limit_band(code: str) -> float:
    if code.startswith(("688", "689", "300", "301")):
        return 0.20
    if code.startswith(("8", "4", "920")):
        return 0.30
    return 0.10


def _load_panel(codes: list[str], cal: list[str]) -> pd.DataFrame:
    frames = []
    for code in codes:
        parts = []
        for year in range(2019, 2027):
            p = DAILY_DIR / str(year) / f"{code}.parquet"
            if p.exists():
                try:
                    df = pd.read_parquet(p, columns=["date", "open", "high", "low", "close", "volume"])
                except Exception:
                    df = pd.read_parquet(p)
                    df = df[[c for c in ["date", "open", "high", "low", "close", "volume"] if c in df.columns]]
                if len(df):
                    parts.append(df)
        if not parts:
            continue
        d = pd.concat(parts, ignore_index=True)
        d["code"] = code
        d["date"] = pd.to_datetime(d["date"]).dt.strftime("%Y-%m-%d")
        d = d[(d["date"] >= START) & (d["date"] <= END)]
        if not len(d):
            continue
        d = d.drop_duplicates("date", keep="last").sort_values("date")
        for c in ["open", "high", "low", "close", "volume"]:
            d[c] = pd.to_numeric(d[c], errors="coerce")
        d = d[(d["open"] > 0) & (d["close"] > 0) & (d["high"] > 0) & (d["low"] > 0)]
        if not len(d):
            continue
        # PIT float shares
        fp = FLOAT_DIR / f"{code}.parquet"
        if not fp.exists():
            continue
        fs = pd.read_parquet(fp)
        fs["date"] = pd.to_datetime(fs["date"]).dt.strftime("%Y-%m-%d")
        fs["float_shares"] = pd.to_numeric(fs["float_shares"], errors="coerce")
        fs = fs.drop_duplicates("date", keep="last").sort_values("date")
        fs = fs[(fs["float_shares"] > 0) & (fs["date"] <= FLOAT_END)]
        if not len(fs):
            continue
        d = d.merge(fs[["date", "float_shares"]], on="date", how="left")
        d["float_shares"] = d["float_shares"].ffill().bfill()
        d = d[d["float_shares"] > 0]
        if not len(d):
            continue
        # 只保留流通股本可得区间（10-23之后不推断）
        d = d[d["date"] <= FLOAT_END]
        if len(d) < 2:
            continue
        frames.append(d)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def _stats(events: pd.DataFrame, cost: float = COST) -> dict:
    if not len(events):
        return {"n": 0}
    e = events.copy()
    e["net"] = e["gross"] - cost
    e["excess_net"] = e["net"] - e["bench_gross"]
    net = e["net"].to_numpy(float)
    gross = e["gross"].to_numpy(float)
    # 按入场日期聚类 t（等权日均值）
    day = e.groupby("entry_date")["net"].mean()
    n_days = int(len(day))
    if n_days > 1:
        t_day = float(day.mean() / (day.std(ddof=1) / math.sqrt(n_days)))
    else:
        t_day = None
    ex_day = e.groupby("entry_date")["excess_net"].mean()
    t_ex_day = float(ex_day.mean() / (ex_day.std(ddof=1) / math.sqrt(len(ex_day)))) if len(ex_day) > 1 else None
    wins = net[net > 0]
    losses = net[net < 0]
    avg_win = float(wins.mean()) if len(wins) else 0.0
    avg_loss = float(losses.mean()) if len(losses) else 0.0
    pf = float(wins.sum() / abs(losses.sum())) if abs(losses.sum()) > 0 else None
    q95 = float(np.quantile(net, 0.95)) if len(net) >= 20 else None
    trimmed = float(net[net <= q95].mean()) if q95 is not None else None
    horizons = e["hold_bars"].to_numpy(float) if "hold_bars" in e else np.array([np.nan])
    return {
        "n": int(len(e)),
        "n_days": n_days,
        "mean_gross": float(gross.mean()),
        "mean_net": float(net.mean()),
        "median_net": float(np.median(net)),
        "win_rate_net": float((net > 0).mean()),
        "win_rate_gross": float((gross > 0).mean()),
        "avg_win_net": avg_win,
        "avg_loss_net": avg_loss,
        "payoff_win_loss": (float(avg_win / abs(avg_loss)) if avg_loss < 0 else None),
        "profit_factor": pf,
        "t_day_net": t_day,
        "mean_bench_gross": float(e["bench_gross"].mean()),
        "mean_excess_net": float(e["excess_net"].mean()),
        "t_day_excess_net": t_ex_day,
        "trimmed_top5pct_mean_net": trimmed,
        "avg_hold_bars": float(np.nanmean(horizons)) if len(horizons) else None,
        "exit_reasons": e["exit_reason"].value_counts().to_dict(),
    }


def run(write_events: bool = True) -> dict:
    cal = _load_calendar()
    cal_set = set(cal)
    di_map = {d: i for i, d in enumerate(cal)}
    max_di = len(cal) - 1

    info = pd.read_parquet(STOCK_INFO)
    info["code"] = info["code"].astype(str).str.zfill(6)
    st_set = set(info.loc[info["is_st"].astype(bool), "code"])
    float_codes = sorted(p.stem for p in FLOAT_DIR.glob("*.parquet"))
    codes = [c for c in float_codes if c not in st_set]
    print(f"universe codes (float, non-ST): {len(codes)}", file=sys.stderr)

    panel = _load_panel(codes, cal)
    print(f"panel rows: {len(panel)} codes: {panel['code'].nunique()}", file=sys.stderr)
    panel["di"] = panel["date"].map(di_map)
    panel = panel.dropna(subset=["di"])
    panel["di"] = panel["di"].astype(int)
    panel = panel.sort_values(["code", "di"]).reset_index(drop=True)
    # T日收益：只与上一个交易日比较；停牌缺口不算单日涨幅
    prev_di = panel.groupby("code")["di"].shift(1)
    prev_close = panel.groupby("code")["close"].shift(1)
    panel["ret"] = np.where((panel["di"] - prev_di) == 1, panel["close"] / prev_close - 1, np.nan)
    panel["turnover"] = (panel["volume"] * 1e4) / panel["float_shares"]
    panel["float_mcap"] = panel["close"] * panel["float_shares"]
    panel["small_rank"] = panel.groupby("date")["float_mcap"].rank(pct=True)

    # 信号：T收盘
    sig = panel[
        (panel["ret"] >= RET_MIN)
        & (panel["turnover"] >= TURNOVER_MIN)
        & (panel["small_rank"] <= SMALL_Q)
        & (panel["di"] >= 1)
        & (panel["di"] <= max_di - 6)  # 入场+5个持有交易日都在日历内
    ].copy()
    print(f"signal rows: {len(sig)}", file=sys.stderr)

    # pivot for benchmark (all universe, open/close by calendar index)
    allp = panel[["code", "di", "open", "close"]].copy()
    p_open = allp.pivot_table(index="di", columns="code", values="open", aggfunc="last")
    p_close = allp.pivot_table(index="di", columns="code", values="close", aggfunc="last")
    p_open = p_open.reindex(range(len(cal)))
    p_close = p_close.reindex(range(len(cal)))

    # 每个 code 的 di -> row 快速查表
    code_rows: dict[str, dict[int, tuple]] = {}
    for code, g in panel.groupby("code", sort=False):
        code_rows[code] = {
            int(r.di): (float(r.open), float(r.high), float(r.low), float(r.close))
            for r in g.itertuples(index=False)
        }

    events = []
    skipped = {"no_entry_bar": 0, "entry_not_gap_up": 0, "entry_limit_up": 0,
               "missing_exit_bars": 0}
    for r in sig.itertuples(index=False):
        code = r.code
        tdi = int(r.di)
        edi = tdi + 1  # T+1
        ebar = code_rows.get(code, {}).get(edi)
        if ebar is None:
            skipped["no_entry_bar"] += 1
            continue
        e_open = ebar[0]
        if not (e_open > float(r.close)):
            skipped["entry_not_gap_up"] += 1
            continue
        lim = round(float(r.close) * (1 + _limit_band(code)), 2)
        if e_open >= lim - 1e-9:
            skipped["entry_limit_up"] += 1
            continue
        # 持有检查：T+2..T+6（入场后5个交易日的日线必须齐全）
        bars = []
        ok = True
        for k in range(1, MAX_HOLD + 1):
            b = code_rows.get(code, {}).get(edi + k)
            if b is None:
                ok = False
                break
            bars.append((edi + k, *b))
        if not ok:
            skipped["missing_exit_bars"] += 1
            continue

        sl_px = e_open * (1 - SL)
        tp_px = e_open * (1 + TP)
        exit_px = None
        exit_reason = None
        exit_di = None

        # T+2 开盘低于入场价 → 开盘割
        b0_di, b0_o, b0_h, b0_l, b0_c = bars[0]
        if b0_o < e_open:
            exit_px, exit_reason, exit_di = b0_o, "low_open_cut", b0_di
        else:
            for k, (bdi, bo, bh, bl, bc) in enumerate(bars):
                if bo <= sl_px:
                    exit_px, exit_reason, exit_di = bo, "stop_gap", bdi
                    break
                if bo >= tp_px:
                    exit_px, exit_reason, exit_di = bo, "tp_gap", bdi
                    break
                if bl <= sl_px and bh >= tp_px:
                    exit_px, exit_reason, exit_di = sl_px, "stop", bdi
                    break
                if bl <= sl_px:
                    exit_px, exit_reason, exit_di = sl_px, "stop", bdi
                    break
                if bh >= tp_px:
                    exit_px, exit_reason, exit_di = tp_px, "take_profit", bdi
                    break
            if exit_px is None:
                exit_px = bars[-1][4]
                exit_di = bars[-1][0]
                exit_reason = "max_hold"

        gross = exit_px / e_open - 1.0
        # 同期等权全样本基准：入场开盘 → 出场日收盘（同持有日期）
        try:
            row_open = p_open.loc[edi].to_numpy(float)
            row_close = p_close.loc[exit_di].to_numpy(float)
            with np.errstate(divide="ignore", invalid="ignore"):
                bench = np.nanmean(row_close / row_open - 1.0)
            if not np.isfinite(bench):
                bench = np.nan
        except Exception:
            bench = np.nan
        events.append({
            "code": code,
            "signal_date": r.date,
            "entry_date": cal[edi],
            "exit_date": cal[int(exit_di)],
            "signal_ret": float(r.ret),
            "turnover": float(r.turnover),
            "small_rank": float(r.small_rank),
            "entry_px": e_open,
            "exit_px": float(exit_px),
            "gross": float(gross),
            "exit_reason": exit_reason,
            "hold_bars": int(exit_di - edi),
            "bench_gross": float(bench),
        })

    ev = pd.DataFrame(events)
    if len(ev):
        ev["signal_date"] = ev["signal_date"].astype(str)
        ev["entry_date"] = ev["entry_date"].astype(str)
        ev["exit_date"] = ev["exit_date"].astype(str)

    out = {
        "hypothesis_id": "H20261227_shortline_video_proxy",
        "multiple_testing_n": 122,
        "data_as_of": {"daily": END, "float_shares": FLOAT_END},
        "universe_codes": len(codes),
        "panel_rows": int(len(panel)),
        "signal_rows": int(len(sig)),
        "skipped": skipped,
        "locked_params": {
            "ret_min": RET_MIN, "small_q": SMALL_Q, "turnover_min": TURNOVER_MIN,
            "tp": TP, "sl": SL, "max_hold": MAX_HOLD, "cost": COST,
        },
    }
    if len(ev):
        ev["net"] = ev["gross"] - COST
        ev["excess_net"] = ev["net"] - ev["bench_gross"]
        is_mask = ev["signal_date"] <= IS_END
        oos_mask = (ev["signal_date"] >= OOS_START)
        out["all"] = _stats(ev, COST)
        out["is"] = _stats(ev[is_mask], COST)
        out["oos"] = _stats(ev[oos_mask], COST)
        out["cost_sensitivity_all"] = {
            "0.0023": _stats(ev, 0.0023)["mean_net"],
            "0.0033": _stats(ev, 0.0033)["mean_net"],
            "0.00495_cost_plus50pct": _stats(ev, 0.00495)["mean_net"],
            "0.0053": _stats(ev, 0.0053)["mean_net"],
        }
        out["cost_sensitivity_oos"] = {
            "0.0023": _stats(ev[oos_mask], 0.0023)["mean_net"],
            "0.0033": _stats(ev[oos_mask], 0.0033)["mean_net"],
            "0.00495_cost_plus50pct": _stats(ev[oos_mask], 0.00495)["mean_net"],
            "0.0053": _stats(ev[oos_mask], 0.0053)["mean_net"],
        }
        out["yearly_net_mean"] = {
            str(y): float(ev.loc[ev["entry_date"].str[:4] == str(y), "net"].mean())
            for y in range(2019, 2027)
            if (ev["entry_date"].str[:4] == str(y)).any()
        }
        if write_events:
            outdir = ROOT / "reports" / "research"
            outdir.mkdir(parents=True, exist_ok=True)
            ev.to_parquet(outdir / "shortline_video_proxy_20261227_events.parquet", index=False)
    else:
        out["all"] = {"n": 0}
        out["is"] = {"n": 0}
        out["oos"] = {"n": 0}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "reports" / "research" / "shortline_video_proxy_20261227_result.json"))
    a = ap.parse_args()
    res = run()
    outp = Path(a.out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
