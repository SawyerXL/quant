#coding:gbk
# QMT built-in P3 STOCK execute (SIMULATION ONLY). Default DISABLED.
# Reads target_a_g0/g1 + industry_code, builds the same dry-run plan,
# then places passorder only when EXEC_ENABLED=True. One shot per code/side.
# Daily mode: weekday 14:30-14:55 window; basket 511991 date meta must equal
# today; state/latches/cache reset per day; missing/stale basket ABORTs.
# Do not run on a real account until the 1M switch is explicitly approved.

BUILD = "P3EXEC20261231_DAILY"
ACCOUNT_ID = "80008641"
BASKET_DIR = "C:/quant_sim/p3_stock_baskets"
BASKETS = ("target_a_g0.csv", "target_a_g1.csv")
CAPITAL = 300000.0
TOTAL_CAPITAL = 1000000.0
MAX_DRAWDOWN = 0.15
EXEC_ENABLED = False
RUN_DATE = "AUTO"          # AUTO: dynamic weekday; basket date meta is the hard gate
TRADE_START = "143000"     # 14:30 execution window (sync at 14:29)
TRADE_END = "145500"
META_CODES = ("511990", "511991")
_TERMINAL = (53, 54, 56, 57)
_BASKET_CACHE = {}
_SENT = set()
_STATE = {"date": None}
_DETAIL_PROBED = [0]
_LAST_CLOSE = {}


def _get(obj, names, default=None):
    for name in names:
        if isinstance(obj, dict):
            if name in obj:
                return obj[name]
            continue
        if hasattr(obj, name):
            try:
                return getattr(obj, name)
            except Exception:
                pass
    return default


def _int(v):
    try:
        return int(v)
    except Exception:
        return 0


def _float(v):
    try:
        return float(v)
    except Exception:
        return 0.0


def _bool(v):
    return str(v).strip().lower() in ("1", "true", "yes", "y")


def _today():
    import time
    return time.strftime("%Y-%m-%d")


def _today_compact():
    return _today().replace("-", "")


def _roll_day(day=None):
    """Daily isolation: clear latches and basket cache on date change."""
    d = day or _today()
    if _STATE.get("date") != d:
        _STATE["date"] = d
        _SENT.clear()
        _BASKET_CACHE.clear()
        return True
    return False


def _norm(code):
    return str(code or "").split(".")[0]


def _to_qmt(code):
    c = _norm(code)
    if c.startswith(("110", "111", "113", "118", "132")):
        return c + ".SH"
    if c.startswith("12"):
        return c + ".SZ"
    if c.startswith(("4", "8")) or c.startswith("92"):
        return c + ".BJ"
    if c.startswith(("5", "6", "9")):
        return c + ".SH"
    return c + ".SZ"


def _code(obj):
    code = _get(obj, ["m_strInstrumentID", "m_strCode", "stock_code", "code"])
    exch = _get(obj, ["m_strExchangeID", "m_strExchange", "exchange_id"])
    code = str(code) if code is not None else ""
    if code and "." not in code and exch:
        code = code + "." + str(exch).upper()
    return code


def _read_basket_open(name):
    path = BASKET_DIR + "/" + name
    try:
        f = open(path, "r")
        text = f.read()
        f.close()
    except Exception as e:
        print("[P3EXEC] open_error %s %s" % (name, str(e)))
        return None
    parts = [x.strip() for x in text.replace("\n", "").replace("\r", "").split(",")
             if x.strip()]
    out = {}
    for i in range(0, len(parts) - 1, 2):
        out[parts[i]] = parts[i + 1]
    return out


def _basket_once(ContextInfo, name):
    if _BASKET_CACHE.get(name):
        return _BASKET_CACHE[name]
    data = _read_basket_open(name)
    if not data:
        print("[P3EXEC] open_fallback %s" % name)
        try:
            data = ContextInfo.load_stk_vol_list(BASKET_DIR, name)
        except Exception as e:
            print("[P3EXEC] load_error %s %s" % (name, str(e)))
            data = None
    if data:
        _BASKET_CACHE[name] = data
    else:
        # Do not cache a missing/empty basket: a late sync may arrive later.
        _BASKET_CACHE.pop(name, None)
    return data


def _account():
    raw = get_trade_detail_data(ACCOUNT_ID, "stock", "account")
    a = raw[0] if raw else None
    return {} if a is None else {
        "total": _float(_get(a, ["m_dBalance", "m_dTotalAsset", "total_assets"])),
        "cash": _float(_get(a, ["m_dAvailable", "cash"])),
        "market": _float(_get(a, ["m_dInstrumentValue", "market_value"])),
    }


def _positions():
    raw = get_trade_detail_data(ACCOUNT_ID, "stock", "position")
    out = {}
    for p in raw or []:
        code = _code(p)
        if not code:
            continue
        out[_norm(code)] = {
            "code": code,
            "volume": _int(_get(p, ["m_nVolume", "volume"])),
            "can_use": _int(_get(p, ["m_nCanUseVolume", "can_use_volume"])),
            "cost": _float(_get(p, ["m_dOpenPrice", "cost_price"])),
            "mv": _float(_get(p, ["m_dMarketValue", "market_value"])),
            "last": _float(_get(p, ["m_dLastPrice", "m_dStockLastPrice"])),
        }
    return out


def _inflight():
    raw = get_trade_detail_data(ACCOUNT_ID, "stock", "order")
    out = {}
    for o in raw or []:
        if _int(_get(o, ["m_nOrderStatus", "status"])) in _TERMINAL:
            continue
        code = _norm(_code(o))
        total = _int(_get(o, ["m_nVolumeTotalOriginal", "shares"]))
        filled = _int(_get(o, ["m_nVolumeTraded", "filled"]))
        flag = _int(_get(o, ["m_nOffsetFlag", "direction"]))
        net = max(0, total - filled)
        if flag == 48:
            out[code] = out.get(code, 0) + net
        elif flag == 49:
            out[code] = out.get(code, 0) - net
    return out


def _last_close_from_df(df):
    try:
        return _float(df["close"].iloc[-1])
    except Exception:
        try:
            return _float(df["close"][-1])
        except Exception:
            return 0.0


def _prev_close_from_df(df):
    try:
        if len(df["close"]) < 2:
            return 0.0
        return _float(df["close"].iloc[-2])
    except Exception:
        try:
            if len(df["close"]) < 2:
                return 0.0
            return _float(df["close"][-2])
        except Exception:
            return 0.0


def _price_one(ContextInfo, code):
    q = _to_qmt(code)
    for period in ("1m", "1d"):
        try:
            count = 2 if period == "1d" else 1
            data = ContextInfo.get_market_data_ex(
                ["close"], [q], period=period, count=count, subscribe=True)
            if isinstance(data, dict):
                df = data.get(q)
                if df is not None:
                    p = _last_close_from_df(df)
                    if p > 0:
                        if period == "1d":
                            lc = _prev_close_from_df(df)
                            if lc > 0:
                                _LAST_CLOSE[_norm(code)] = lc
                        return p
        except Exception as e:
            print("[P3EXEC] market_data_error %s %s %s" % (q, period, str(e)))
    try:
        tick = ContextInfo.get_full_tick([q]) or {}
        t = tick.get(q) or tick.get(_norm(q)) or {}
        p = _float(_get(t, ["lastPrice", "last_price"]))
        lc = _float(_get(t, ["lastClose", "last_close", "preClose"]))
        if lc > 0:
            _LAST_CLOSE[_norm(code)] = lc
        if p > 0:
            return p
    except Exception as e:
        print("[P3EXEC] tick_error %s %s" % (q, str(e)))
    return 0.0


def _prices(ContextInfo, codes):
    out = {}
    _LAST_CLOSE.clear()
    qmt = [_to_qmt(c) for c in codes]
    try:
        ticks = ContextInfo.get_full_tick(qmt) or {}
        for code, t in ticks.items():
            c = _norm(code)
            out[c] = _float(_get(t, ["lastPrice", "last_price"]))
            lc = _float(_get(t, ["lastClose", "last_close", "preClose"]))
            if lc > 0:
                _LAST_CLOSE[c] = lc
    except Exception as e:
        print("[P3EXEC] tick_batch_error %s" % str(e))
    for c in codes:
        if out.get(c, 0) <= 0:
            out[c] = _price_one(ContextInfo, c)
    return out


def _st_codes(ContextInfo, codes):
    out = set()
    for c in codes:
        q = _to_qmt(c)
        d = None
        try:
            d = ContextInfo.get_instrumentdetail(q)
        except Exception as e:
            if _DETAIL_PROBED[0] < 3:
                print("[P3EXEC] detail_error %s %s" % (q, str(e)))
        if d is None:
            try:
                d = ContextInfo.get_instrumentdetail(_norm(q))
            except Exception:
                pass
        if _DETAIL_PROBED[0] < 3:
            print("[P3EXEC] detail %s type=%s" % (q, type(d).__name__))
            _DETAIL_PROBED[0] += 1
        if _bool(_get(d, ["IsST", "m_bIsST", "is_st"], False)):
            out.add(_norm(c))
    return out


def _refs(prices, positions):
    return {c: _LAST_CLOSE.get(c) or positions.get(c, {}).get("last", 0.0)
            for c in set(prices) | set(positions)}


def _industry_map(ContextInfo):
    data = _basket_once(ContextInfo, "industry_code.csv")
    out = {}
    if not isinstance(data, dict):
        return out
    for code, qty in data.items():
        c = _norm(code)
        if c in META_CODES:
            continue
        q = _int(qty)
        if q > 0:
            out[c] = str(q)
    return out


def _time_ok():
    import time
    t = time.strftime("%H%M%S")
    return TRADE_START <= t <= TRADE_END


def _date_ok():
    import time
    if RUN_DATE == "AUTO":
        return time.strftime("%w") not in ("0", "6")
    return time.strftime("%Y-%m-%d") == RUN_DATE


def _risk_halt(acc):
    """Strategy-equity drawdown vs a fixed 1M notional base (not sim seed cash)."""
    total = _float((acc or {}).get("total", 0.0))
    if total <= 0:
        return True, "account_unreadable"
    if _STATE.get("risk_base_total") is None:
        _STATE["risk_base_total"] = total
    base = _float(_STATE.get("risk_base_total"))
    equity = TOTAL_CAPITAL + (total - base)
    peak = max(_float(_STATE.get("risk_peak_equity", TOTAL_CAPITAL)), equity)
    _STATE["risk_peak_equity"] = peak
    _STATE["risk_equity"] = equity
    dd = 1.0 - equity / peak if peak > 0 else 0.0
    _STATE["risk_dd"] = dd
    return dd >= MAX_DRAWDOWN, ("drawdown_halt:dd=%.2f%%" % (dd * 100.0))


def _send(side, code, qty, price, uid, idx):
    key = (code, side, idx)
    if key in _SENT:
        print("[P3EXEC] SKIP already_sent %s %s #%s" % (side, code, idx))
        return
    op = 23 if side == "BUY" else 24
    print("[P3EXEC] passorder %s %s qty=%s price=%.3f uid=%s" %
          (side, code, qty, price, uid))
    try:
        passorder(op, 1101, ACCOUNT_ID, _to_qmt(code), 11,
                  price, qty, "P3_EXEC", 2, uid, ContextInfo)
    except Exception as e:
        print("[P3EXEC] passorder_error %s %s %s" % (side, code, str(e)))
    _SENT.add(key)


def exec_timer(ContextInfo):
    _roll_day()
    print("[P3EXEC] build=%s enabled=%s date=%s sent=%s" %
          (BUILD, EXEC_ENABLED, _STATE.get("date"), sorted(_SENT)))
    if not _date_ok():
        print("[P3EXEC] outside_run_date; no plan/order")
        return
    if not _time_ok():
        print("[P3EXEC] outside_trade_window; no plan/order")
        return
    try:
        import sys
        sys.path.append(BASKET_DIR)
        from p3_stock_plan import parse_target, merge_targets, plan_orders
    except Exception as e:
        print("[P3EXEC] import_error %s" % str(e))
        return

    parts = []
    for name in BASKETS:
        data = _basket_once(ContextInfo, name)
        t, ok, reason = parse_target(data, expected_date=_today_compact())
        print("[P3EXEC] basket=%s n=%s complete=%s reason=%s target_n=%s" %
              (name, len(data) if isinstance(data, dict) else -1, ok, reason, len(t)))
        parts.append((t, ok, reason))
    target, complete, errors = merge_targets(parts)
    if not complete:
        print("[P3EXEC] ABORT basket_incomplete %s" % errors)
        return

    pos = _positions()
    inflight = _inflight()
    acc = _account()
    halt, halt_reason = _risk_halt(acc)
    codes = sorted(set(target) | set(pos))
    prices = _prices(ContextInfo, codes)
    refs = _refs(prices, pos)
    st = _st_codes(ContextInfo, codes)
    inds = _industry_map(ContextInfo)
    plan = plan_orders(target, pos, inflight, prices, refs, inds, st,
                       capital=CAPITAL, halt=halt)
    print("[P3EXEC] account=%s" % acc)
    print("[P3EXEC] risk equity=%s peak=%s dd=%.4f halt=%s %s" % (
        _STATE.get("risk_equity"), _STATE.get("risk_peak_equity"),
        _float(_STATE.get("risk_dd", 0.0)), halt,
        halt_reason if halt else ""))
    print("[P3EXEC] target=%s" % target)
    print("[P3EXEC] plan=%s" % plan)

    if not EXEC_ENABLED:
        print("[P3EXEC] disabled; no passorder")
        return

    import time
    for s in plan.get("sells", []):
        code = s["code"]
        for i, ch in enumerate(s.get("chunks", [])):
            _send("SELL", code, ch, s["price"],
                  "P3X%s%s%d" % (time.strftime("%H%M%S"), code, i), i)
    for b in plan.get("buys", []):
        code = b["code"]
        for i, ch in enumerate(b.get("chunks", [])):
            _send("BUY", code, ch, b["price"],
                  "P3X%s%s%d" % (time.strftime("%H%M%S"), code, i), i)
    print("[P3EXEC] passorder_done sent=%s" % sorted(_SENT))


def init(ContextInfo):
    print("[P3EXEC] init build=%s enabled=%s" % (BUILD, EXEC_ENABLED))
    try:
        ContextInfo.set_account(ACCOUNT_ID)
    except Exception as e:
        print("[P3EXEC] set_account_error %s" % str(e))
    ContextInfo.run_time("exec_timer", "30nSecond", "2026-01-01 09:30:00", "SH")


def handlebar(ContextInfo):
    pass
