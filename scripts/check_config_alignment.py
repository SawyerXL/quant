"""
配置一致性检查（2026-09-08 建，第零道闸门第四项）——引擎回测配置 vs
实盘信号参数 vs spec 定案 的逐参数对齐。教训: TP 三方漂移(引擎 25/50、
spec v3 30/60、实盘 v4 30/45全清+兜底)——回测测的不是实盘在跑的东西,
且不报错、数字合理、能通过所有闸门。任何回测结论引用前须声明已对齐。
用法: python scripts/check_config_alignment.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

# 引擎默认(回测实际使用的 DEFAULT_CONFIG, 非类默认)
from backtest_config import DEFAULT_CONFIG
ENGINE = DEFAULT_CONFIG

# 实盘信号参数(daily_signal_a_v2 常量)
import daily_signal_a_v2 as sig
import run_backtest_a2 as rba
LIVE = {
    "pool_size": getattr(sig, "N_HOLDINGS", None),
    "max_vol20": getattr(sig, "MAX_VOL20", None),
    "ma10_exit_days": getattr(sig, "MA10_EXIT_DAYS", None),
    # 2026-09-24 补: 档位平移常量在 run_backtest_a2(信号链 import 其 get_position_ratio)
    # ——此前实盘侧 None=检查器盲区(查不到≠对齐, 闸门七同型)。commission 不在此
    # 比对: 引擎 0.0013=双边佣金+印花+滑点打包口径, 实盘 COMMISSION_RATE=万2.5
    # 仅是佣金单项, 数值不可比(实测成本归 measure_execution_costs 18bp 裁决管)。
    "ma200_thresh_shift": getattr(rba, "MA200_THRESH_SHIFT", None),
}

# spec 定案口径(qmt_strategy_spec 手动登记, 改动须过参数三件套)
SPEC = {
    "pool_size": 30,
    "max_vol20": 5.0,
    "ma10_exit_days": 4,
    "take_profit_1": 0.30,   # v3 定案 +30%
    "take_profit_2": 0.60,   # v3 定案 +60%
    "ma200_thresh_shift": -0.03,
    "commission": 0.0013,
}


# 资金口径(2026-10-23 补): 实盘链多个脚本各写一份资金常量，切换时漏改一个
# 就会"信号按40万下、NAV按100万算"——不报错、数字合理，与 TP 三方漂移同型。
# 内部一致性(各常量互等)永远强制；所有声明计划均强制对齐（2027-01-02 审计:
# 旧逻辑只对 live100w 强制，live100w_30_70 不对齐也能 PASS）。
CAPITAL_PLAN = "live100w_30_70"
PLANS = {"sim160w": {"stock": 1_000_000, "cb": 600_000},
         "live100w": {"stock": 400_000, "cb": 600_000},
         "live100w_30_70": {"stock": 300_000, "cb": 700_000}}
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _const(path: str, name: str):
    """读模块级字面量常量(不 import, 避免副作用/重依赖)。"""
    import ast
    p = Path(path)
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    try:
        tree = ast.parse(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    try:
                        return ast.literal_eval(node.value)
                    except Exception:
                        return None
    return None


def capital_alignment_issues():
    """资金/风控常量漂移清单；空列表=对齐。

    所有已声明的计划都强制对齐（不再只对 live100w 生效）：信号、NAV、
    cash_sweep、风控预检和 QMT 内置执行模型共用同一口径，任何一处漂移
    都必须在篮子同步/交易前 fail-closed。
    """
    issues = []
    gc = _const("scripts/daily_signal_a_grouped.py", "GROUP_CAPITAL")
    groups = _const("scripts/daily_signal_a_grouped.py", "GROUPS")
    cb = _const("scripts/cb_signal.py", "CB_CAPITAL")
    nstock = _const("scripts/qmt_nav_track.py", "NOTIONAL")
    ncb = _const("scripts/qmt_nav_track.py", "NOTIONAL_CB")
    cash = _const("scripts/cash_sweep.py", "STOCK_CAPITAL")
    stock_total = (gc * len(groups)
                   if isinstance(gc, (int, float))
                   and isinstance(groups, dict) and groups else None)

    stock_vals = [stock_total, nstock, cash]
    if any(v is None for v in stock_vals):
        issues.append("stock capital constant missing: grouped=%r nav=%r cash=%r"
                      % (stock_total, nstock, cash))
    elif len(set(stock_vals)) != 1:
        issues.append("stock capital inconsistent: grouped=%r nav=%r cash=%r"
                      % (stock_total, nstock, cash))
    if cb is None or ncb is None:
        issues.append("CB capital constant missing: cb_signal=%r nav=%r"
                      % (cb, ncb))
    elif cb != ncb:
        issues.append("CB capital inconsistent: cb_signal=%r nav=%r" % (cb, ncb))

    plan = PLANS.get(CAPITAL_PLAN)
    if not isinstance(plan, dict):
        issues.append("unknown CAPITAL_PLAN=%r" % (CAPITAL_PLAN,))
        return issues
    if stock_total != plan["stock"]:
        issues.append("stock plan mismatch: actual=%r plan[%s]=%r"
                      % (stock_total, CAPITAL_PLAN, plan["stock"]))
    if cb != plan["cb"]:
        issues.append("CB plan mismatch: actual=%r plan[%s]=%r"
                      % (cb, CAPITAL_PLAN, plan["cb"]))
    total = plan["stock"] + plan["cb"]
    # 下游实盘/执行载体同口径（2027-01-02 审计 F1/F3）
    checks = [
        ("daily_signal_a_v2 TRACK_A_CAPITAL",
         _const("scripts/daily_signal_a_v2.py", "TRACK_A_CAPITAL"),
         plan["stock"]),
        ("cb_rebalance_preview CB_CAPITAL",
         _const("scripts/cb_rebalance_preview.py", "CB_CAPITAL"), plan["cb"]),
        ("risk_precheck STOCK_CAPITAL",
         _const("scripts/risk_precheck.py", "STOCK_CAPITAL"), plan["stock"]),
        ("risk_precheck CB_CAPITAL",
         _const("scripts/risk_precheck.py", "CB_CAPITAL"), plan["cb"]),
        ("risk_precheck TOTAL_CAPITAL",
         _const("scripts/risk_precheck.py", "TOTAL_CAPITAL"), total),
        ("P3_STOCK_EXEC CAPITAL",
         _const("qmt_builtin/model_p3_stock_execute_ready.py", "CAPITAL"),
         plan["stock"]),
        ("P3_STOCK_EXEC TOTAL_CAPITAL",
         _const("qmt_builtin/model_p3_stock_execute_ready.py", "TOTAL_CAPITAL"),
         total),
        ("P3_STOCK_EXEC MAX_DRAWDOWN",
         _const("qmt_builtin/model_p3_stock_execute_ready.py", "MAX_DRAWDOWN"),
         0.15),
        ("P2_CB_EXEC CAPITAL",
         _const("qmt_builtin/model_p2_cb_execute_ready.py", "CAPITAL"),
         plan["cb"]),
        ("P2_CB_EXEC TOTAL_CAPITAL",
         _const("qmt_builtin/model_p2_cb_execute_ready.py", "TOTAL_CAPITAL"),
         total),
        ("P2_CB_EXEC MAX_DRAWDOWN",
         _const("qmt_builtin/model_p2_cb_execute_ready.py", "MAX_DRAWDOWN"),
         0.15),
        ("P2_CB_EXEC MAX_ORDER",
         _const("qmt_builtin/model_p2_cb_execute_ready.py", "MAX_ORDER"),
         100_000.0),
    ]
    for label, actual, expected in checks:
        if actual is None:
            issues.append("%s missing" % label)
        elif actual != expected:
            issues.append("%s=%r expected %r" % (label, actual, expected))
    return issues


def capital_section() -> bool:
    gc = _const("scripts/daily_signal_a_grouped.py", "GROUP_CAPITAL")
    groups = _const("scripts/daily_signal_a_grouped.py", "GROUPS") or {}
    cb = _const("scripts/cb_signal.py", "CB_CAPITAL")
    nstock = _const("scripts/qmt_nav_track.py", "NOTIONAL")
    ncb = _const("scripts/qmt_nav_track.py", "NOTIONAL_CB")
    cash = _const("scripts/cash_sweep.py", "STOCK_CAPITAL")
    stock_total = gc * len(groups) if gc and groups else None

    def fmt(v):
        return f"{v:,.0f}" if isinstance(v, (int, float)) else "?"

    print("\n资金口径(实盘链):")
    print(f"  {'grouped GROUP_CAPITAL×组数':<30}{fmt(stock_total):>12}")
    print(f"  {'nav_track NOTIONAL':<30}{fmt(nstock):>12}")
    print(f"  {'cash_sweep STOCK_CAPITAL':<30}{fmt(cash):>12}")
    print(f"  {'CB: cb_signal / nav_track':<30}{fmt(cb):>7} / {fmt(ncb)}")
    plan = PLANS.get(CAPITAL_PLAN)
    if isinstance(plan, dict):
        print(f"  声明计划 {CAPITAL_PLAN}: 股票{plan['stock']:,} + CB{plan['cb']:,}")
    issues = capital_alignment_issues()
    if issues:
        print("  ❌ 资金/执行常量未对齐:")
        for issue in issues:
            print(f"    - {issue}")
        return False
    print(f"  资金/执行常量全部对齐 ✅ (计划 {CAPITAL_PLAN})")
    return True


def main():
    rows = []
    for key in sorted(set(list(ENGINE.to_dict().keys()) + list(LIVE.keys()) + list(SPEC.keys()))):
        if key in ("enable_stops", "enable_ma10_exit", "enable_take_profit"):
            continue  # 开关类单独登记(TP已关)
        e = getattr(ENGINE, key, None)
        l = LIVE.get(key)
        s = SPEC.get(key)
        # 只报关键决策参数(其余引擎内部参数不比对)
        if s is None and l is None:
            continue
        aligned = (e == s == l) if (e is not None and s is not None and l is not None) else None
        rows.append((key, e, l, s, aligned))

    print(f"{'参数':<22}{'引擎':>10}{'实盘':>10}{'spec':>10}  状态")
    bad = 0
    for key, e, l, s, aligned in rows:
        mark = "✅" if aligned else ("—" if aligned is None else "❌ 漂移")
        if aligned is False:
            bad += 1
        print(f"{key:<22}{str(e):>10}{str(l):>10}{str(s):>10}  {mark}")
    print(f"\n漂移项: {bad}")

    # 调仓日程一致性(2026-10-19 日程三原则裁定 b: 统一来源)
    try:
        from data.storage import load_meta
        from daily_signal_a_v2 import is_rebalance_day as _live
        from run_backtest_a2 import _make_rebal_dates as _a2
        from backtest_engine import make_rebal_dates as _eng
        cal = sorted(load_meta("trade_calendar")["trade_date"].astype(str).tolist())
        live_days = [d for d in cal if _live(d, cal)]
        a2_days = [d for d in _a2(cal, "biweekly") if d in set(cal)]
        eng_days = [d for d in _eng(cal, "biweekly") if d in set(cal)]
        sched_ok = live_days == a2_days == eng_days
        print(f"调仓日程: 实盘/A2/引擎 三处{'一致 ✅' if sched_ok else '不一致 ❌'}"
              f" (各 {len(live_days)}/{len(a2_days)}/{len(eng_days)} 个)")
        if not sched_ok:
            bad += 1
    except Exception as e:
        print(f"调仓日程检查失败: {e}")
    # 分组信号日程(2026-10-23): 10-19 统一漏掉的第四条实现
    try:
        import daily_signal_a_grouped as _grp
        from rebalance_schedule import biweekly_dates as _bd
        from data.storage import load_meta as _lm
        _cal = sorted(_lm("trade_calendar")["trade_date"].astype(str).tolist())
        _base = [d for d in _cal if _grp._is_base_rebalance_day(d, _cal)]
        _canon = [d for d in _cal if d in set(_bd(_cal))]
        _grp_ok = _base == _canon
        print(f"分组信号日程: 与唯一日程{'一致 ✅' if _grp_ok else '不一致 ❌'}"
              f" (各 {len(_base)}/{len(_canon)} 个)")
        if not _grp_ok:
            bad += 1
    except Exception as e:
        print(f"分组信号日程检查失败: {e}")
        bad += 1
    # 开关类登记(2026-09-08: 实盘TP已关)
    print("开关: 实盘 TP_ENABLED=False (2026-09-08 关闭, 见§6.9深夜复核②)")
    if not capital_section():
        bad += 1
    if bad:
        from monitoring.alerts import send_alert
        send_alert(f"配置一致性检查: {bad} 项漂移——引擎/实盘/spec 或资金常量"
                   f"未对齐, 任何引用回测结论前必须先修复(见上方 diff)",
                   level="warning")
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
