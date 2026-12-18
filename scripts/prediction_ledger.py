"""A股走势预测台账 v2(2026-10-16 立项, 2026-11-24 拆腿): 事前登记 → 事后机评, 禁止事后改数。

登记规则(charter §3): 预测必须在目标交易日 09:30 前登记; registered_at
晚于目标日 09:30 的记录在评分时标 invalid(不计入技能评估)。

v2 变更(2026-11-24):
- 方向拆成三条腿: **close**(收盘/前收)、**gap**(开盘/前收)、**intra**(收盘/开盘)。
  外盘研究已反复证明外盘信号主要落在 gap, 用全天收益会把 gap 和盘中混在一起。
- 新增 edge_status: NO_EDGE / MODEL / EVENT / BASE_RATE。没有优势时登记
  基准率并明确标 NO_EDGE, 不再让“53% 偏多”看起来像方向观点。
- 新增 breadth_* 列: 广度 nowcast(T-1 收盘的涨跌家数/中位数/跌超1%占比/
  指数-中位背离), 来自 logs/market_daily_study.csv; 只记录, 未证明预测力前
  不进入概率。
- 新增 event_tag: 事件类预测可标注(如 SOX10), 报告按 tag 分组; 事件分布
  仍以独立事件研究为准, 不把单点方向当规律。
- 样本门槛显式化: n>=60 且 Brier 优于基线 >1×SE 才允许声明技能; 未过门
  只记录, 不改交易。
- 评分: Brier = mean((p_up − outcome)²); 基线 = 常值基准率 / 0.5 / MA200 regime。
- 结算基准: SH000001 收盘价; horizon=1 → close[t]/close[t-1]−1;
  horizon=5 → close[t+4]/close[t-1]−1(自 t-1 收盘起 5 个交易日)。
  gap/intra 只对 horizon=1 结算。

用法:
  python scripts/prediction_ledger.py register --market-date 2026-10-19 \\
      --horizon 1 --p-up 0.45 --direction down --confidence low \\
      --rationale "..." --features "ma200_dist=-7.2;vol20=12.2;breadth=16.6" \\
      --p-gap-up 0.42 --p-intra-up 0.48 --edge-status MODEL
  python scripts/prediction_ledger.py auto-base
  python scripts/prediction_ledger.py score
  python scripts/prediction_ledger.py report

本台账只做测量, 不接策略、不改信号链、不下单。
"""
import argparse
import hashlib
import json
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

LEDGER = Path("/root/quant/logs/prediction_ledger.csv")
INDEX = Path("/data/quant_data_store/daily/2026/SH000001.parquet")
BREADTH = Path("/root/quant/logs/market_daily_study.csv")
COLS_V1 = ["registered_at", "market_date", "horizon_d", "p_up", "direction",
           "confidence", "rationale", "features", "features_hash",
           "outcome_pct", "outcome_up", "outcome_date", "scored_at", "valid",
           "outcome_csi800_pct", "outcome_csi800_up"]
COLS_V2 = ["edge_status", "event_tag", "p_gap_up", "p_intra_up",
           "gap_dir", "intra_dir",
           "breadth_asof", "breadth_up_pct", "breadth_median_pct",
           "breadth_lt_neg1_pct", "breadth_divergence",
           "preopen_confirmed", "preopen_note",
           "outcome_gap_pct", "outcome_gap_up",
           "outcome_intra_pct", "outcome_intra_up"]
COLS = COLS_V1 + COLS_V2
COLS_V3 = ["p_up_raw", "p_gap_up_raw", "p_intra_up_raw",
           "calibration_shrink", "calibration_n"]
EDGE_STATUS = ("MODEL", "NO_EDGE", "EVENT", "BASE_RATE")
SAMPLE_GATE = 60
# 2026-12-18 校准闸门: 只用已结算历史选择向 0.5 收缩的权重; 无足够样本不收缩。
# 预登记: logs/research_registration_calibration_20261218.md
SHRINK_GRID = (0.0, 0.25, 0.5, 0.75, 1.0)
CALIB_MIN_N = 30
AUTO_HORIZONS = (1,)  # 5日预测暂时下线（Brier/命中均差于硬币），保留历史行供评估


def _read_ledger(path: Path | None = None) -> pd.DataFrame:
    path = Path(path or LEDGER)
    if not path.exists():
        return pd.DataFrame(columns=COLS + COLS_V3)
    df = pd.read_csv(path)
    for c in COLS + COLS_V3:
        if c not in df.columns:
            df[c] = ""
        df[c] = df[c].astype(object)
    return df.reindex(columns=COLS + COLS_V3)


def _index_ohlc() -> pd.DataFrame:
    frames = []
    for yr in range(2018, 2027):
        p = Path(f"/data/quant_data_store/daily/{yr}/SH000001.parquet")
        if p.exists():
            frames.append(pd.read_parquet(p))
    if not frames:
        return pd.DataFrame(columns=["open", "high", "low", "close"])
    d = pd.concat(frames, ignore_index=True).drop_duplicates("date")
    d["date"] = pd.to_datetime(d["date"])
    for c in ("open", "high", "low", "close"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    return d.set_index("date").sort_index()


def _index_series() -> pd.Series:
    d = _index_ohlc()
    return d["close"] if len(d) else pd.Series(dtype=float)


def _csi800_series() -> pd.Series:
    """同一预测在交易宇宙(中证800)上的结果；主目标仍是 SH000001。"""
    frames = []
    for yr in range(2018, 2027):
        p = Path(f"/data/quant_data_store/daily/{yr}/SH000906.parquet")
        if p.exists():
            frames.append(pd.read_parquet(p))
    if not frames:
        return pd.Series(dtype=float)
    d = pd.concat(frames, ignore_index=True).drop_duplicates("date")
    d["date"] = pd.to_datetime(d["date"])
    return pd.to_numeric(d.set_index("date")["close"], errors="coerce").sort_index()


def latest_breadth(market_date: str, path: Path = BREADTH) -> dict:
    """目标日之前最近一个交易日的广度快照；只取已落盘机器值。

    目标日的广度在盘前不可知, 所以必须取 date < market_date 的最后一行;
    不能把目标日收盘后的广度回填进预测(前视)。
    """
    p = Path(path)
    if not p.exists():
        return {}
    try:
        df = pd.read_csv(p)
    except Exception:
        return {}
    if df.empty or "date" not in df.columns:
        return {}
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    sub = df[df["date"] < pd.Timestamp(market_date)].dropna(subset=["date"])
    if sub.empty:
        return {}
    r = sub.sort_values("date").iloc[-1]
    out = {"breadth_asof": str(r["date"].date())}
    for k in ("breadth_up_pct", "breadth_median_pct", "breadth_lt_neg1_pct",
              "breadth_ma20_pct"):
        if k in r.index and pd.notna(r[k]):
            out[k] = float(r[k])
    if "breadth_divergence" in r.index and pd.notna(r["breadth_divergence"]):
        out["breadth_divergence"] = int(float(r["breadth_divergence"]))
    return out


def breadth_note(b: dict) -> str:
    if not b or b.get("breadth_up_pct") is None:
        return "breadth=NA"
    div = b.get("breadth_divergence")
    tag = "NARROW_RALLY" if div == 1 else ""
    return (f"breadth_up={b['breadth_up_pct']:.1f};"
            f"breadth_med={b.get('breadth_median_pct', float('nan')):.2f};"
            f"breadth_lt-1={b.get('breadth_lt_neg1_pct', float('nan')):.1f};"
            f"divergence={div}{tag}")


def _dir(p):
    if p is None:
        return ""
    return "up" if p > 0.5 else ("down" if p < 0.5 else "flat")


def make_record(*, market_date: str, horizon: int, p_up: float, direction: str,
                confidence: str, rationale: str, features: str,
                edge_status: str = "MODEL", event_tag: str = "",
                p_gap_up: float | None = None, p_intra_up: float | None = None,
                breadth: dict | None = None, valid: str = "ok",
                registered_at: str | None = None,
                preopen_confirmed: bool = False,
                preopen_note: str = "",
                p_up_raw: float | None = None,
                p_gap_up_raw: float | None = None,
                p_intra_up_raw: float | None = None,
                calibration_shrink: float | None = None,
                calibration_n: int | None = None) -> dict:
    """构造一行台账(纯函数, 便于测试); 不读不写。"""
    if edge_status not in EDGE_STATUS:
        raise ValueError(f"edge_status 必须是 {EDGE_STATUS}")
    if int(horizon) != 1 and (p_gap_up is not None or p_intra_up is not None):
        raise ValueError("p_gap_up/p_intra_up 只对 horizon=1 有意义")
    for name, v in (("p_up", p_up), ("p_gap_up", p_gap_up),
                    ("p_intra_up", p_intra_up)):
        if v is not None and not (0.0 <= float(v) <= 1.0):
            raise ValueError(f"{name} 必须在 [0,1]")
    b = breadth or {}
    rec = {
        "registered_at": registered_at or datetime.now().isoformat(timespec="seconds"),
        "market_date": market_date,
        "horizon_d": int(horizon),
        "p_up": round(float(p_up), 3),
        "direction": direction,
        "confidence": confidence,
        "rationale": rationale,
        "features": features,
        "features_hash": hashlib.sha256(features.encode()).hexdigest()[:12],
        "outcome_pct": "", "outcome_up": "", "outcome_date": "",
        "scored_at": "", "valid": valid,
        "outcome_csi800_pct": "", "outcome_csi800_up": "",
        "edge_status": edge_status,
        "event_tag": event_tag,
        "p_gap_up": "" if p_gap_up is None else round(float(p_gap_up), 3),
        "p_intra_up": "" if p_intra_up is None else round(float(p_intra_up), 3),
        "gap_dir": _dir(p_gap_up),
        "intra_dir": _dir(p_intra_up),
        "breadth_asof": b.get("breadth_asof", ""),
        "breadth_up_pct": b.get("breadth_up_pct", ""),
        "breadth_median_pct": b.get("breadth_median_pct", ""),
        "breadth_lt_neg1_pct": b.get("breadth_lt_neg1_pct", ""),
        "breadth_divergence": b.get("breadth_divergence", ""),
        # 不能写 "n/a": pandas 默认把它读成 NaN, 会和"未填"混淆。
        "preopen_confirmed": ("yes" if preopen_confirmed else
                              ("auto" if edge_status == "NO_EDGE" else "no")),
        "preopen_note": preopen_note,
        "outcome_gap_pct": "", "outcome_gap_up": "",
        "outcome_intra_pct": "", "outcome_intra_up": "",
        "p_up_raw": (round(float(p_up), 3) if p_up_raw is None
                     else round(float(p_up_raw), 3)),
        "p_gap_up_raw": ("" if p_gap_up_raw is None
                         else round(float(p_gap_up_raw), 3)),
        "p_intra_up_raw": ("" if p_intra_up_raw is None
                           else round(float(p_intra_up_raw), 3)),
        "calibration_shrink": ("" if calibration_shrink is None
                               else round(float(calibration_shrink), 2)),
        "calibration_n": ("" if calibration_n is None else int(calibration_n)),
    }
    return rec


def preopen_summary(market_date: str, logs_dir: Path = Path("/root/quant/logs")) -> str:
    """把 09:03 快照压缩成一行，随预测落盘；不改变预测本身。"""
    p = Path(logs_dir) / f"preopen_snapshot_{market_date.replace('-', '')}.json"
    if not p.exists():
        return ""
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return ""
    parts = [f"snapshot {data.get('as_of', '?')}"]
    a50 = (data.get("a50") or {}).get("chg_pct")
    sox = (data.get("sox") or {}).get("chg_pct")
    if a50 is not None:
        parts.append(f"A50 {a50:+.2f}%")
    if sox is not None:
        parts.append(f"SOX {sox:+.2f}%")
    return " ".join(parts)


def _append_record(rec: dict) -> int:
    old = _read_ledger()
    new = pd.DataFrame([rec], columns=COLS + COLS_V3)
    df = new if old.empty else pd.concat([old, new], ignore_index=True)
    df = df.reindex(columns=COLS + COLS_V3)
    df.to_csv(LEDGER, index=False)
    return len(df)


def adaptive_shrinkage(p_hist, y_hist, *, min_n: int = CALIB_MIN_N,
                       grid=SHRINK_GRID) -> dict:
    """只用过去已结算的 (p,y) 选收缩权重 λ；p_cal=0.5+(1−λ)(p−0.5)。

    λ=0 保留原概率，λ=1 退化为 0.5（无优势）；样本 <min_n 时不收缩。
    同一 λ 的 Brier 并列时选更大的 λ（更保守）。纯函数，无前视。
    """
    p = np.asarray(p_hist, dtype=float)
    y = np.asarray(y_hist, dtype=float)
    m = np.isfinite(p) & np.isfinite(y)
    p, y = p[m], y[m]
    n = int(len(p))
    table = {}
    for lam in grid:
        ps = 0.5 + (1.0 - lam) * (p - 0.5)
        table[str(lam)] = round(float(np.mean((ps - y) ** 2)), 6) if n else None
    if n < min_n:
        return {"shrink": 0.0, "n": n, "applied": False,
                "brier_by_lam": table}
    best_lam, best_brier = 0.0, float("inf")
    for lam in grid:
        ps = 0.5 + (1.0 - lam) * (p - 0.5)
        b = float(np.mean((ps - y) ** 2))
        if b < best_brier - 1e-12 or (abs(b - best_brier) <= 1e-12 and lam > best_lam):
            best_lam, best_brier = lam, b
    return {"shrink": float(best_lam), "n": n, "applied": True,
            "best_brier": round(best_brier, 6), "brier_by_lam": table}


def apply_adaptive_shrink(p_raw: float, p_hist, y_hist, *,
                          min_n: int = CALIB_MIN_N) -> tuple[float, dict]:
    diag = adaptive_shrinkage(p_hist, y_hist, min_n=min_n)
    lam = float(diag["shrink"])
    return 0.5 + (1.0 - lam) * (float(p_raw) - 0.5), diag


def _past_auto_leg(hist: pd.DataFrame, horizon: int, leg: str,
                   before_date: str) -> tuple[list[float], list[float]]:
    """取 before_date 之前、已结算的 auto=base 历史，供校准选择 λ。"""
    if hist is None or hist.empty:
        return [], []
    h = hist.copy()
    h["market_date"] = h["market_date"].astype(str)
    h = h[h["market_date"] < str(before_date)]
    h = h[pd.to_numeric(h["horizon_d"], errors="coerce") == int(horizon)]
    h = h[h["valid"].astype(str) == "ok"]
    auto = h.get("features", pd.Series("", index=h.index)).fillna("").astype(str)
    h = h[auto.str.contains("auto=base", regex=False)]
    if h.empty:
        return [], []
    h["registered_at"] = pd.to_datetime(h["registered_at"], errors="coerce")
    h = h.sort_values("registered_at").drop_duplicates("market_date", keep="last")
    pcol, ycol = {
        "close": ("p_up", "outcome_up"),
        "gap": ("p_gap_up", "outcome_gap_up"),
        "intra": ("p_intra_up", "outcome_intra_up"),
    }[leg]
    rawcol = {"close": "p_up_raw", "gap": "p_gap_up_raw",
              "intra": "p_intra_up_raw"}[leg]
    if pcol not in h.columns or ycol not in h.columns:
        return [], []
    pser = pd.to_numeric(h[pcol], errors="coerce")
    if rawcol in h.columns:
        pser = pd.to_numeric(h[rawcol], errors="coerce").fillna(pser)
    x = pd.DataFrame({
        "p": pser,
        "y": pd.to_numeric(h[ycol], errors="coerce"),
    }).dropna()
    return x["p"].tolist(), x["y"].tolist()


def cmd_register(args):
    now = datetime.now()
    # 2026-11-02: 人工登记必须先过预检（auto-base 兜底绕过）。
    if getattr(args, "require_preflight", False):
        try:
            import prediction_preflight as pp
        except ImportError:
            from scripts import prediction_preflight as pp
        res = pp.check(args.market_date)
        if res.get("status") != "pass":
            print("PREFLIGHT_FAIL: %s" % "; ".join(res.get("fails", [])))
            print("拒绝登记；先修预检/重跑 news_precheck，再重新登记。")
            return 1
    target_open = datetime.fromisoformat(f"{args.market_date}T09:30:00")
    valid = "ok" if now < target_open else "late"
    # 09:00 后登记视为盘前确认; 09:00 前的盘前预测仍须在 09:03 后修订/确认。
    preopen = bool(getattr(args, "preopen_confirmed", False))
    note = getattr(args, "preopen_note", "")
    if preopen and not note:
        note = preopen_summary(args.market_date)
    b = latest_breadth(args.market_date)
    rec = make_record(
        market_date=args.market_date, horizon=args.horizon, p_up=args.p_up,
        direction=args.direction, confidence=args.confidence,
        rationale=args.rationale, features=args.features,
        edge_status=getattr(args, "edge_status", "MODEL"),
        event_tag=getattr(args, "event_tag", ""),
        p_gap_up=getattr(args, "p_gap_up", None),
        p_intra_up=getattr(args, "p_intra_up", None),
        breadth=b, valid=valid, preopen_confirmed=preopen,
        preopen_note=note)
    ln = _append_record(rec)
    print(f"已登记 #{ln}: {args.market_date} h={args.horizon}d p_up={args.p_up} "
          f"gap={rec['p_gap_up']} intra={rec['p_intra_up']} "
          f"{args.direction}({args.confidence}) edge={rec['edge_status']} valid={valid}")
    return 0


def forecast_coverage(df: pd.DataFrame, market_date: str) -> dict:
    """区分“有台账行”和“有人工三层预测”。

    2026-11-05 没有人工三层：18:25 auto-base 已经写了行，旧健康行只检查
    latest_market_date>=下一交易日，因此把 auto-base 当成覆盖，没有告警。
    """
    if df is None or df.empty or "market_date" not in df.columns:
        return {"n_rows": 0, "n_manual": 0, "n_auto": 0,
                "manual_ok": False, "has_any": False}
    sub = df[df["market_date"].astype(str) == str(market_date)]
    features = sub.get("features", pd.Series(index=sub.index, dtype=object))
    auto = features.fillna("").astype(str).str.contains("auto=base", regex=False)
    return {
        "n_rows": int(len(sub)),
        "n_manual": int((~auto).sum()),
        "n_auto": int(auto.sum()),
        "manual_ok": bool((~auto).any()),
        "has_any": bool(len(sub) > 0),
    }


def base_rate(s: pd.Series, dist: pd.Series, h: int, below: bool):
    """按 MA200 位置条件化的 h 日上涨率（纯函数，供 auto-base/测试）。

    s=收盘序列；dist=s/MA200−1；h=1/5；below=True 用 dist<0 的历史日。
    结果只用 d 日及之前信息 + d+h 的收盘（与台账评分同口径）。
    """
    out = (s.shift(-h) / s - 1).dropna()
    mask = (dist < 0) if below else (dist >= 0)
    vals = out[mask.reindex(out.index).fillna(False)].dropna()
    if len(vals) == 0:
        return None, 0
    return float((vals > 0).mean()), int(len(vals))


def leg_base_rate(ohlc: pd.DataFrame, dist: pd.Series, leg: str, below: bool):
    """gap/intra 的条件基准率(仅 h=1)。

    gap_t+1 = open[t+1]/close[t]−1；intra_t+1 = close[t+1]/open[t+1]−1。
    与 close 用同一 MA200 侧条件，保证三腿可比。
    """
    close = ohlc["close"]
    open_ = ohlc["open"]
    if leg == "gap":
        out = (open_.shift(-1) / close - 1).dropna()
    elif leg == "intra":
        out = (close.shift(-1) / open_.shift(-1) - 1).dropna()
    else:
        raise ValueError("leg 必须是 gap 或 intra")
    mask = (dist < 0) if below else (dist >= 0)
    vals = out[mask.reindex(out.index).fillna(False)].dropna()
    if len(vals) == 0:
        return None, 0
    return float((vals > 0).mean()), int(len(vals))


def _next_trade_day(today: str):
    from data.storage import load_meta
    cal = load_meta("trade_calendar")
    if cal is None or cal.empty:
        return None
    ds = sorted(pd.to_datetime(cal["trade_date"]).dt.strftime("%Y-%m-%d").unique())
    return next((d for d in ds if d > today), None)


def cmd_auto_base(_args):
    """每日收盘后登记下一交易日的基准率预测（charter §3：无优势登记基准率）。

    只在最新 bar=今天时运行（非交易日/数据未更新→跳过，不写行）。
    同一 (market_date,horizon) 已有任何登记则跳过——人工盘前覆盖不会被覆盖。
    2026-12-18: 只登记 h=1（h=5 暂时下线）；close 等腿经自适应收缩校准
    （预登记 research_registration_calibration_20261218.md）。
    """
    ohlc = _index_ohlc()
    s = ohlc["close"] if len(ohlc) else pd.Series(dtype=float)
    today = str(date.today())
    if s.empty or str(s.index[-1].date()) != today:
        print(f"最新bar {s.index[-1].date() if len(s) else '?'} != 今天 {today} → 跳过")
        return
    target = _next_trade_day(today)
    if not target:
        print("无下一交易日，跳过")
        return
    r = s.pct_change()
    ma200 = s.rolling(200).mean()
    dist = s / ma200 - 1
    vol20 = float(r.tail(20).std() * np.sqrt(252) * 100)
    below = bool(dist.iloc[-1] < 0)
    b = latest_breadth(target)
    feats = (f"ma200_dist={float(dist.iloc[-1])*100:.2f};"
             f"vol20={vol20:.2f};auto=base")
    hist = _read_ledger()
    for h in AUTO_HORIZONS:
        has = hist[(hist["market_date"].astype(str) == target)
                   & (pd.to_numeric(hist["horizon_d"], errors="coerce") == h)]
        if len(has):
            print(f"{target} h={h} 已有登记，跳过")
            continue
        p_raw, n = base_rate(s, dist, h, below)
        if p_raw is None:
            print(f"{target} h={h} 无历史样本，跳过")
            continue
        pg = pi = None
        pg_raw = pi_raw = None
        ng = ni = 0
        pg_sh = pi_sh = 0.0
        if h == 1:
            pg_raw, ng = leg_base_rate(ohlc, dist, "gap", below)
            pi_raw, ni = leg_base_rate(ohlc, dist, "intra", below)
        # 2026-12-18 校准: 用已结算历史选收缩 λ；样本不足保持原基准率。
        p_hist, y_hist = _past_auto_leg(hist, h, "close", target)
        p, cdiag = apply_adaptive_shrink(p_raw, p_hist, y_hist)
        if pg_raw is not None:
            gh, gy = _past_auto_leg(hist, h, "gap", target)
            pg, gdiag = apply_adaptive_shrink(pg_raw, gh, gy)
            pg_sh = gdiag["shrink"]
        if pi_raw is not None:
            ih, iy = _past_auto_leg(hist, h, "intra", target)
            pi, idiag = apply_adaptive_shrink(pi_raw, ih, iy)
            pi_sh = idiag["shrink"]
        direction = _dir(p)
        raw_note = (f"; P(gap up)={pg_raw:.1%} (n={ng}); "
                    f"P(intra up)={pi_raw:.1%} (n={ni})"
                    if pg_raw is not None and pi_raw is not None else "")
        cal_note = (
            f"; calibrated close={p:.1%} (raw={p_raw:.1%}, "
            f"shrink={cdiag['shrink']:.2f}, n={cdiag['n']})"
            if cdiag["n"] else f"; calibrated close={p:.1%} (raw={p_raw:.1%}, calib_n<{CALIB_MIN_N})"
        )
        rationale = (
            f"auto base rate: MA200{'下方' if below else '上方'} "
            f"h={h} raw P(close up)={p_raw:.1%} (n={n})"
            + raw_note + cal_note
            + f"；{breadth_note(b)}；NO_EDGE：基准率/校准后概率不是方向观点"
        )
        feats2 = (feats + f";p_raw={p_raw:.3f};calib_shrink={cdiag['shrink']:.2f};"
                  f"calib_n={cdiag['n']};gap_shrink={pg_sh:.2f};intra_shrink={pi_sh:.2f}")
        rec = make_record(
            market_date=target, horizon=h, p_up=round(p, 3),
            direction=direction, confidence="low",
            rationale=rationale, features=feats2,
            edge_status="NO_EDGE", p_gap_up=pg, p_intra_up=pi, breadth=b,
            valid="ok", p_up_raw=round(p_raw, 3),
            p_gap_up_raw=pg_raw, p_intra_up_raw=pi_raw,
            calibration_shrink=cdiag["shrink"], calibration_n=cdiag["n"])
        _append_record(rec)
        print(f"登记 {target} h={h} close={p:.3f} (raw={p_raw:.3f}, "
              f"shrink={cdiag['shrink']:.2f}, n={cdiag['n']}) gap={pg} intra={pi} "
              f"edge=NO_EDGE breadth={b.get('breadth_asof')}")


def _done(v) -> bool:
    return str(v) not in ("", "nan", "None") and pd.notna(v)


def cmd_score(_args):
    if not LEDGER.exists():
        print("台账为空")
        return
    ohlc = _index_ohlc()
    s = ohlc["close"] if len(ohlc) else pd.Series(dtype=float)
    cb = _csi800_series()
    df = _read_ledger()
    # 旧 v2 行把 NO_EDGE 写成 "n/a", pandas 读成 NaN；归一为 auto。
    for i, r in df.iterrows():
        if (str(r.get("edge_status", "")) == "NO_EDGE"
                and str(r.get("preopen_confirmed", "")) in ("", "nan", "None")):
            df.at[i, "preopen_confirmed"] = "auto"

    for i, r in df.iterrows():
        sh_done = _done(r.get("outcome_up", ""))
        cb_done = _done(r.get("outcome_csi800_up", ""))
        gap_done = _done(r.get("outcome_gap_up", ""))
        intra_done = _done(r.get("outcome_intra_up", ""))
        t = pd.Timestamp(r["market_date"])
        if t not in s.index:
            continue
        pos = s.index.get_loc(t)
        h = int(r["horizon_d"])
        if sh_done and cb_done and (h != 1 or (gap_done and intra_done)):
            continue
        end_pos = pos + h - 1
        base_pos = pos - 1
        if end_pos >= len(s) or base_pos < 0:
            continue
        if not sh_done:
            ret = s.iloc[end_pos] / s.iloc[base_pos] - 1
            df.at[i, "outcome_pct"] = round(float(ret) * 100, 2)
            df.at[i, "outcome_up"] = int(ret > 0)
            df.at[i, "outcome_date"] = str(s.index[end_pos].date())
            df.at[i, "scored_at"] = datetime.now().isoformat(timespec="seconds")
        # gap/intra 只对 h=1 有意义; h=5 的“开盘腿”不是 5 日窗口的可执行价。
        if h == 1 and not (gap_done and intra_done):
            prev_close = float(ohlc["close"].iloc[base_pos])
            op = float(ohlc["open"].iloc[pos])
            cl = float(ohlc["close"].iloc[pos])
            if all(np.isfinite(x) and x > 0 for x in (prev_close, op, cl)):
                if not gap_done:
                    g = op / prev_close - 1
                    df.at[i, "outcome_gap_pct"] = round(g * 100, 2)
                    df.at[i, "outcome_gap_up"] = int(g > 0)
                if not intra_done:
                    it = cl / op - 1
                    df.at[i, "outcome_intra_pct"] = round(it * 100, 2)
                    df.at[i, "outcome_intra_up"] = int(it > 0)
                if not sh_done:
                    df.at[i, "scored_at"] = datetime.now().isoformat(timespec="seconds")
        if not cb_done and len(cb):
            d0, d1 = s.index[base_pos], s.index[end_pos]
            if d0 in cb.index and d1 in cb.index:
                cb_ret = cb.loc[d1] / cb.loc[d0] - 1
                df.at[i, "outcome_csi800_pct"] = round(float(cb_ret) * 100, 2)
                df.at[i, "outcome_csi800_up"] = int(cb_ret > 0)
    df.to_csv(LEDGER, index=False)
    print(f"已结算 {int(pd.to_numeric(df['outcome_up'], errors='coerce').notna().sum())}"
          f"/{len(df)} 条")


def leg_stats(d: pd.DataFrame, pcol: str, ycol: str) -> dict:
    """单腿评分: Brier / 命中 / 对 0.5 常值的配对差与 MDE；n<60 不给技能。"""
    if pcol not in d.columns or ycol not in d.columns:
        return {"n": 0, "status": "NO_DATA"}
    x = d.copy()
    x[pcol] = pd.to_numeric(x[pcol], errors="coerce")
    x[ycol] = pd.to_numeric(x[ycol], errors="coerce")
    x = x.dropna(subset=[pcol, ycol])
    n = len(x)
    if n == 0:
        return {"n": 0, "status": "NO_DATA"}
    p = x[pcol].astype(float)
    y = x[ycol].astype(float)
    brier = float(((p - y) ** 2).mean())
    base = float(y.mean())
    brier_base = float(((base - y) ** 2).mean())
    brier_coin = float(((0.5 - y) ** 2).mean())
    hit = float(((p > 0.5).astype(int) == y).mean())
    diff = (p - y) ** 2 - (0.5 - y) ** 2
    # 同一天可能有 h=1/h=5 多条预测，按市场日聚类，避免把重叠样本当独立。
    if "market_date" in x.columns:
        g = (pd.DataFrame({"date": x["market_date"].astype(str),
                           "diff": diff})
             .groupby("date")["diff"].mean())
        se = float(g.std(ddof=1) / np.sqrt(len(g))) if len(g) > 1 else float("nan")
        n_dates = int(len(g))
    else:
        se = float(diff.std(ddof=1) / np.sqrt(n)) if n > 1 else float("nan")
        n_dates = n
    improve = brier_coin - brier
    if n < SAMPLE_GATE:
        status = "INSUFFICIENT_N"
    elif not (brier < brier_coin):
        status = "NO_SKILL"
    elif np.isfinite(se) and improve > se:
        status = "SKILL_CANDIDATE"
    else:
        status = "PROMISING_NOT_STRATEGY_READY"
    return {
        "n": int(n), "n_dates": int(n_dates), "base_rate": round(base, 4),
        "brier": round(brier, 4),
        "brier_base_rate": round(brier_base, 4),
        "brier_5050": round(brier_coin, 4),
        "hit_rate": round(hit, 4),
        "brier_improve_vs_coin": round(improve, 4),
        "se_diff_vs_coin": round(se, 4) if np.isfinite(se) else None,
        "mde80_vs_coin": round(2.802 * se, 4) if np.isfinite(se) else None,
        "skill_claim_allowed": bool(status == "SKILL_CANDIDATE"),
        "status": status,
    }


def _descriptive(y: pd.Series) -> dict:
    y = pd.to_numeric(y, errors="coerce").dropna()
    if y.empty:
        return {"n": 0}
    return {"n": int(len(y)), "up_rate": round(float(y.mean()), 4),
            "mean_pct": None}


def _calibration(y: pd.Series, p: pd.Series) -> list[dict]:
    bins = [0.0, 0.45, 0.50, 0.55, 0.60, 1.01]
    labels = ["<.45", ".45-.50", ".50-.55", ".55-.60", ">=.60"]
    cut = pd.cut(p, bins=bins, labels=labels, right=False, include_lowest=True)
    out = []
    for lab in labels:
        mask = cut == lab
        n = int(mask.sum())
        if n == 0:
            out.append({"bin": lab, "n": 0, "mean_p": None,
                        "observed": None, "gap": None})
            continue
        mp, ob = float(p[mask].mean()), float(y[mask].mean())
        out.append({"bin": lab, "n": n, "mean_p": round(mp, 4),
                    "observed": round(ob, 4), "gap": round(mp - ob, 4)})
    return out


def cmd_report(_args):
    if not LEDGER.exists():
        print("台账为空")
        return
    df = _read_ledger()
    df["outcome_up"] = pd.to_numeric(df["outcome_up"], errors="coerce")
    d = df[(df["valid"] == "ok") & df["outcome_up"].notna()].copy()
    if d.empty:
        print("暂无可评分记录(有效且已结算)")
        return
    # 同一 (market_date, horizon) 的盘前修订只保留最后一次登记——否则
    # 一次预测的多次修订会被当成多个独立样本，Brier/命中率被重复计数。
    n_raw = len(d)
    d["registered_at"] = pd.to_datetime(d["registered_at"], errors="coerce")
    d = (d.sort_values("registered_at")
           .drop_duplicates(["market_date", "horizon_d"], keep="last"))

    legs = {
        "close": leg_stats(d, "p_up", "outcome_up"),
        "gap": leg_stats(d, "p_gap_up", "outcome_gap_up"),
        "intra": leg_stats(d, "p_intra_up", "outcome_intra_up"),
    }
    close = legs["close"]
    base = close.get("base_rate", 0.0)

    print(f"评分样本: {len(d)} 个目标 (原始有效记录 {n_raw} 条, 已按目标去重)")
    print("腿        n   基准率   Brier   基准    硬币    命中    技能(vs硬币)  状态")
    for name, s in legs.items():
        if s.get("n", 0) == 0:
            print(f"{name:<7} {0:>4}   NO_DATA")
            continue
        print(f"{name:<7} {s['n']:>4}  {s['base_rate']:>6.1%}  {s['brier']:.4f}  "
              f"{s['brier_base_rate']:.4f}  {s['brier_5050']:.4f}  "
              f"{s['hit_rate']:>5.1%}  {s['brier_improve_vs_coin']:>+8.4f}  "
              f"{s['status']}")
    print(f"样本门槛: n>={SAMPLE_GATE} 且 Brier 优于 0.5 常值 >1×SE 才可声明技能；"
          f"close n={close.get('n',0)} → "
          f"{'PASS' if close.get('skill_claim_allowed') else 'NOT_PASSED'}")

    # 描述性: 已结算的 gap/intra 历史分布(不依赖 p, 不是技能)
    desc = {k: _descriptive(d.get(f"outcome_{k}_up", pd.Series(dtype=float)))
            for k in ("gap", "intra")}
    for k, v in desc.items():
        if v.get("n"):
            print(f"{k} 历史上涨率 {v['up_rate']:.1%} (n={v['n']})")

    cal = []
    x = d.dropna(subset=["p_up", "outcome_up"])
    if len(x):
        cal = _calibration(x["outcome_up"].astype(float),
                           pd.to_numeric(x["p_up"], errors="coerce").astype(float))
    cal_warn = [f"{r['bin']}: n={r['n']} 预测{r['mean_p']:.1%} vs 实际{r['observed']:.1%}"
                for r in cal
                if r.get("n", 0) >= 10 and r.get("gap") is not None
                and abs(r["gap"]) >= 0.10]
    if cal_warn:
        print("CALIBRATION_WARN: " + "; ".join(cal_warn))
    # 诊断：把 p 向 0.5 收缩多少能改善 Brier（仅 in-sample，不据此改概率）
    cal_diag = {}
    if len(x):
        pp = pd.to_numeric(x["p_up"], errors="coerce").astype(float)
        yy = x["outcome_up"].astype(float)
        for w in (0.0, 0.25, 0.5, 0.75):
            ps = 0.5 + (1 - w) * (pp - 0.5)
            cal_diag[f"shrink_{int(w*100)}"] = round(
                float(((ps - yy) ** 2).mean()), 4)
        print("校准收缩诊断(in-sample): " + ", ".join(
            f"{k}={v}" for k, v in cal_diag.items()))

    # 同一 p_up 在交易宇宙(中证800)上的反事实；主目标仍是 SH000001
    csi = {}
    if "outcome_csi800_up" in d.columns:
        dc = d.copy()
        dc["outcome_csi800_up"] = pd.to_numeric(dc["outcome_csi800_up"], errors="coerce")
        dc["p_up"] = pd.to_numeric(dc["p_up"], errors="coerce")
        dc = dc.dropna(subset=["p_up", "outcome_csi800_up"])
        if len(dc):
            c_base = dc["outcome_csi800_up"].mean()
            c_brier = ((dc["p_up"] - dc["outcome_csi800_up"]) ** 2).mean()
            c_hit = ((dc["p_up"] > 0.5).astype(int) == dc["outcome_csi800_up"]).mean()
            csi = {"n": int(len(dc)), "base_rate": round(float(c_base), 4),
                   "brier": round(float(c_brier), 4),
                   "hit_rate": round(float(c_hit), 4)}

    event_counts = {}
    if "event_tag" in d.columns:
        tags = d["event_tag"].fillna("").astype(str).str.strip()
        event_counts = tags[tags != ""].value_counts().to_dict()
        if event_counts:
            print("事件标签样本数:", event_counts)

    # 当前 regime 的三腿基准率：解释“53% 偏多”到底来自 gap 还是盘中。
    regime_now = {}
    try:
        o = _index_ohlc()
        if len(o) >= 200:
            s = o["close"]
            dist = s / s.rolling(200).mean() - 1
            below = bool(dist.iloc[-1] < 0)
            pg, ng = leg_base_rate(o, dist, "gap", below)
            pi, ni = leg_base_rate(o, dist, "intra", below)
            pc, nc = base_rate(s, dist, 1, below)
            if pg is not None and pi is not None and pc is not None:
                regime_now = {
                    "ma200_side": "below" if below else "above",
                    "close": {"p_up": round(pc, 4), "n": nc},
                    "gap": {"p_up": round(pg, 4), "n": ng},
                    "intra": {"p_up": round(pi, 4), "n": ni},
                }
                print(f"当前regime基准率(MA200{'下方' if below else '上方'}): "
                      f"gap {pg:.1%} / intra {pi:.1%} / close {pc:.1%} "
                      f"(n={nc})")
    except Exception as e:
        print(f"regime基准率计算失败: {str(e)[:80]}")

    breadth_now = latest_breadth(str(date.today()))
    if breadth_now:
        print(f"广度 nowcast({breadth_now.get('breadth_asof')}): "
              f"{breadth_note(breadth_now)}")

    latest = df.sort_values("registered_at").iloc[-1]
    latest_feats = {}
    for k in ("market_date", "edge_status", "p_up", "p_gap_up", "p_intra_up",
              "breadth_asof", "breadth_up_pct", "breadth_median_pct",
              "breadth_lt_neg1_pct", "breadth_divergence", "event_tag",
              "preopen_confirmed"):
        v = latest.get(k, "")
        latest_feats[k] = None if str(v) in ("", "nan") else v

    out = Path("/root/quant/logs/prediction_score.json")
    out.write_text(json.dumps({
        "schema_version": 2,
        "n_targets": len(d), "n_raw_valid_records": n_raw,
        "method": "dedupe by (market_date,horizon_d) keep last registered_at",
        "legs": legs,
        "sample_gate": {"required": SAMPLE_GATE,
                        "close_n": close.get("n", 0),
                        "passed": bool(close.get("skill_claim_allowed"))},
        "calibration_close": cal,
        "calibration_warnings": cal_warn,
        "calibration_shrink_diag": cal_diag,
        "descriptive_outcomes": desc,
        "event_tag_counts": event_counts,
        "csi800_counterfactual": csi,
        "regime_base_rates": regime_now or None,
        "breadth_nowcast": breadth_now or None,
        "latest_features": latest_feats,
        # 兼容旧消费者: 顶层字段仍指 close 腿
        "base_rate": close.get("base_rate"),
        "brier": close.get("brier"),
        "brier_base_rate": close.get("brier_base_rate"),
        "brier_5050": close.get("brier_5050"),
        "hit_rate": close.get("hit_rate"),
        "computed_at": datetime.now().isoformat(timespec="seconds"),
    }, ensure_ascii=False, indent=1))
    print(f"评分已保存: {out}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("register")
    p.add_argument("--market-date", required=True)
    p.add_argument("--horizon", type=int, default=1, choices=[1, 5])
    p.add_argument("--p-up", type=float, required=True)
    p.add_argument("--direction", required=True, choices=["up", "down", "flat"])
    p.add_argument("--confidence", default="low", choices=["low", "mid", "high"])
    p.add_argument("--rationale", required=True)
    p.add_argument("--features", default="")
    p.add_argument("--p-gap-up", type=float, default=None,
                   help="开盘/前收上涨概率(仅 h=1)；不登记则留空")
    p.add_argument("--p-intra-up", type=float, default=None,
                   help="收盘/开盘上涨概率(仅 h=1)；不登记则留空")
    p.add_argument("--edge-status", default="MODEL", choices=EDGE_STATUS)
    p.add_argument("--event-tag", default="")
    p.add_argument("--preopen-confirmed", action="store_true",
                   help="09:03 外围快照已确认/修订过")
    p.add_argument("--preopen-note", default="")
    p.add_argument("--skip-preflight", action="store_false",
                   dest="require_preflight",
                   help="仅限自动基准/故障修复；人工预测默认必须过预检")
    p.set_defaults(func=cmd_register, require_preflight=True)
    p = sub.add_parser("auto-base")
    p.set_defaults(func=cmd_auto_base)
    p = sub.add_parser("score")
    p.set_defaults(func=cmd_score)
    p = sub.add_parser("report")
    p.set_defaults(func=cmd_report)
    args = ap.parse_args()
    ret = args.func(args)
    if ret:
        raise SystemExit(ret)


if __name__ == "__main__":
    main()
