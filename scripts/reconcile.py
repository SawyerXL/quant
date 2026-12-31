"""
持仓对账脚本：比较 QMT 实际持仓 vs 信号文件目标持仓。

用法：
    python scripts/reconcile.py              # 对账 Track A（优先读离线持仓文件）
    python scripts/reconcile.py --track b   # 对账 Track B
    python scripts/reconcile.py --dry       # 只读，不写任何文件

离线对账（Linux上运行）：
    1. 主路径：QMT 内置 model_p2_snapshot_ready.py 日志 → 解析为
       logs/qmt_snapshot_latest.json（scripts/qmt_snapshot_from_log.py）
    2. 历史回退：Windows export_qmt_positions.py 推送
       logs/qmt_positions_latest.json（外部链已冻结，仅作回退）
    3. 在 Linux 运行: python scripts/reconcile.py
"""
import argparse
import json
import sys
from datetime import datetime, date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from loguru import logger
from monitoring.alerts import send_alert

SIGNAL_A    = Path("data_store/meta/signal_a_latest.json")
SIGNAL_B    = Path("data_store/meta/signal_b_latest.json")
QMT_POS_FILE = Path("logs/qmt_positions_latest.json")
BUILTIN_SNAPSHOT_FILE = Path("logs/qmt_snapshot_latest.json")

# track_a 持仓范围 = 股票(6/0/3开头); CB与511360是独立腿, 不在对账范围
CB_PREFIXES = ("110", "111", "113", "118", "123", "127", "128")


def load_signal(track: str) -> dict:
    """分组口径(2026-09-08): 摊平部署后 track_a 执行端读 g0/g1 合并
    (holdings并集/shares求和, 与 fetch_group_signals 同语义), 旧单文件
    signal_a_latest 已停写——9/7 曾因读旧文件(9/1)误判 stale 跳过对账。"""
    if track == "a":
        merged = None
        for g in ("g0", "g1"):
            p = Path(f"data_store/meta/signal_a_{g}.json")
            if not p.exists():
                continue
            try:
                sig = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if merged is None:
                merged = {**sig,
                          "holdings": sorted(set(sig.get("holdings", []))),
                          "shares": {str(k): int(v) for k, v in
                                     (sig.get("shares") or {}).items()},
                          "sell": sorted(set(sig.get("sell", []))),
                          "buy": sorted(set(sig.get("buy", []))),
                          "prices": dict(sig.get("prices") or {})}
                continue
            merged["holdings"] = sorted(set(merged["holdings"])
                                        | set(sig.get("holdings", [])))
            for c, s in (sig.get("shares") or {}).items():
                merged["shares"][str(c)] = merged["shares"].get(str(c), 0) + int(s)
            merged["sell"] = sorted(set(merged["sell"]) | set(sig.get("sell", [])))
            merged["buy"] = sorted(set(merged["buy"]) | set(sig.get("buy", [])))
            merged["prices"].update(sig.get("prices") or {})
        if merged is not None:
            return merged
    f = SIGNAL_A if track == "a" else SIGNAL_B
    if not f.exists():
        logger.error(f"信号文件不存在: {f}")
        return {}
    return json.loads(f.read_text(encoding="utf-8"))


def load_actual_positions() -> tuple[dict, dict, str]:
    """
    获取 QMT 实际持仓。优先顺序：
    1. 若 xtquant 可用（Windows），直接查询 QMT
    2. 内置快照 logs/qmt_snapshot_latest.json（model_p2_snapshot_ready.py 日志解析）
    3. 旧离线快照 logs/qmt_positions_latest.json（外部链，保留为历史回退）
    返回 (actual_pos, account_info, source_desc)
    """
    from execution.qmt_client import QMT_AVAILABLE

    if QMT_AVAILABLE:
        import os as _os
        _os.environ.setdefault("ENV", "simulation")
        from execution.qmt_client import get_client
        client = get_client()
        raw_pos = client.get_positions()
        # QMT返回代码含交易所后缀（如600816.SH），统一去掉
        clean_pos = {code.split(".")[0]: v for code, v in raw_pos.items()}
        return (clean_pos, client.get_account_info(), "QMT直连")

    # 内置快照优先（2026-12-31：外部 xtquant 快照链冻结后的唯一活链）
    if BUILTIN_SNAPSHOT_FILE.exists():
        try:
            from scripts.builtin_snapshot import load_builtin_snapshot
            bs = load_builtin_snapshot(BUILTIN_SNAPSHOT_FILE)
            if bs.get("status") == "ok" and bs.get("positions") is not None:
                ts = bs.get("ts", "?")
                age_hrs = bs.get("age_hours")
                age_warn = (f" ⚠️ 数据已 {age_hrs:.0f}小时前，建议确认内置模型在运行"
                            if age_hrs is not None and age_hrs > 48 else "")
                actual_pos = {c: v for c, v in bs["positions"].items()
                              if v.get("volume", 0) > 0}
                return (actual_pos, bs.get("account") or {},
                        f"内置快照({ts}{age_warn})")
            logger.warning(f"内置快照不可用(status={bs.get('status')}, "
                           f"error={bs.get('error')}); 回退旧离线快照")
        except Exception as e:
            logger.warning(f"内置快照解析失败: {e}; 回退旧离线快照")

    # 离线模式：读取 Windows 端推送的持仓快照
    if QMT_POS_FILE.exists():
        data    = json.loads(QMT_POS_FILE.read_text(encoding="utf-8"))
        exported_at = data.get("exported_at", "?")
        # 检查文件是否过期（超过2天则警告）
        try:
            exp_dt   = datetime.fromisoformat(exported_at)
            age_hrs  = (datetime.now() - exp_dt).total_seconds() / 3600
            age_warn = f" ⚠️ 数据已 {age_hrs:.0f}小时前，建议重新导出" if age_hrs > 48 else ""
        except Exception:
            age_warn = ""

        pos_raw = data.get("positions", {})
        account = data.get("account", {})
        # 统一去掉交易所后缀
        actual_pos = {
            code.split(".")[0]: v for code, v in pos_raw.items()
            if v.get("volume", 0) > 0
        }
        return (actual_pos, account, f"离线快照({exported_at}{age_warn})")

    return ({}, {"total_assets": 0, "cash": 0, "market_value": 0},
            "❌ 无持仓数据（请在Windows运行 export_qmt_positions.py）")


def reconcile(track: str = "a") -> dict:
    """
    对比 QMT 实际持仓 vs 信号目标持仓，输出差异报告。
    返回 {"ok": bool, "missing": [...], "extra": [...], "diff_shares": {...}}
    """
    try:
        actual_pos, account, source = load_actual_positions()
    except Exception as e:
        logger.error(f"获取持仓失败: {e}")
        return {"ok": False, "error": str(e)}

    # 信号目标持仓
    sig = load_signal(track)
    if not sig:
        return {"ok": False, "error": "信号文件读取失败"}

    # 护栏: 信号过期(非今天)就跳过对账, 避免拿旧目标去误判/误清仓(源自Windows手改, 回流)
    sig_date = sig.get("signal_date", sig.get("date", ""))
    today_str = date.today().strftime("%Y-%m-%d")
    if sig_date and sig_date != today_str:
        logger.warning(f"Signal stale ({sig_date} != {today_str}), skip reconcile to avoid wrong liquidation")
        return {"ok": True, "skipped": True, "reason": f"Signal date {sig_date} != {today_str}"}

    target_holdings = set(sig.get("holdings", []))
    target_shares   = sig.get("shares", {})
    # 范围过滤: CB/短债ETF是独立腿持仓, 不是track_a目标——不滤会在
    # 熊市清仓后把6只CB误报为"多余持仓"(2026-09-08)
    actual_pos = {c: v for c, v in actual_pos.items()
                  if not c.startswith(CB_PREFIXES) and c != "511360"}
    actual_holdings = set(actual_pos.keys())

    missing = sorted(target_holdings - actual_holdings)   # 信号要持仓，但QMT没有
    extra   = sorted(actual_holdings - target_holdings)   # QMT有持仓，但信号没要求
    diff_shares = {}
    for code in target_holdings & actual_holdings:
        t = target_shares.get(code, 0)
        a = actual_pos[code].get("volume", 0)
        if abs(t - a) > 0:
            diff_shares[code] = {"target": t, "actual": a, "diff": a - t}

    ok = (len(missing) == 0 and len(extra) == 0 and len(diff_shares) == 0)

    # 账户摘要
    total  = account.get("total_assets", 0)
    cash   = account.get("cash", 0)
    mktval = account.get("market_value", 0)

    logger.info("=" * 58)
    logger.info(f"Track {track.upper()} 持仓对账 | 信号:{sig.get('signal_date','?')} | 数据源:{source}")
    logger.info("=" * 58)
    logger.info(f"账户总资产: {total:,.0f} 元  现金: {cash:,.0f} 元  持仓市值: {mktval:,.0f} 元")
    logger.info(f"目标持仓: {len(target_holdings)} 只  实际持仓: {len(actual_holdings)} 只")

    if ok:
        logger.info("✅ 持仓完全一致，对账通过")
    else:
        if missing:
            logger.warning(f"⚠️  应持有但QMT没有 ({len(missing)} 只): {missing}")
        if extra:
            logger.warning(f"⚠️  QMT多余持仓 ({len(extra)} 只): {extra}")
        if diff_shares:
            logger.warning(f"⚠️  手数不一致 ({len(diff_shares)} 只):")
            for code, d in diff_shares.items():
                logger.warning(f"    {code}: 目标{d['target']}股 / 实际{d['actual']}股 "
                               f"(差{d['diff']:+d}股)")

    # ── 成交价偏差分析（信号假设价 vs QMT实际成本价）──────────
    assumed_prices = sig.get("prices", {})
    buy_codes      = set(sig.get("buy", []))
    slippage_rows  = []
    for code in buy_codes & actual_holdings:
        assumed = assumed_prices.get(code)
        actual_cost = actual_pos[code].get("cost_price")
        if assumed and actual_cost and assumed > 0:
            slip = (actual_cost - assumed) / assumed * 100
            slippage_rows.append((code, assumed, actual_cost, slip))

    if slippage_rows:
        logger.info(f"\n── 本次买入成交价偏差（信号假设=T-1收盘） ──")
        for code, assumed, actual_cost, slip in sorted(slippage_rows, key=lambda x: abs(x[3]), reverse=True):
            flag = " ⚠️" if abs(slip) > 0.3 else ""
            logger.info(f"  {code}: 假设{assumed:.2f} → 实际{actual_cost:.2f}  偏差{slip:+.3f}%{flag}")
        avg_slip = sum(r[3] for r in slippage_rows) / len(slippage_rows)
        logger.info(f"  平均偏差: {avg_slip:+.3f}%  （回测成本假设: 0.175% 单边）")

    result = {
        "ok":          ok,
        "signal_date": sig.get("signal_date"),
        "track":       track,
        "source":      source,
        "missing":     missing,
        "extra":       extra,
        "diff_shares": diff_shares,
        "account":     {"total": total, "cash": cash, "market_value": mktval},
        "slippage":    [{"code": c, "assumed": a, "actual": ac, "pct": s}
                        for c, a, ac, s in slippage_rows],
    }

    if not ok:
        send_alert(
            f"【对账差异】Track {track.upper()} {sig.get('signal_date')}\n"
            f"应持未持: {missing[:5]}\n"
            f"多余持仓: {extra[:5]}\n"
            f"手数差异: {list(diff_shares.keys())[:5]}"
        )

    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--track", default="a", choices=["a", "b"])
    parser.add_argument("--dry",   action="store_true", help="只读模式（不写文件）")
    args = parser.parse_args()

    result = reconcile(args.track)
    # 2026-09-08: 去掉emoji print(Windows GBK控制台UnicodeEncodeError,
    # 9/7曾在对账决策后崩溃)——结论改走logger, print只留纯ASCII
    if result.get("ok"):
        logger.info("对账通过: 持仓与信号一致")
        print("\n[RECON] OK - positions match signal")
    else:
        logger.warning("对账发现差异, 请检查日志")
        print("\n[RECON] DIFF FOUND - check log")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
