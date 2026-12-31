# Windows 端 harness 协作边界与交接格式（2026-12-31）

## 1. 定位

Windows 端 harness = **QMT 现场只读取证/执行助手**，不是第二个代码或交易主代理。
Linux 侧（`/root/quant`）是唯一代码、Git、研究流水线、配置与结论的写入方。

立项理由：QMT 内置 Python 模型迁移后（`docs/qmt_builtin_only_runbook_20261117.md`），
快照来自 QMT 客户端日志 `F:\国金QMT交易端模拟\userdata\log\XtClient_FormulaOutput_<YYYYMMDD>.log`
的 `QMT_SNAPSHOT {json}` 行；Windows 本地读取日志、核验 `H:\quant` 同步状态比经 SSH
隧道往返更直接。外部 `xtquant` 快照链已冻结，不再作为路径。

## 2. 允许做的事（白名单）

1. 只读查看 QMT 安装目录下的日志文件（`userdata\log\*.log`、`userdata_mini\log\*.log`）与进程列表。
2. 在 QMT「模型研究 → Python 模型 / 模型交易 → 模拟」里启动 `qmt_builtin/model_p2_snapshot_ready.py`
   （只读模型，无 `passorder`）；若 harness 有桌面控制能力，可代为点击，但**不得在模型外执行任何交易函数**。
3. 只读核验 `H:\quant`：`git status`/`git log -1`/文件是否存在/两 .env 中**非敏感开关**（如路径字符串、
   `ENV`、`QMT_PATH`，账号字段只报后四位）。
4. 在 Windows 本地运行只读解析：`python H:\quant\scripts\qmt_snapshot_from_log.py --selftest` 或本地日志解析
   （把日志当本地文件读，不依赖 SSH）。
5. 把现场结果写入独立 outbox：`C:\quant_sim\win_harness\outbox\report_<YYYYMMDD_HHMMSS>.json`
   （仓库外，不碰 tracked 文件）。

## 3. 禁止事项（硬红线）

- 禁止 `git add`/`commit`/`push`/`pull --rebase` 等任何 Git 写操作；禁止编辑 `H:\quant` 内任何 tracked 文件。
- 禁止修改任何 `.env`、`config/settings.py` 或切换 `ENV`。
- 禁止调用 `passorder`、`order_stock`、任何下单/撤单接口；禁止运行 `fetch_and_execute.py`、
  `qmt_client.py` 下单路径或执行链脚本。
- 禁止绕过外部 xtquant 权限限制反复 probe/试密码（防账号锁定）；看到 `result=-1` 或
  “请联系券商开通对应权限”即停，记录原文上报。
- 禁止输出完整账号、密钥、token。账号一律只回后四位；`.env` 只报变量名与是否为空/路径是否存在。
- 禁止把 QMT 日志原文整份拷出（可能含账号/资金信息）；只摘录与 `QMT_SNAPSHOT`、报错相关的行，
  账号字段做掩码。
- 禁止把研究结论、预测、配置决策写入任何仓库文件；这些只在 Linux 侧做。

## 4. 交接格式

### 4.1 现场报告（Windows → Linux）

写入 `C:\quant_sim\win_harness\outbox\report_<ts>.json`，同时在对话里贴出。字段：

```json
{
  "ts": "2026-12-31 09:45:00",
  "host": "quant-win",
  "task": "qmt_log_check | model_run | sync_check | env_check",
  "qmt_processes": ["XtItClient.exe"],
  "model_running": true,
  "snapshot_marker_found": true,
  "snapshot_line": "QMT_SNAPSHOT {\"ts\":\"...\",\"account\":...,\"positions\":{...},\"orders\":[]}",
  "log_file": "F:\\国金QMT交易端模拟\\userdata\\log\\XtClient_FormulaOutput_20261231.log",
  "errors": ["原文报错，账号/密钥已掩码"],
  "sync": {"branch": "main", "head": "abc1234", "dirty_count": 0},
  "env_check": {"ENV": "simulation", "QMT_PATH": "存在/不存在", "account_last4": "8641"},
  "notes": "不超过 20 行的事实描述，不含推断性结论"
}
```

规则：
- `snapshot_line` 必须是日志原文行，不重排、不补字段；没有就 `null` 并说明查了哪个文件。
- `errors` 保留原文，只掩码账号/密钥；无错误写 `[]`。
- `notes` 只写观察到的事实；“可能是……原因”放到 `hypotheses` 并标明“待 Linux 侧核实”。
- 不写任何数字结论（收益/持仓金额除外——持仓金额属于快照原文，可照录）。

### 4.2 指令单（Linux → Windows）

由 Linux 侧在对话中下达，只允许以下任务类型，一次一条：
`qmt_log_check`（查今天日志尾部的 QMT_SNAPSHOT/报错）、`model_run`（启动只读快照模型并确认输出）、
`sync_check`（`H:\quant` 分支/HEAD/脏文件计数，只读）、`env_check`（脱敏开关核验）。
超出这四类的需求先由 Linux 侧写入本文档再执行。

## 5. 权限与账户现状（基线，2026-12-31）

- 券商已答“独立交易不支持”；外部 `xtquant` 对 `F:\国金QMT交易端模拟\userdata_mini` 连接返回
  `result=-1`（`docs/qmt_sim_client_20261103.md`）。用户登录主交易端 ≠ 外部 API 权限开通。
- 唯一通道：QMT 内置 Python 模型交易（`docs/qmt_builtin_only_runbook_20261117.md`）。
  `model_p2_snapshot_ready.py` 内 `ACCOUNT_ID = "80008641"`，与登录账号不一致时先改模型常量再运行。
- 当前 100 万/CB 月度/002028 继续冻结，任何快照/对账恢复都不自动触发下单。

## 6. 两周试点验收（2027-01-14 复盘）

只看两件事，任一不达标即收缩或关闭：
1. 内置模型能否启动并稳定每 30 秒产出 `QMT_SNAPSHOT` 行（每天至少连续 30 分钟）；
2. 健康检查/日志取证从“用户手工粘贴”变为 Windows 侧自主取证的往返时间是否下降（目标：单次取证
   ≤5 分钟，且无需 Linux 侧等待用户在线）。

试点期间不接受任何下单类、改配置类、改代码类任务；试点结束由用户裁定是否扩权。
