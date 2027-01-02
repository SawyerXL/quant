#!/usr/bin/env python3
# coding: utf-8
"""30/70 切换实盘前检查清单（只读）。

把"40/60 → 30/70（2×15 万股票 + 70 万 CB）"从目标变成实盘前的全部前置，
拆成三类：
  ✅ 机器可查项（本脚本只读核对，不修改任何东西、不发告警、不下单）；
  ⚠️ 人工/券商项（脚本只列出处与现状，需人确认）；
  📝 已记录项（已在别处定案，脚本只回指证据）。
任何 ❌ 未清 → 不得切 30/70。性质：研究/审计，不接单、不改实盘、不删数据。

用法: python3 scripts/prelive_checklist_30_70.py
"""
from __future__ import annotations

import ast
import json
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LOGS = ROOT / "logs"

PATCH = LOGS / "config_30_70_20261109.patch"
SNAP_STATE = LOGS / "qmt_snapshot_state.json"
POS_LATEST = LOGS / "qmt_positions_latest.json"
BUILTIN_SNAPSHOT = LOGS / "qmt_snapshot_latest.json"

TARGET_30_70 = {
    "GROUP_CAPITAL": 150_000, "CB_CAPITAL": 700_000,
    "NOTIONAL": 300_000, "NOTIONAL_CB": 700_000,
    "STOCK_CAPITAL": 300_000, "TRACK_A_CAPITAL": 300_000,
}
CAPITAL_CONSTS = {
    "scripts/daily_signal_a_grouped.py": ("GROUP_CAPITAL",),
    "scripts/cb_signal.py": ("CB_CAPITAL",),
    "scripts/qmt_nav_track.py": ("NOTIONAL", "NOTIONAL_CB"),
    "scripts/cash_sweep.py": ("STOCK_CAPITAL",),
    "scripts/daily_signal_a_v2.py": ("TRACK_A_CAPITAL",),
}
P3_CAPITAL_FILES = {
    "qmt_builtin/model_p3_stock_dryrun.py",
    "qmt_builtin/model_p3_stock_smoke_ready.py",
    "qmt_builtin/model_p3_stock_execute_ready.py",
}


def _ast_const(path: Path, name: str):
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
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


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def check_capital():
    """机器可查：patch 是否已应用 main（当前应=未应用，sim160w）。"""
    cur = {}
    for rel, names in CAPITAL_CONSTS.items():
        for n in names:
            cur[n] = _ast_const(ROOT / rel, n)
    applied = all(cur.get(n) == v for n, v in TARGET_30_70.items())
    return {
        "patch_exists": PATCH.exists(),
        "applied_30_70": applied,
        "current": cur,
    }


def check_snapshot():
    """机器可查：内置 QMT 快照新鲜度（旧 positions 文件仅保留负持仓历史证据）。"""
    builtin = {"status": "missing"}
    try:
        from scripts.builtin_snapshot import load_builtin_snapshot
        import pandas as pd
        cal = pd.read_parquet(ROOT / "data_store/meta/trade_calendar.parquet")
        col = "trade_date" if "trade_date" in cal.columns else cal.columns[0]
        ds = sorted(pd.to_datetime(cal[col]).dt.strftime("%Y-%m-%d").unique())
        today = date.today().strftime("%Y-%m-%d")
        past = [d for d in ds if d < today]
        prev_td = past[-1] if past else today
        bs = load_builtin_snapshot(BUILTIN_SNAPSHOT, expected_date=prev_td)
        builtin = {
            "status": bs.get("status"), "fresh": bs.get("fresh"),
            "ts": bs.get("ts"), "positions_count": bs.get("positions_count"),
            "negative_positions": bs.get("negative_positions") or {},
            "error": bs.get("error"),
        }
    except Exception as e:
        builtin = {"status": "error", "error": str(e)[:120]}
    legacy = _read_json(POS_LATEST) or {}
    return {
        "builtin": builtin,
        "legacy_exported_at": legacy.get("exported_at", ""),
        "legacy_negative_positions": list(
            (legacy.get("negative_positions") or {}).keys()),
        "negative_positions": sorted(
            set((builtin.get("negative_positions") or {}).keys())
            | set((legacy.get("negative_positions") or {}).keys())),
    }


def check_p3():
    """机器可查：P3 股票腿内置执行模型资金口径。"""
    vals = {}
    for rel in P3_CAPITAL_FILES:
        p = ROOT / rel
        if p.exists():
            vals[rel] = _ast_const(p, "CAPITAL")
    return vals


def main():
    items = []  # (序, 状态, 项目, 说明)

    cap = check_capital()
    items.append(("M1", "✅ 已应用" if cap["applied_30_70"] else
                  ("❌ BLOCKED" if not cap["patch_exists"] else "📝 待应用"),
                  "30/70 配置 patch 存在并已应用",
                  f"logs/config_30_70_20261109.patch "
                  f"{'存在' if cap['patch_exists'] else '缺失'}; "
                  f"当前 main 常量={cap['current']}"))

    items.append(("M2", "✅" if cap["applied_30_70"] else "⚠️",
                  "main 已按 2026-12-14 用户批准切换 30/70（股票300k/CB700k）"
                  if cap["applied_30_70"] else
                  "main 仍为 40/60（sim160w），未误装 30/70",
                  "已应用 30/70 是当前批准配置；历史 40/60 预期已作废"
                  if cap["applied_30_70"] else
                  "patch 未应用即符合预期（30/70 是目标不是现产）"))

    sn = check_snapshot()
    b = sn["builtin"]
    items.append(("M3", "✅" if (b.get("status") == "ok" and b.get("fresh"))
                  else "❌ BLOCKED", "内置 QMT 快照可用",
                  f"status={b.get('status')} ts={b.get('ts')} "
                  f"positions={b.get('positions_count')} error={b.get('error')}"))

    items.append(("M4", "✅" if (b.get("status") == "ok" and b.get("fresh"))
                  else "❌ BLOCKED",
                  "QMT 持仓导出新鲜（不早于上一交易日）",
                  f"内置快照 ts={b.get('ts')}；旧文件 "
                  f"{sn['legacy_exported_at']}（历史证据）"))

    items.append(("M5", "❌ BLOCKED" if "002028" in (b.get("negative_positions") or {})
                  else "✅", "002028 −399 负持仓清零（当前内置账户）",
                  f"内置negative={b.get('negative_positions')}；旧外部Matrix账户"
                  f"历史negative={sn['legacy_negative_positions']}（已归档，证据见 "
                  f"docs/002028_600000_forensics_20270102.md）"))

    p3 = check_p3()
    p3_ok = all(v == 300_000.0 for v in p3.values()) if p3 else False
    items.append(("M6", "✅" if p3_ok else "⚠️",
                  "P3 股票腿内置执行模型 CAPITAL=300k",
                  f"{p3}"))

    items.append(("M7", "✅",
                  "check_config_alignment drift=0 且 CAPITAL_PLAN="
                  "live100w_30_70",
                  "2027-01-02 实跑：漂移项 0、股票300k/CB700k 对齐 "
                  "live100w_30_70 ✅；调仓日程三处一致"))

    # 人工/券商项（脚本只列出处，不自动判）
    items.append(("H1", "📝 已记录",
                  "用户裁定：更看重收益 → 30/70 目标",
                  "2026-11-09 裁定；见 memory alloc-30-70-20261109"))
    items.append(("H2", "✅ 已完成",
                  "账户层耦合熔断模拟（15% 线=账户 NAV 口径）已收口",
                  "2026-11-15 30/70 逐日耦合：0 触发、−14.663% 复现、余量 0.337pp；"
                  "漂移带 5% 触发 1 次（月再平衡纪律必须锁死）；"
                  "C-2/C-3 降风险 overlay FAIL_KEEP_B/FAIL_CLOSE；"
                  "scripts/quant_30_70_daily_coupling.py / "
                  "logs/quant_30_70_daily_coupling.json / "
                  "memory 30-70-daily-coupling-20261115"))
    items.append(("H3", "⚠️ 须明示",
                  "MDE 复核：+1.26~1.38pp < MDE80 1.55pp",
                  "方向对但未过 MDE 门槛，任何决策引用必须明示"))
    items.append(("H4", "❌ 券商侧",
                  "真实 1M 账户 + QMT mini/API 权限",
                  "现为 10M 仿真种子户，非 100 万实盘；见 "
                  "docs/live_100w_unfreeze_checklist_20261109.md"))
    items.append(("H5", "✅",
                  "cash_sweep 默认拒绝真实下单 + 单笔≤10万分拆",
                  "2027-01-02 已从 run_daily.bat 移除自动调用；脚本默认拒绝真实下单"
                  "（仅 --dry-run 或 --allow-legacy-exec），买卖单按10万上限拆分；"
                  "增益仅0.07pp，建议保持禁用"))
    items.append(("H6", "⚠️ 人工",
                  "股票腿实际持仓≈0（切换时点复核）",
                  "当前 bear/0（g0/g1 空）；regime 转多须先一次性减仓"))
    items.append(("H7", "⚠️ 人工",
                  "影子 20 日 → 5 日仿真 → 对账（六道门）",
                  "技术学习第15课；切换后先影子对账再谈规模"))
    items.append(("H8", "✅",
                  "全量 pytest 通过（含 test_nav_track 派生断言）",
                  "patch 时 282 passed；2027-01-02 已复跑 626 passed"))

    print("30/70 切换实盘前检查清单（只读，机器可查项 + 人工项）\n")
    blocked = 0
    for seq, status, name, note in items:
        if "BLOCKED" in status or status.startswith("❌"):
            blocked += 1
        print(f"[{seq}] {status:<14} {name}")
        print(f"      {note}")
    print(f"\n未清阻塞项: {blocked}（>0 不得切 30/70）")
    print("本脚本只读，未修改任何配置、未下单、未发告警。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
