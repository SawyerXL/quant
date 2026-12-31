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

## 6. 接线实现（2026-12-31 实测）

- Windows 端为 DeepSeek Harness 桌面版（Electron，`F:\Users\Administrator\AppData\Local\Programs\DeepSeek Harness\`），
  同时有 CLI `C:\Users\Administrator\AppData\Local\deepseek-harness\bin\dsh.cmd`（`dsh --version` = 0.2.1-rc.2）。
- 一次性调用入口：`dsh --profile headless`（任务从 stdin 读，stdout 返回答案，退出即销毁）。
- 默认 headless profile 禁用 GUI 凭据库，直接调用报 `MISSING_CREDENTIAL: llm-deepseek`。
  README 给出的恢复方式：在 `--patch` overlay 中启用 credentials/authorization/deepseek-account 三项。
  本机已建 `C:\quant_sim\win_harness\headless_auth_patch.yml`（只含 disabled: false，不含任何密钥）；
  Linux 侧不读取 `.credentials.yaml`，凭据由 dsh 自己解析。
- 工作目录必须是 `C:\quant_sim\win_harness`（在 `C:\Users\Administrator` 下运行会触发
  `Windows ACL temp root must be outside the workspace`，shell 工具不可用；文件读写工具仍可用）。
  调用模板（PowerShell/cmd 均可，任务文本用 UTF-8 文件经 `<` 重定向传入，避免中文编码损坏）：

```cmd
cd /d C:\quant_sim\win_harness
C:\Users\Administrator\AppData\Local\deepseek-harness\bin\dsh.cmd --profile headless ^
  --patch C:\quant_sim\win_harness\headless_auth_patch.yml - ^
  < C:\quant_sim\win_harness\inbox\task_<n>.txt
```

- 任务文件由 Linux 写为 UTF-8（经 base64 过 SSH 落盘），提示词内必须重申本文件 §3 的红线，并指定报告写到
  `C:\quant_sim\win_harness\outbox\report_<ts>.json`；stdout 会包含 reasoning 文本，**以 outbox 文件为准**。
- 已知局限：headless 的 shell 进程枚举与 SSH 会话看到的进程表不一致（首测它报 `XtItClient.exe` 未运行、
  DeepSeek Harness 进程 2 个；Linux 经 SSH 实测 `XtItClient.exe` PID 4056 在运行、DeepSeek Harness 7 个）。
  **进程/端口类事实以 Linux 侧直接 SSH 查询为准**，headless 报告仅作日志/文件内容取证。
- 首测（`qmt_log_check`，2026-12-31 10:10）：`F:\国金QMT交易端模拟\userdata\log\XtClient_FormulaOutput_20261231.log`
  存在但 0 字节，无 `QMT_SNAPSHOT` 标记；`userdata_mini\log` 最新文件仍是 2026-11-03。
  结论：内置 Python 快照模型尚未在 QMT 中启动/输出。

## 6b. 桌面 CUA 实测（2026-12-31 10:44，桌面 App 会话）

- 桌面 App 会话 shell 在 **Session 1**（Console 窗口站），`CopyFromScreen` 成功，
  抓到 1707×960 全屏；与 SSH/headless 的 Session 0（截屏报“句柄无效”、可见窗口 0）不同。
- 桌面会话有 `cua_run_code`，`getCapabilities`：screenRecording/accessibility/systemInput
  均为 true，桌面未锁屏。
- `getApp('…\\XtItClient.exe')` → `getWindows()` 读到：
  `windowId 527578`，标题 `80008641 - 国金QMT交易端模拟 2.1.36.0`，边界 2560×1368，
  `isOnScreen: true`；`getWindow(...).getScreenshot()` 成功返回 1806×965 图像（QMT 主界面）。
- `getAccessibilityTree()`：应用级“当前平台不支持”；窗口级两次把原生桥打崩
  （`NATIVE_EOF` → `NATIVE_EXITED`，`dsh-cua-windows.exe --serve` 自动重启）。
  **QMT 只支持像素级读屏，不支持元素树/invoke。**
- 未做任何坐标点击/键盘输入（交易终端盲点有下单风险）；未修改任何文件。
- 结论：CUA 只读截屏可用，仅限桌面 App 会话内发起；headless/SSH 轨迹仍无 CUA。
  可用于“日志之外的视觉核对”（模型是否在跑、是否有弹窗），**不得用于柜台界面点击下单**。
- 2026-12-31 用户裁定（导入例外）：桌面红队可代为在 QMT 仿真终端
  「模型研究 → Python 模型」新建/导入新版两个 execute 模型（只导入、
  保存、截图核对），**不得点击模型交易运行、不得点击任何交易/下单按钮**；
  最终由用户点击运行。每一步先截图，窗口/账号/内容不符立即停止。

## 7. 两周试点验收（2027-01-14 复盘）

只看两件事，任一不达标即收缩或关闭：
1. 内置模型能否启动并稳定每 30 秒产出 `QMT_SNAPSHOT` 行（每天至少连续 30 分钟）；
2. 健康检查/日志取证从“用户手工粘贴”变为 Windows 侧自主取证的往返时间是否下降（目标：单次取证
   ≤5 分钟，且无需 Linux 侧等待用户在线）。

试点期间不接受任何下单类、改配置类、改代码类任务；试点结束由用户裁定是否扩权。
