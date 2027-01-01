# 按需角色任务模板（2027-01-01）

新角色不新增常驻模型，先用现有 Codex（只读 red-team）和 Linux DSH
（`scripts/dsh_local.py`）按模板执行；所有模板只读，不得下单/改配置/读密钥。

## A. Execution TCA 分析师（每周或每次成交后）

由 Linux 主控先跑 `python scripts/desk_tca.py`（有成交时），然后把报告路径
交给 Codex/DSH：

```
任务：作为 Execution TCA 分析师，只读审查 reports/desk/tca_<date>.json 与
reports/recon/ 对账报告（以及 logs/qmt_snapshot_latest.json 的 orders/positions）。
检查：成交价 vs prev_close/open/close/VWAP 滑点符号与加权是否正确；
订单状态映射（56=fill/54=cancel/57=reject）是否合理；废单/部分成交/重复单
是否被计数；无成交时是否误写 0；指出缺失数据（如订单时间戳/arrival mid）。
输出：findings 表（P0/P1/P2 + 文件行号 + 复现），明确不能验证的盲区，
不改任何文件。
```

## B. 独立模型验证员（月度或策略/参数变更后）

用 Codex 只读审计（`scripts/codex_redteam.py`）：

```
任务：作为独立模型验证员，审查 <策略/参数 commit + 回测脚本/工件>。
检查：前视/同期相关、PIT/生存者偏差、复权/分红口径、基准口径一致性、
成本假设、样本量/MDE、OOS 只用一次、参数平台与多重检验 N（DSR/walk-forward
如登记了则核）；复算关键年化/Sharpe/DD 至少一项。
输出：PASS/FINDINGS/BLOCKED + findings 表 + 无法验证项；不改文件。
```

## C. 数据/Ops 事件复核（健康行告警时按需）

由 Windows headless（`scripts/win_harness` 任务单）或 Linux 只读脚本复核：

```
任务：针对健康行告警 <alert>，只读取证：Windows 文件/日志/进程；Linux
state/日志；时间线与覆盖计数；不要修复、不要写入数据。
输出：事实、证据路径、影响范围、建议下一步（由 Linux 主控决定是否修）。
```

## D. 交易主管（每日固定）

`python scripts/desk_brief.py` 生成 `reports/desk/desk_brief_<date>.md`；
交易主管只汇总事实与决策队列，不替用户做交易决定。
