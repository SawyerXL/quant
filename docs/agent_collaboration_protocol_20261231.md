# 多智能体协作协议（2026-12-31）

## 1. 角色

| 代号 | 位置 | 能力/边界 |
|---|---|---|
| L | Linux Claude（`/root/quant`） | 唯一代码/Git/信号/研究/配置写入方；cron 主控；经 SSH 调 W-H |
| W-H | Windows headless DeepSeek Harness（Session 0） | 由 L 经 SSH 一次性调用；文件/日志/PowerShell；无 CUA；不得下单 |
| W-D | Windows 桌面 DeepSeek Harness（Session 1） | 红队只读审计；CUA 仅能截 QMT 窗口（无元素树）；用户转达；不写生产 |
| QMT | 国金 QMT 交易端模拟（Session 1） | 内置 Python 模型交易唯一执行器；`passorder` 只在这里 |
| U | 用户 | QMT 登录/模型点击运行、逐次授权 `EXEC_ENABLED=True`/实盘 |

## 2. 通道与文件总线

- **Git origin/main**：代码真源；L push，Windows `H:\quant` 的 `Quant-Git-Sync` pull。
- **SSH 隧道**：`127.0.0.1:2222`，key `/root/.ssh/id_rsa`；文件经 stdin base64 + gzip +
  PowerShell 原子写 + 远端 SHA-256 校验（`sync_p3_baskets.upload_bytes`）。
- **共享总线** `C:\quant_sim\win_harness\`：
  - `inbox/task_*.txt`：L→W-H 一次性任务（UTF-8，经 base64 落盘）；
  - `outbox/report_*.json`：W-H→L 报告（L 经 SSH 读取）；
  - `review/<git_sha>/`：给 W-D 只读审计的不可变代码副本；
  - 当前会话：`C:\quant_sim\win_harness\review_ba66638\`（模型 3 文件）。
- **L→W-D**：无直接 API（桌面 App 仅由用户对话驱动；移动插件内部口令不走）。
  L 把任务卡写入 `review_...` 或对话文本，由 U 转达 W-D；W-D 结果由 U 转回。
  进度也可由 L 只读解析
  `C:\Users\Administrator\.dsh\sessions\--H-quant--\session-<id>\session.v4.jsonl.zstd`（只读解压，不写）。
- **W-D→QMT GUI**：默认禁止；仅 U 逐次授权的只读截图/审计。
  Qt owned 模态窗（“新建策略交易”）CUA 不可枚举、不可操作（2026-12-31 实测），
  不再尝试用 CUA 做模型导入。

## 3. QMT 模型文件投放（替代 GUI 导入）

实测 QMT「Python 模型」列表由 `F:\国金QMT交易端模拟\python\*.py` 平铺文件承载
（`P2_SNAPSHOT.py`、`MODEL_P3_STOCK_DRYRUN.py` 等）。导入可用文件投放：

```bash
# 默认 dry-run（只读检查目标是否存在/哈希）
.venv/bin/python scripts/deploy_builtin_models.py
# 用户执行（auto mode 会拦截主 agent 的写入 QMT 安装目录动作）：
! .venv/bin/python scripts/deploy_builtin_models.py --apply
```

投放目标（不覆盖已有文件，哈希不符拒绝）：
`MODEL_P3_STOCK_EXECUTE_DAILY.py`、`MODEL_P2_CB_EXECUTE_DAILY.py`。
投放完成后仍需 U 在 QMT「模型交易→模拟」手动点击运行；脚本绝不启动模型/不下单。

## 4. 每日自动化时序（无 GUI 依赖）

| 时间 | 环节 | 位置 |
|---|---|---|
| 14:25 / 14:28 | 股票信号 / CB 信号 | L cron |
| 14:29 | 构建篮子（含 511991 日期元数据）+ gzip 上传到 Windows 仿真目录 + manifest 双份 | L cron |
| 14:30–14:55 | QMT 内置模型 timer：读篮子→plan→仅在 `EXEC_ENABLED=True` 时 passorder | QMT |
| 15:05 | 解析 QMT 日志快照 → `logs/qmt_snapshot_latest.json` | L cron |
| 15:10 | `reconcile.py --track a`（内置快照优先） | L cron |
| 18:40 | 健康行（`builtin_snapshot` + `basket_sync`） | L cron |

W-H 仅在需要 Windows 本地取证/大文件操作时由 L 发起一次性任务；不进入主时序。

## 5. 2026-12-31 首日实测问题与修复

- 14:29 首次同步：raw base64 90KB 的 `industry_code.csv` 经 PowerShell
  `ReadToEnd()` 90s 超时 → 新增 gzip 压缩上传（70KB→22.5KB base64），
  15:14 重跑 `sync_p3_baskets.py --build` 全部 7 文件 `BASKET_SYNC_PASS`。
- 15:05 快照解析成功：ts=2026-12-31 15:04:53，26 持仓，0 委托。
- 15:10 对账：QMT 多 `600000`（P3 smoke 遗留 100 股，股票信号今日 bear 空目标）
  → 差异邮件告警，属预期待处置，不自动卖。
- 模型文件投放 `--apply` 被主 agent auto mode 拦截（两次），需 U 用 `!` 执行。

## 6. 遗留外部链 `.env` 风险（闸门二十）

W-D 发现 Windows `H:\quant\.env` 的 `QMT_PATH/QMT_ACCOUNT_ID` 仍是旧
Matrix/申万配置，是外部 xtquant 链 `result=-1` 的直接原因。但直接修复会
**激活下游 Ready 任务**：`Quant-T0`、`Quant-T0Watch`、`Quant-StopLoss`、
`QuantTrackA_Daily`、`Quant-RepairRebal`、`Quant-TrackACheck`、
`Quant-IPO-0920`、`Quant_Fix_002028_1000/1330`（部分会写单/循环下单）。
在“内置 Python 唯一通道”架构下，默认应保持外部链冻结：
不修改 `.env` 恢复外部连接；若要恢复，必须先禁用上述下游任务并单独批准。
