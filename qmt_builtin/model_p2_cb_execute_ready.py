#coding:gbk
# QMT built-in P2 CB batch execution. Simulation only. Default DISABLED.
# Executes target_cb.csv against the current position: sells (rotation) first,
# then buys, max 5 orders per 30s timer tick, one order per code per day.
# It does NOT touch the stock leg.
#
# Safety gates:
#   - EXEC_ENABLED default False; enabling requires explicit user approval.
#   - basket must carry count sentinel AND 511991 date meta == today.
#   - weekday 14:30-14:55 window; NAV drawdown, 100k/order, 5%/name, cash,
#     CB sleeve <=70% of total 1M notional (30/70 config).
#   - order price tick-normalized and capped inside limit up/down.
#   - state/latches reset per trading day; missing/stale basket ABORTs.

ACCOUNT_ID = "80008641"
BASKET_DIR = "C:/quant_sim/p1_baskets"
BASKET = "target_cb.csv"
EXEC_ENABLED = False
EXEC_DATE = "AUTO"       # AUTO: dynamic weekday; basket date meta is the hard gate
TRADE_START = "143000"
TRADE_END = "145500"
MAX_PER_TICK = 5

CAPITAL = 700000.0        # 30/70 CB sleeve (config applied 2026-12-14)
TOTAL_CAPITAL = 1000000.0 # 30/70 total notional
MAX_ORDER = 100000.0
CASH_BUFFER = 0.003
MAX_SINGLE = 0.05
MAX_CB_INDUSTRY = 0.70    # CB sleeve <= 70% of total (30/70)
MAX_DRAWDOWN = 0.15
META_CODES = ("511990",)
DATE_META_CODE = "511991"
_TERMINAL = (53, 54, 56, 57)
_BASKET_CACHE = {}
_STATE = {"date": None, "sent": {}, "failed": {}, "done": False}
_POS_CACHE = {}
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
    d = day or _today()
    if _STATE.get("date") != d:
        _STATE["date"] = d
        _STATE["sent"] = {}
        _STATE["failed"] = {}
        _STATE["done"] = False
        _BASKET_CACHE.clear()
        _POS_CACHE.clear()
        return True
    return False


def _basket_date(data):
    if not isinstance(data, dict):
        return None
    for code, qty in data.items():
        if _norm(code) == DATE_META_CODE:
            return _int(qty)
    return None


def _basket_date_ok(data):
    return str(_basket_date(data)) == _today_compact()


def _norm(code):
    return str(code or "").split(".")[0]


def _to_qmt(code):
    c = _norm(code)
    if not c:
        return c
    if c.startswith(("110", "111", "113", "118", "132")):
        return c + ".SH"
    if c.startswith("12"):
        return c + ".SZ"
    if c.startswith(("4", "8")) or c.startswith("92"):
        return c + ".BJ"
    if c.startswith(("5", "6", "9")):
        return c + ".SH"
    if c.startswith(("0", "1", "2", "3")):
        return c + ".SZ"
    return c


def _is_cb(code):
    return _norm(code).startswith(("110", "111", "113", "118", "123", "127", "128"))


def _tick(code):
    if _is_cb(code) or _norm(code).startswith(("5", "15", "16", "18", "51")):
        return 0.001
    return 0.01


def _tick_price(code, price):
    p = _float(price)
    if p <= 0:
        return 0.0
    t = _tick(code)
    return round(round(p / t) * t, 3)


def _lot(code):
    return 10 if _is_cb(code) else 100


def _round_buy(code, qty):
    q = _int(qty)
    if q <= 0:
        return 0
    lot = _lot(code)
    if _is_cb(code):
        return (q + lot // 2) // lot * lot
    return q // lot * lot


def _read_basket_open(name):
    path = BASKET_DIR + "/" + name
    try:
        f = open(path, "r")
        text = f.read()
        f.close()
    except Exception as e:
        print("[EXEC] open_error %s %s" % (name, str(e)))
        return None
    parts = [x.strip() for x in text.replace("\n", "").replace("\r", "").split(",")
             if x.strip()]
    out = {}
    for i in range(0, len(parts) - 1, 2):
        out[parts[i]] = parts[i + 1]
    return out


def _basket_once(ContextInfo, name):
    if name in _BASKET_CACHE:
        return _BASKET_CACHE[name]
    data = _read_basket_open(name)
    if not data:
        print("[EXEC] open_fallback %s" % name)
        data = ContextInfo.load_stk_vol_list(BASKET_DIR, name)
    if data:
        # Do not cache a missing/empty basket: refresh can arrive later.
        _BASKET_CACHE[name] = data
    return data


def _split_target(data):
    if not isinstance(data, dict) or not data:
        return {}, False, False, None
    target = {}
    sentinel_qty = None
    for code, qty in data.items():
        c = _norm(code)
        if c == "511990":
            sentinel_qty = _int(qty)
            continue
        if c == DATE_META_CODE:
            continue
        q = _int(qty)
        if q > 0:
            target[c] = target.get(c, 0) + q
    if sentinel_qty is None or sentinel_qty < 1:
        return target, False, False, None
    expected = sentinel_qty - 1
    return target, len(target) == expected, True, expected


def _account():
    raw = get_trade_detail_data(ACCOUNT_ID, "stock", "account")
    a = raw[0] if raw else None
    if a is None:
        return {}
    return {
        "total": _float(_get(a, ["m_dBalance", "m_dTotalAsset", "total_assets"])),
        "cash": _float(_get(a, ["m_dAvailable", "cash"])),
        "market": _float(_get(a, ["m_dInstrumentValue", "market_value"])),
    }


def _positions():
    raw = get_trade_detail_data(ACCOUNT_ID, "stock", "position")
    out = {}
    for p in raw or []:
        code = _norm(_get(p, ["m_strInstrumentID", "m_strCode", "stock_code", "code"]))
        if not code:
            continue
        out[code] = {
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
        code = _norm(_get(o, ["m_strInstrumentID", "m_strCode", "stock_code", "code"]))
        if not code:
            continue
        total = _int(_get(o, ["m_nVolumeTotalOriginal", "shares"]))
        filled = _int(_get(o, ["m_nVolumeTraded", "filled"]))
        out[code] = out.get(code, 0) + max(0, total - filled)
    return out


def _dump_orders(codes):
    raw = get_trade_detail_data(ACCOUNT_ID, "stock", "order")
    for o in raw or []:
        code = _norm(_get(o, ["m_strInstrumentID", "m_strCode", "code"]))
        if code not in codes:
            continue
        print("[EXEC] order code=%s status=%s shares=%s filled=%s "
              "price=%s traded=%s flag=%s remark=%s" % (
                  code,
                  _int(_get(o, ["m_nOrderStatus", "status"])),
                  _int(_get(o, ["m_nVolumeTotalOriginal", "shares"])),
                  _int(_get(o, ["m_nVolumeTraded", "filled"])),
                  _float(_get(o, ["m_dLimitPrice", "price"])),
                  _float(_get(o, ["m_dTradedPrice", "traded_price"])),
                  _int(_get(o, ["m_nOffsetFlag", "direction"])),
                  str(_get(o, ["m_strRemark", "m_strUserOrderId", "remark"], ""))))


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
            print("[EXEC] market_data_error %s %s %s" % (q, period, str(e)))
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
        print("[EXEC] tick_error %s %s" % (q, str(e)))
    return 0.0


def _limit_band(code, is_st=False):
    c = _norm(code)
    if is_st:
        return 0.05
    if _is_cb(c):
        return 0.20
    if c.startswith(("30", "68")):
        return 0.20
    if c.startswith(("4", "8")) or c.startswith("92"):
        return 0.30
    return 0.10


def _limit_prices(ContextInfo, code):
    q = _to_qmt(code)
    d = None
    try:
        d = ContextInfo.get_instrumentdetail(q)
    except Exception as e:
        print("[EXEC] instrumentdetail_error %s %s" % (q, str(e)))
    if d is None:
        try:
            d = ContextInfo.get_instrumentdetail(_norm(q))
        except Exception:
            pass
    is_st = _bool(_get(d, ["IsST", "m_bIsST", "is_st"], False))
    up = _float(_get(d, ["UpStopPrice", "m_dUpStopPrice", "up_stop_price"]))
    down = _float(_get(d, ["DownStopPrice", "m_dDownStopPrice", "down_stop_price"]))
    if up > 0 and down > 0:
        return up, down, "detail"
    ref = _LAST_CLOSE.get(_norm(code), 0.0)
    source = "tick_ref"
    if ref <= 0:
        try:
            data = ContextInfo.get_market_data_ex(
                ["close"], [q], period="1d", count=2, subscribe=True)
            df = data.get(q) if isinstance(data, dict) else None
            ref = _prev_close_from_df(df) if df is not None else 0.0
            source = "ref_close"
        except Exception as e:
            print("[EXEC] prev_close_error %s %s" % (q, str(e)))
            ref = 0.0
    if ref > 0:
        band = _limit_band(code, is_st)
        return (_tick_price(code, ref * (1.0 + band)),
                _tick_price(code, ref * (1.0 - band)), source)
    return None, None, "missing"


def _date_ok():
    import time
    if EXEC_DATE == "AUTO":
        return time.strftime("%w") not in ("0", "6")
    return time.strftime("%Y-%m-%d") == EXEC_DATE


def _time_window_ok():
    import time
    t = time.strftime("%H%M%S")
    return TRADE_START <= t <= TRADE_END


def _risk_halt(acc):
    """Strategy-equity drawdown vs fixed 1M notional (ignore sim seed cash)."""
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


def _risk(code, qty, price, pos_mv, cash_nominal, halt):
    value = qty * price
    if value > MAX_ORDER:
        return False, "single_order>100k"
    if halt:
        return False, "drawdown_halt"
    if (pos_mv + value) / CAPITAL > MAX_SINGLE:
        return False, "single_position>5%"
    if cash_nominal < value * (1.0 + CASH_BUFFER):
        return False, "cash_insufficient"
    return True, "ok"


def exec_timer(ContextInfo):
    _roll_day()
    print("[EXEC] barpos=%s enabled=%s date=%s sent=%s failed=%s done=%s" %
          (ContextInfo.barpos, EXEC_ENABLED, _STATE.get("date"),
           len(_STATE.get("sent", {})), len(_STATE.get("failed", {})),
           _STATE.get("done", False)))
    acc = _account()
    pos = _positions()
    inflight = _inflight()
    print("[EXEC] account %s" % acc)
    print("[EXEC] positions %s" % pos)
    print("[EXEC] inflight %s" % inflight)

    if not _date_ok():
        print("[EXEC] outside_exec_date; no plan/order")
        return
    if not _time_window_ok():
        print("[EXEC] outside_trade_window; no plan/order")
        return
    if _STATE["done"]:
        print("[EXEC] done; no repeat")
        return

    data = _basket_once(ContextInfo, BASKET)
    target, complete, sentinel, expected = _split_target(data)
    print("[EXEC] basket complete=%s sentinel=%s expected_n=%s target_n=%s" %
          (complete, sentinel, expected, len(target)))
    if not complete:
        print("[EXEC] ABORT incomplete_basket")
        return
    if not _basket_date_ok(data):
        print("[EXEC] ABORT stale_basket_date got=%s expected=%s" %
              (_basket_date(data), _today_compact()))
        return

    _POS_CACHE.clear()
    _POS_CACHE.update(pos)
    total_mv = sum(v.get("mv", 0.0) for v in pos.values())
    cash_nominal = max(0.0, CAPITAL - total_mv)
    halt, halt_reason = _risk_halt(acc)
    print("[EXEC] capital=%.0f total_mv=%.0f cash_nominal=%.0f "
          "risk_equity=%s peak=%s dd=%.4f halt=%s %s" %
          (CAPITAL, total_mv, cash_nominal, _STATE.get("risk_equity"),
           _STATE.get("risk_peak_equity"), _float(_STATE.get("risk_dd", 0.0)),
           halt, halt_reason if halt else ""))

    # Target-level CB cap vs total 30/70 notional (70% CB sleeve).
    target_value = 0.0
    for code in target:
        p = _price_one(ContextInfo, code)
        if p > 0:
            target_value += target[code] * p
    print("[EXEC] target_value=%.0f pct_of_total=%.2f%%" %
          (target_value, target_value / TOTAL_CAPITAL * 100.0))
    if target_value / TOTAL_CAPITAL > MAX_CB_INDUSTRY:
        print("[EXEC] ABORT target_cb>70%%")
        return

    sell_plan, buy_plan, blocked = [], [], []
    # sells first: rotate out CB names not in target / above target
    for code in sorted(pos):
        if not _is_cb(code):
            continue
        key = code
        if key in _STATE["sent"] or key in _STATE["failed"]:
            continue
        vol = _int(pos.get(code, {}).get("volume", 0))
        if vol <= 0:
            continue
        tgt = _int(target.get(code, 0))
        if vol <= tgt:
            continue
        infl = _int(inflight.get(code, 0))
        if infl > 0:
            blocked.append((code, "SELL", "inflight_pending"))
            continue
        q = ((vol - tgt) // 10) * 10
        if q <= 0:
            continue
        can_use = _int(pos.get(code, {}).get("can_use", 0))
        if q > can_use:
            blocked.append((code, "SELL", "t1_can_use:%s<%s" % (can_use, q)))
            _STATE["failed"][code] = "t1_can_use"
            continue
        last = _price_one(ContextInfo, code)
        if last <= 0:
            blocked.append((code, "SELL", "no_price"))
            _STATE["failed"][code] = "no_price"
            continue
        up, down, source = _limit_prices(ContextInfo, code)
        if up is None:
            blocked.append((code, "SELL", "limit_missing"))
            _STATE["failed"][code] = "limit_missing"
            continue
        price = _tick_price(code, last * 0.98)
        if price <= down + 1e-9:
            blocked.append((code, "SELL", "limit_down"))
            _STATE["failed"][code] = "limit_down"
            continue
        if q * price > MAX_ORDER:
            blocked.append((code, "SELL", "single_order>100k"))
            _STATE["failed"][code] = "single_order>100k"
            continue
        print("[EXEC] SELL %s qty=%s last=%.3f price=%.3f limit_src=%s" %
              (code, q, last, price, source))
        sell_plan.append((code, q, price))
    # buys
    for code in sorted(target):
        key = code
        if key in _STATE["sent"] or key in _STATE["failed"]:
            continue
        if halt:
            blocked.append((code, "BUY", "drawdown_halt"))
            continue
        cur = pos.get(code, {}).get("volume", 0) + inflight.get(code, 0)
        tgt = target[code]
        if tgt <= cur:
            continue
        q = _round_buy(code, tgt - cur)
        if q <= 0:
            continue
        pos_mv = pos.get(code, {}).get("mv", 0.0)
        last = _price_one(ContextInfo, code)
        if last <= 0:
            print("[EXEC] SKIP %s no_price" % code)
            _STATE["failed"][code] = "no_price"
            continue
        up, down, source = _limit_prices(ContextInfo, code)
        if up is None:
            print("[EXEC] SKIP %s limit_data_missing" % code)
            _STATE["failed"][code] = "limit_missing"
            continue
        price = _tick_price(code, last * 1.02)
        if price >= up - 1e-9:
            print("[EXEC] SKIP %s limit_up up=%.3f price=%.3f" %
                  (code, up, price))
            _STATE["failed"][code] = "limit_up"
            continue
        ok, reason = _risk(code, q, price, pos_mv, cash_nominal, halt)
        print("[EXEC] BUY %s qty=%s last=%.3f price=%.3f value=%.0f limit_src=%s %s %s" %
              (code, q, last, price, q * price, source,
               "PASS" if ok else "BLOCK", reason))
        if not ok:
            _STATE["failed"][code] = reason
            continue
        buy_plan.append((code, q, price))
    orders = [("SELL", c, q, p) for c, q, p in sell_plan] + \
             [("BUY", c, q, p) for c, q, p in buy_plan]
    print("[EXEC] plan sells=%s buys=%s blocked=%s pending=%s" %
          (sell_plan, buy_plan, blocked, len(orders)))

    if not EXEC_ENABLED:
        print("[EXEC] disabled; no passorder")
        return
    if not orders:
        if blocked:
            # drawdown_halt / pending inflight blocks are not "done": retry
            # after the blocking condition clears (next tick or next day).
            print("[EXEC] waiting_blocked %s" % blocked)
        elif not inflight:
            _STATE["done"] = True
            print("[EXEC] all_sent_or_filled; done")
        else:
            print("[EXEC] waiting_inflight")
        _dump_orders(set(target) | set(pos))
        return

    import time
    for side, code, qty, price in orders[:MAX_PER_TICK]:
        uid = (("P2SELL" if side == "SELL" else "P2EXEC") + code
               + time.strftime("%H%M%S"))
        op = 24 if side == "SELL" else 23
        print("[EXEC] passorder %s %s qty=%s price=%.3f uid=%s" %
              (side, code, qty, price, uid))
        try:
            # run_time callback => immediate mode.
            passorder(op, 1101, ACCOUNT_ID, _to_qmt(code), 11,
                      price, qty, "P2_EXEC", 2, uid, ContextInfo)
            _STATE["sent"][code] = side
            print("[EXEC] passorder_returned; sent=%s" % code)
        except Exception as e:
            _STATE["failed"][code] = "passorder_error:%s" % str(e)
            print("[EXEC] passorder_error %s %s" % (code, str(e)))
    _dump_orders(set(target) | set(pos))


def init(ContextInfo):
    print("[EXEC] init")
    try:
        ContextInfo.set_account(ACCOUNT_ID)
        print("[EXEC] set_account ok")
    except Exception as e:
        print("[EXEC] set_account_error %s" % str(e))
    ContextInfo.run_time("exec_timer", "30nSecond", "2026-01-01 09:30:00", "SH")


def handlebar(ContextInfo):
    pass
