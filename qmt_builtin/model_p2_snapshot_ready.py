#coding:gbk
# QMT built-in read-only account snapshot. NO passorder. NO file writes.
# Prints one compact JSON line every 30 seconds:
#   QMT_SNAPSHOT {"ts":...,"account":...,"positions":...,"orders":...}
# Linux reads the QMT log over SSH and parses the last line. This is the
# read-only bridge for P3 health/FWD-002 because model-trading sandbox
# forbids standard open() writes.

ACCOUNT_ID = "80008641"
SNAPSHOT_ENABLED = True
ACCOUNT_DEBUG_ALL = False  # set True only for one-off reconciliation diagnosis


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


def _norm(code):
    return str(code or "").split(".")[0]


def _round(v, n):
    try:
        return round(float(v), n)
    except Exception:
        return 0.0


def _opt_round(v, n):
    if v is None:
        return None
    try:
        return round(float(v), n)
    except Exception:
        return None


def _account():
    raw = get_trade_detail_data(ACCOUNT_ID, "stock", "account")
    a = raw[0] if raw else None
    if a is None:
        return {}
    out = {
        "total": _round(_get(a, ["m_dBalance", "m_dTotalAsset", "total_assets"]), 2),
        "cash": _round(_get(a, ["m_dAvailable", "cash"]), 2),
        "market": _round(_get(a, ["m_dInstrumentValue", "market_value"]), 2),
        # extra raw fields for middle-office 45.14 cash/total reconciliation
        "asset_balance": _opt_round(_get(a, ["m_dAssetBalance"]), 2),
        "balance": _opt_round(_get(a, ["m_dBalance"]), 2),
        "frozen_cash": _opt_round(_get(a, ["m_dFrozenCash"]), 2),
        "frozen_commission": _opt_round(_get(a, ["m_dFrozenCommission"]), 2),
        "position_profit": _opt_round(_get(a, ["m_dPositionProfit"]), 2),
        # 45.14/43.88 recon: settlement / wait / cross-check fields (read-only)
        "buy_wait_money": _opt_round(_get(a, ["m_dBuyWaitMoney"]), 2),
        "sell_wait_money": _opt_round(_get(a, ["m_dSellWaitMoney"]), 2),
        "entrust_asset": _opt_round(_get(a, ["m_dEntrustAsset"]), 2),
        "assure_asset": _opt_round(_get(a, ["m_dAssureAsset"]), 2),
        "total_debit": _opt_round(_get(a, ["m_dTotalDebit"]), 2),
        "fetch_balance": _opt_round(_get(a, ["m_dFetchBalance"]), 2),
        "commission": _opt_round(_get(a, ["m_dCommission", "m_dComission"]), 2),
        "curr_margin": _opt_round(_get(a, ["m_dCurrMargin"]), 2),
        "pre_balance": _opt_round(_get(a, ["m_dPreBalance"]), 2),
        "init_balance": _opt_round(_get(a, ["m_dInitBalance"]), 2),
        "frozen_margin": _opt_round(_get(a, ["m_dFrozenMargin"]), 2),
        "stock_value": _opt_round(_get(a, ["m_dStockValue"]), 2),
        "fund_value": _opt_round(_get(a, ["m_dFundValue"]), 2),
        "loan_value": _opt_round(_get(a, ["m_dLoanValue"]), 2),
        "today_buy_balance": _opt_round(_get(a, ["m_dTodayBuyBalance"]), 2),
        "today_sell_balance": _opt_round(_get(a, ["m_dTodaySellBalance"]), 2),
        "cash_in": _opt_round(_get(a, ["m_dCashIn"]), 2),
    }
    if ACCOUNT_DEBUG_ALL:
        dbg = {}
        try:
            for name in dir(a):
                if not name.startswith("m_"):
                    continue
                try:
                    v = getattr(a, name)
                except Exception:
                    continue
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    dbg[name] = round(float(v), 4)
            out["all_numeric"] = dbg
        except Exception as e:
            out["all_numeric_error"] = str(e)[:120]
    return out


def _positions():
    raw = get_trade_detail_data(ACCOUNT_ID, "stock", "position")
    out = {}
    for p in raw or []:
        code = _norm(_get(p, ["m_strInstrumentID", "m_strCode", "stock_code", "code"]))
        if not code:
            continue
        out[code] = [
            _int(_get(p, ["m_nVolume", "volume"])),
            _int(_get(p, ["m_nCanUseVolume", "can_use_volume"])),
            _round(_get(p, ["m_dOpenPrice", "cost_price"]), 4),
            _round(_get(p, ["m_dMarketValue", "market_value"]), 2),
            _round(_get(p, ["m_dLastPrice", "m_dStockLastPrice"]), 4),
        ]
    return out


def _orders():
    raw = get_trade_detail_data(ACCOUNT_ID, "stock", "order")
    out = []
    for o in raw or []:
        code = _norm(_get(o, ["m_strInstrumentID", "m_strCode", "code"]))
        if not code:
            continue
        out.append([
            code,
            _int(_get(o, ["m_nOrderStatus", "status"])),
            _int(_get(o, ["m_nVolumeTotalOriginal", "shares"])),
            _int(_get(o, ["m_nVolumeTraded", "filled"])),
            _round(_get(o, ["m_dLimitPrice", "price"]), 4),
            _round(_get(o, ["m_dTradedPrice", "traded_price"]), 4),
            _int(_get(o, ["m_nOffsetFlag", "direction"])),
            str(_get(o, ["m_strRemark", "m_strUserOrderId", "remark"], "")),
        ])
    return out


def snapshot_timer(ContextInfo):
    import json
    import time
    if not SNAPSHOT_ENABLED:
        print("[SNAPSHOT] disabled")
        return
    payload = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "account": _account(),
        "positions": _positions(),
        "orders": _orders(),
    }
    # One line, ASCII-only JSON; Linux parses QMT_SNAPSHOT <json>.
    print("QMT_SNAPSHOT " + json.dumps(
        payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")))


def init(ContextInfo):
    print("[SNAPSHOT] init")
    try:
        ContextInfo.set_account(ACCOUNT_ID)
        print("[SNAPSHOT] set_account ok")
    except Exception as e:
        print("[SNAPSHOT] set_account_error %s" % str(e))
    ContextInfo.run_time("snapshot_timer", "30nSecond", "2026-01-01 09:30:00", "SH")


def handlebar(ContextInfo):
    pass
