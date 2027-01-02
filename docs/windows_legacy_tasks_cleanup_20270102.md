# Windows 遗留计划任务清理清单（2027-01-02，已执行）

> **执行结果（2027-01-02 15:43）**：用户明确批准后，已通过 SSH 在 `quant-win`
> 执行 `Disable-ScheduledTask`；11 个任务全部 `Ready → Disabled`。
> 执行前状态已归档：`logs/archive/windows_legacy_tasks_before_20270102.json`。
> 复核：保留任务 `Quant-Git-Sync`/`Quant-TunnelKeep`/`Quant_Tick_Collect`
> 仍为 `Ready`；Windows 上无旧 `t0_auto`/`stop_monitor`/`fetch_and_execute`/
> `buy_002028_fix` 进程，仅当前国金 QMT `XtItClient.exe` 运行。
> 回滚：`Enable-ScheduledTask -TaskName <任务名>`。

背景：执行架构已切到 Windows QMT 内置 Python 模型唯一通道（`P2_SNAPSHOT_V5`
只读运行，execute 模型已保存未启动，`EXEC_ENABLED=False`）。外部 xtquant/
Matrix 链已冻结，但 Windows 上仍有以下旧任务处于 `Ready`，可能触发旧外链
监控/下单/登录或旧终端自动启动。建议禁用（保留 Git 同步、隧道保活、tick 工具任务）。

## 建议禁用的任务（仅这些）
| 任务名 | 状态（2027-01-02 只读核对） | 动作 |
|---|---|---|
| `MatrixAutoStart` | Ready | 旧申万 Matrix 终端 `XtItClient.exe` |
| `Quant-RepairRebal` | Ready | `fetch_and_execute.py --track a` |
| `Quant-StopLoss` | Ready（01-02 仍运行） | `run_stop_monitor.ps1` |
| `Quant-T0` | Ready | `t0_auto.py --loop --interval 30` |
| `Quant-T0Watch` | Ready（每 ~5 分钟） | `t0_watchdog.ps1` |
| `Quant-TrackACheck` | Ready | `check_exec.ps1` |
| `QuantTrackA_Daily` | Ready | `run_daily.bat` |
| `QuantTrackA_Setup` | Ready | `fetch_and_execute.py --track a --setup` |
| `Quant_Fix_002028_1000` | Ready | `buy_002028_fix.py --go` |
| `Quant_Fix_002028_1330` | Ready | `buy_002028_fix.py --go` |
| `Quant-IPO-0920` | Ready | `ipo_subscribe.py`（相对路径，工作目录 H:\quant） |

保留不动：`Quant-Git-Sync`、`Quant-TunnelKeep`、`Quant_Tick_Collect`
（tick 已在 Linux 侧暂停重试，Windows 任务暂留）、已 Disabled 的旧任务
（`Quant-ExportDaily`、`Quant-Push`、`Quant-Push-v2`、`Quant-Snapshot-1510`、
`Quant-Intraday`）。

## 执行方式（需用户在 Windows/QMT 主机确认）
在 Windows PowerShell（管理员）逐项禁用（可逆，`Enable-ScheduledTask` 恢复）：

```powershell
$tasks = @(
  'MatrixAutoStart','Quant-RepairRebal','Quant-StopLoss','Quant-T0',
  'Quant-T0Watch','Quant-TrackACheck','QuantTrackA_Daily','QuantTrackA_Setup',
  'Quant_Fix_002028_1000','Quant_Fix_002028_1330','Quant-IPO-0920'
)
foreach ($n in $tasks) { Disable-ScheduledTask -TaskName $n }
Get-ScheduledTask | Where-Object {$_.TaskName -in $tasks} |
  Select-Object TaskName,State | Format-Table -AutoSize
```

或由用户在对话中明确批准后，由 Linux 侧通过 SSH/Codex 执行同一组
`Disable-ScheduledTask`（auto mode 要求明确点名主机与任务）。

## 不改动
- 不修改 `H:\quant\.env`、不恢复外部 xtquant 连接、不删任何任务/数据。
- 不禁用 `Quant-Git-Sync` / `Quant-TunnelKeep`；不启动/点击任何 execute 模型或下单按钮。
