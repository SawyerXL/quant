"""
短债现金管理（2026-09-04，队列#4 现金→短债的执行层升级）。

规则(简单稳健版):
  - 档位≤0.5: 闲置现金买入短融ETF(511360, tick 0.001, 几乎无回撤
    实测2019-2026最大回撤-1.1%/年化2.17%)
  - 档位>0.5: 全部ETF持仓卖回现金(股票买入需要现金时自动腾挪)
  - 仅在调仓日/档位切换日执行, 阈值2万以下不动(省摩擦)
回测量化(部署口径pool30×50万lot约束): +0.07pp年化, 回撤-0.26pp
——量级低于队列预估的0.2~0.4pp, 诚实标注; 熊市档现金占比越高增益越大。
用法: python scripts/cash_sweep.py [--dry-run] [--allow-legacy-exec]
安全状态(2027-01-02 审计): 旧外部 xtquant 链已冻结, 默认拒绝真实下单;
仅 --dry-run 只读预览, 或显式 --allow-legacy-exec 才允许旧链执行。
"""
import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

from loguru import logger
from monitoring.alerts import send_alert
from config.settings import MAX_SINGLE_ORDER_VALUE

BOND_ETF = "511360"
BOND_TICK = 0.001
MIN_AMOUNT = 20_000          # 2万以下不折腾
STOCK_CAPITAL = 300_000      # 30/70: 股票腿名义30万 (cash_sweep 属股票腿现金管理)


def _live_ref():
    """无持仓时取 511360 实时价(新浪), 失败回退昨收估算。

    2026-09-08 补: 硬编码113.9在市场上行时限价×1.002挂不住——
    9/7 下单价 114.128 与实时价脱节是当日废单的诱因之一(T+1资金
    未到账是主因, 已由资金前置检查拦截)。
    """
    try:
        import requests
        r = requests.get(
            "http://hq.sinajs.cn/list=sh511360",
            headers={"Referer": "https://finance.sina.com.cn"}, timeout=3)
        parts = r.text.split('"')[1].split(",")
        cur = float(parts[3]) if len(parts) > 3 and parts[3] else 0.0
        if cur > 0:
            return cur
    except Exception:
        pass
    return 113.9


def _sell_qty(bond_shares, bond_held, target, ref, tier):
    """本次应卖总量（100份整数倍）：tier>0.5 清空；否则只卖超额。"""
    if bond_shares <= 0 or ref <= 0:
        return 0
    if tier > 0.5:
        return int(bond_shares)
    excess = float(bond_held) - float(target)
    if excess <= 0:
        return 0
    qty = int((excess / float(ref)) / 100) * 100
    return max(0, min(int(bond_shares), qty))


def _split_orders(qty, price, max_value=MAX_SINGLE_ORDER_VALUE):
    """把一笔总量拆成每笔金额≤max_value的100份整数倍订单（单笔10万红线）。"""
    if qty <= 0 or price <= 0 or max_value <= 0:
        return []
    lot = 100
    total_lots = int(qty // lot)
    cap_lots = int(max_value // (float(price) * lot))
    if total_lots <= 0 or cap_lots <= 0:
        return []
    out = []
    while total_lots > 0:
        take = min(total_lots, cap_lots)
        out.append(take * lot)
        total_lots -= take
    return out


def _ceil_tick(price):
    return math.ceil(float(price) * 1000.0) / 1000.0


def _get_tier():
    """当前档位(读最近一组信号的position_ratio, 两组一致)。"""
    for g in ("g0", "g1"):
        p = Path(f"data_store/meta/signal_a_{g}.json")
        if p.exists():
            try:
                return float(json.loads(p.read_text(encoding="utf-8"))
                             .get("position_ratio", 1.0))
            except Exception:
                continue
    return 1.0


def main(dry_run: bool, allow_exec: bool = False) -> int:
    if not dry_run and not allow_exec:
        logger.error("[cash_sweep] 旧外部执行链已冻结，默认拒绝下单；"
                     "如需只读预览用 --dry-run，显式执行需 --allow-legacy-exec")
        return 2
    from execution.qmt_client import get_client
    c = get_client()
    tier = _get_tier()
    pos = c.get_positions()
    bond_held = sum(v.get("market_value", 0)
                    for k, v in pos.items()
                    if str(k).split(".")[0] == BOND_ETF)
    bond_shares = sum(v.get("volume", 0)
                      for k, v in pos.items()
                      if str(k).split(".")[0] == BOND_ETF)
    # 股票市值(排除转债+债券ETF)
    cb_p = ("110", "111", "113", "118", "123", "127", "128")
    stock_mv = sum(v.get("market_value", 0) for k, v in pos.items()
                   if str(k).split(".")[0][:3] not in cb_p
                   and str(k).split(".")[0] != BOND_ETF)

    if tier > 0.5:
        target = 0.0                      # 高仓位: 现金全留
    else:
        target = STOCK_CAPITAL * (1 - tier)   # 档位现金升级为短债
    target = max(0.0, min(target, STOCK_CAPITAL * 0.7))

    delta = target - bond_held
    # 分批建仓(spec §7 2d: 单日新增敞口≤20万)——首次建仓50万分3天。
    # 例外(2026-09-06 定案): bear清仓日(tier≤0.3)现金一次性全进短债——
    # 分批规则防的是"新增风险敞口"突变, 现金→短债(波动0.7%)是低风险
    # 资产切换不适用; 且80万裸现金零收益空转5天无意义
    MAX_PER_RUN = 200_000
    if delta > MAX_PER_RUN and tier > 0.3:
        logger.info(f"[cash_sweep] 分批: 本次买入封顶{MAX_PER_RUN:,.0f} "
                    f"(总缺口{delta:,.0f})")
        delta = MAX_PER_RUN
    elif delta > MAX_PER_RUN and tier <= 0.3:
        logger.info(f"[cash_sweep] bear清仓日: 一次性配置{delta:,.0f} "
                    f"(豁免分批, 短债为低风险资产切换)")
    if abs(delta) < MIN_AMOUNT and not (tier > 0.5 and bond_held > 0):
        logger.info(f"[cash_sweep] tier={tier} 债券持仓{bond_held:,.0f} "
                    f"目标{target:,.0f} 差{delta:+,.0f} < {MIN_AMOUNT} 不动")
        return 0

    msg = f"[cash_sweep] tier={tier:.0%} 债券{bond_held:,.0f}→目标{target:,.0f}"
    if delta > 0:
        # 买入短融ETF: 参考价=持仓现价, 无持仓取实时价(2026-09-08)
        ref = bond_held / bond_shares if bond_shares else _live_ref()
        qty = int(delta / ref / 100) * 100   # ETF一手100份
        if qty <= 0:
            return 0
        buy_orders = _split_orders(qty, _ceil_tick(ref * 1.002))
        if dry_run:
            logger.info(f"{msg} [DRY] 拟买{qty}份 @~{ref:.3f} 分{len(buy_orders)}笔 {buy_orders}")
            return 0
        # 可用资金前置检查(2026-09-07 教训: 清仓卖出资金T+1到账, 当日可用
        # 不足→下单必废单。事前查可用资金跳过, 优于事后查废单补救)
        acct = c.get_account_info() or {}
        avail = float(acct.get("cash", 0) or 0)
        need = qty * ref * 1.002
        if avail < need * 1.005:
            send_alert(f"{msg}\n⏸️ 可用资金不足(可用{avail:,.0f} < 需{need:,.0f})"
                       f" 跳过本次扫货——若为清仓次日T+1场景, 明日自动重跑即成交",
                       level="warning")
            logger.warning(f"可用资金不足: {avail:,.0f} < {need:,.0f}")
            return 0
        placed = []
        for q in buy_orders:
            oid = c.place_order(BOND_ETF, "buy", q, ref * 1.002)
            logger.info(f"{msg} 买入{q}份 → {oid}")
            placed.append((q, oid))
        # 废单/未成交检查(2026-09-07 教训: 9/7 70万扫货单废单静默失败,
        # 根因T+1资金未到账)——对齐 fetch_and_execute 的 status 57 告警纪律
        import time as _t
        _t.sleep(5)
        todo = {x.get("order_id"): x for x in (c.get_today_orders() or [])}
        bad = []
        for q, oid in placed:
            o = todo.get(oid)
            st = o.get("status") if o else None
            if st is None or st != 56:
                bad.append(f"{oid}(qty={q},status={st})")
        if bad:
            send_alert(f"{msg}\n🔴 {BOND_ETF} 买入未成交/异常: "
                       f"{', '.join(bad)} (57=废单, 常见: 资金未到账T+1/价位)",
                       level="error")
            return 0
        send_alert(f"{msg}\n买入 {BOND_ETF} {qty}份（{len(placed)}笔）✅已成交")
    else:
        ref = (bond_held / bond_shares if bond_shares else _live_ref())
        qty = _sell_qty(bond_shares, bond_held, target, ref, tier)
        if qty <= 0:
            logger.info(f"{msg} 可卖数量 0，不动")
            return 0
        sell_orders = _split_orders(qty, _ceil_tick(ref * 0.998))
        if dry_run:
            logger.info(f"{msg} [DRY] 拟卖{qty}份 分{len(sell_orders)}笔 {sell_orders}")
            return 0
        placed = []
        for q in sell_orders:
            oid = c.place_order(BOND_ETF, "sell", q, ref * 0.998)
            logger.info(f"{msg} 卖出{q}份 → {oid}")
            placed.append((q, oid))
        send_alert(f"{msg}\n卖出 {BOND_ETF} {qty}份（{len(placed)}笔）")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--allow-legacy-exec", action="store_true")
    _args = ap.parse_args()
    raise SystemExit(main(_args.dry_run, _args.allow_legacy_exec))
