# coding: utf-8
"""P3 stock-leg pure planning layer (Python 3.6.8 compatible).

This is the stock analogue of p2_risk: no xtquant, no file IO, no orders.
It converts a stock target basket + positions into a dry-run plan:
T+1 sells, 100/200-share lots, 0.01 tick, limit-up/down, 5% single-name,
30% industry, 100k order cap and cash checks.

The model wrapper only prints this plan; it must never call passorder in
the P3 dry-run stage.
"""
import math
from typing import Any, Dict, Iterable, List, Optional, Tuple

MAX_ORDER_VALUE = 100000.0
MAX_SINGLE_POSITION = 0.05
MAX_INDUSTRY_POSITION = 0.30
CASH_BUFFER = 0.003
META_CODES = ("511990", "511991")
DATE_META_CODE = "511991"


def _num(v: Any, default: float = 0.0) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(x):
        return default
    return x


def _int(v: Any, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def norm_code(code: Any) -> str:
    text = str(code or "").strip().upper()
    if "." in text:
        text = text.split(".", 1)[0]
    if text.startswith(("SH", "SZ", "BJ")) and len(text) > 6:
        text = text[2:]
    return text.zfill(6) if text.isdigit() else text


def is_cb_or_fund(code: Any) -> bool:
    c = norm_code(code)
    return c.startswith(("110", "111", "113", "118", "123", "127", "128",
                         "132", "5", "15", "16", "18", "51"))


def is_stock(code: Any) -> bool:
    c = norm_code(code)
    if not c or is_cb_or_fund(c):
        return False
    return c.startswith(("0", "3", "4", "6", "8", "9"))


def lot_size(code: Any) -> int:
    return 200 if norm_code(code).startswith("688") else 100


def round_buy_qty(code: Any, qty: Any) -> int:
    q = _int(qty)
    if q <= 0:
        return 0
    lot = lot_size(code)
    return q // lot * lot


def round_sell_qty(code: Any, qty: Any, full_exit: bool = False) -> int:
    q = _int(qty)
    if q <= 0:
        return 0
    if full_exit:
        return q
    lot = lot_size(code)
    return q // lot * lot if q >= lot else 0


def tick_size(code: Any) -> float:
    return 0.01


def tick_price(code: Any, price: Any) -> float:
    p = _num(price)
    if p <= 0:
        return 0.0
    return round(round(p / 0.01) * 0.01, 2)


def limit_band(code: Any, is_st: bool = False) -> float:
    c = norm_code(code)
    if is_st:
        return 0.05
    if c.startswith(("30", "68")):
        return 0.20
    if c.startswith(("4", "8")) or c.startswith("92"):
        return 0.30
    return 0.10


def limit_prices(code: Any, ref: Any, is_st: bool = False) -> Optional[Dict[str, float]]:
    r = _num(ref)
    if r <= 0:
        return None
    b = limit_band(code, is_st)
    return {"up": r * (1 + b), "down": r * (1 - b), "band": b}


def split_order_qty(code: Any, qty: Any, price: Any,
                    max_value: float = MAX_ORDER_VALUE,
                    direction: str = "buy") -> List[int]:
    q, p, cap = _int(qty), _num(price), _num(max_value)
    if q <= 0 or p <= 0 or cap <= 0:
        return []
    max_q = int(cap / p)
    if max_q <= 0:
        return []
    if direction == "buy":
        q = round_buy_qty(code, q)
        lot = lot_size(code)
        max_q = max_q // lot * lot
        if q <= 0 or max_q <= 0:
            return []
    out, left = [], q
    while left > 0:
        take = min(left, max_q)
        out.append(take)
        left -= take
    return out


def parse_target(data: Any, expected_date: Optional[str] = None) -> Tuple[Dict[str, int], bool, str]:
    """Parse sentinel/count basket; reject any CB/fund code.

    expected_date (YYYYMMDD): when given, the basket must carry the date meta
    entry 511991 with the same value; missing/mismatched date fails closed.
    """
    if not isinstance(data, dict) or not data:
        return {}, False, "basket_missing_or_empty"
    target: Dict[str, int] = {}
    sentinel_qty = None
    date_value = None
    for code, qty in data.items():
        c = norm_code(code)
        if c == "511990":
            sentinel_qty = _int(qty)
            continue
        if c == DATE_META_CODE:
            date_value = _int(qty)
            continue
        q = _int(qty)
        if q <= 0:
            continue
        if not is_stock(c):
            return {}, False, "non_stock_code:%s" % c
        target[c] = target.get(c, 0) + q
    if sentinel_qty is None or sentinel_qty < 1:
        return {}, False, "sentinel_missing"
    if expected_date is not None:
        if date_value is None:
            return {}, False, "basket_date_missing"
        if str(date_value) != str(expected_date):
            return {}, False, "stale_basket_date:%s!=%s" % (
                date_value, expected_date)
    expected = sentinel_qty - 1
    if len(target) != expected:
        return {}, False, "target_count_mismatch:%s!=%s" % (len(target), expected)
    return target, True, "ok"


def _stock_positions(positions: Dict[str, Any]) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    out, warnings = {}, []
    for code, p in (positions or {}).items():
        c = norm_code(code)
        if not is_stock(c):
            continue
        vol = _int(p.get("volume", 0))
        can_use = _int(p.get("can_use", 0))
        if vol < 0:
            warnings.append("negative_volume_isolated:%s=%s" % (c, vol))
            vol, can_use = 0, 0
        out[c] = {
            "volume": max(0, vol),
            "can_use": max(0, can_use),
            "mv": max(0.0, _num(p.get("mv", 0.0))),
            "last": _num(p.get("last", 0.0)),
        }
    return out, warnings


def merge_targets(parts: Iterable[Tuple[Dict[str, int], bool, str]]) -> Tuple[Dict[str, int], bool, List[str]]:
    """Merge per-basket parsed targets (g0/g1).  Any incomplete basket fails.

    Duplicate codes are summed: the account target is the sum of group targets.
    """
    target: Dict[str, int] = {}
    errors: List[str] = []
    for part, complete, reason in parts:
        if not complete:
            errors.append(reason)
            continue
        for code, qty in part.items():
            target[code] = target.get(code, 0) + int(qty)
    return target, (len(errors) == 0), errors


def plan_orders(
    target: Dict[str, int],
    positions: Dict[str, Any],
    inflight: Optional[Dict[str, int]],
    prices: Dict[str, float],
    refs: Dict[str, float],
    industries: Dict[str, str],
    st_codes: Optional[Iterable[str]] = None,
    capital: float = 400000.0,
    halt: bool = False,
) -> Dict[str, Any]:
    """Build a dry-run plan.  No side effects, no orders."""
    pos, warnings = _stock_positions(positions)
    inflight = {norm_code(k): _int(v) for k, v in (inflight or {}).items()}
    st = set(norm_code(c) for c in (st_codes or []))
    total_mv = sum(p["mv"] for p in pos.values())
    cash = max(0.0, _num(capital) - total_mv)
    plan = {"buys": [], "sells": [], "blocked": [], "warnings": warnings,
            "cash_start": round(cash, 2), "stock_mv": round(total_mv, 2)}

    # sells first, so cash/industry assumptions are conservative
    for code in sorted(set(pos) | set(target)):
        cur = pos.get(code, {}).get("volume", 0) + inflight.get(code, 0)
        cur = max(0, cur)
        tgt = max(0, _int(target.get(code, 0)))
        if cur <= tgt:
            continue
        full = tgt == 0
        q = round_sell_qty(code, cur - tgt, full_exit=full)
        if q <= 0:
            continue
        px = tick_price(code, prices.get(code) or pos.get(code, {}).get("last", 0))
        if px <= 0:
            plan["blocked"].append({"code": code, "side": "SELL", "reason": "no_price"})
            continue
        can_use = pos.get(code, {}).get("can_use", 0)
        if q > can_use:
            plan["blocked"].append({"code": code, "side": "SELL",
                                    "reason": "t1_can_use:%s<%s" % (can_use, q)})
            continue
        lim = limit_prices(code, refs.get(code), code in st)
        if lim is None:
            plan["blocked"].append({"code": code, "side": "SELL", "reason": "limit_ref_missing"})
            continue
        if px <= lim["down"] + 1e-9:
            plan["blocked"].append({"code": code, "side": "SELL", "reason": "limit_down"})
            continue
        chunks = split_order_qty(code, q, px, direction="sell")
        if not chunks:
            plan["blocked"].append({"code": code, "side": "SELL", "reason": "order_cap"})
            continue
        plan["sells"].append({"code": code, "shares": q, "chunks": chunks,
                              "price": px, "full_exit": full})
        cash += q * px

    if halt:
        # B 案: drawdown halt stops new buys; existing positions can still exit.
        plan["blocked"].append({"code": "*", "side": "BUY",
                                "reason": "drawdown_halt"})
        plan["cash_end"] = round(cash, 2)
        return plan

    # buys
    industry_mv: Dict[str, float] = {}
    for c, p in pos.items():
        ind = industries.get(c)
        if ind:
            industry_mv[ind] = industry_mv.get(ind, 0.0) + p["mv"]
    for code, tgt in target.items():
        tgt = max(0, _int(tgt))
        cur = max(0, pos.get(code, {}).get("volume", 0) + inflight.get(code, 0))
        q = round_buy_qty(code, tgt - cur)
        if q <= 0:
            continue
        px = tick_price(code, prices.get(code) or pos.get(code, {}).get("last", 0))
        if px <= 0:
            plan["blocked"].append({"code": code, "side": "BUY", "reason": "no_price"})
            continue
        lim = limit_prices(code, refs.get(code), code in st)
        if lim is None:
            plan["blocked"].append({"code": code, "side": "BUY", "reason": "limit_ref_missing"})
            continue
        if px >= lim["up"] - 1e-9:
            plan["blocked"].append({"code": code, "side": "BUY", "reason": "limit_up"})
            continue
        ind = industries.get(code)
        if not ind:
            plan["blocked"].append({"code": code, "side": "BUY", "reason": "industry_missing"})
            continue
        max_single_value = _num(capital) * MAX_SINGLE_POSITION
        if pos.get(code, {}).get("mv", 0.0) + q * px > max_single_value + 1e-6:
            plan["blocked"].append({"code": code, "side": "BUY", "reason": "single_5pct"})
            continue
        cur_ind = industry_mv.get(ind, 0.0)
        if cur_ind + q * px > _num(capital) * MAX_INDUSTRY_POSITION + 1e-6:
            plan["blocked"].append({"code": code, "side": "BUY", "reason": "industry_30pct"})
            continue
        chunks = split_order_qty(code, q, px, direction="buy")
        if not chunks:
            plan["blocked"].append({"code": code, "side": "BUY", "reason": "order_cap"})
            continue
        # cash cap across chunks
        affordable = []
        for ch in chunks:
            need = ch * px * (1 + CASH_BUFFER)
            if cash >= need:
                affordable.append(ch)
                cash -= ch * px
            else:
                break
        if not affordable:
            plan["blocked"].append({"code": code, "side": "BUY", "reason": "cash"})
            continue
        if sum(affordable) < q:
            plan["warnings"].append("cash_partial:%s:%s/%s" % (code, sum(affordable), q))
        plan["buys"].append({"code": code, "shares": sum(affordable),
                             "chunks": affordable, "price": px, "industry": ind})
        industry_mv[ind] = cur_ind + sum(affordable) * px
    plan["cash_end"] = round(cash, 2)
    return plan
