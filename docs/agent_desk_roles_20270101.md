# 多智能体交易台角色分工（2027-01-01）

借用机构 desk 的 maker-checker 分工，但不购买外部 Bot、不让 LLM 下单：

| Desk 角色 | 实际承担者 | 权限/工具 | 产出 |
|---|---|---|---|
| 交易主管 / Head of Desk | Linux Claude（主控） | 唯一代码/配置/信号/cron 写入；汇总；不绕过用户 | `reports/desk/desk_brief_*.md/json`、决策队列 |
| 执行交易员 | QMT 内置 Python 模型 | 唯一 `passorder`；默认 `EXEC_ENABLED=False`；日期元数据闸；需用户点击运行 | QMT 公式日志、快照 |
| 风控官（确定性） | `execution/risk.py`、`p2_risk.py`、`p3_stock_plan.py`、`daily_health_line.py` | 代码硬规则，无 LLM；可 veto | plan/ABORT/告警 |
| Windows Ops / 取证员 | DeepSeek Harness headless（Session 0） | 由 Linux 经 SSH 派发一次性任务；读写 `win_harness/{inbox,outbox}`；无 CUA；不下单 | `outbox/report_*.json` |
| 红队审计 A（独立验证） | Codex CLI（Linux，read-only sandbox，`AGENTS.md`） | 只读仓库、无网络、无写、无交易；`scripts/codex_redteam.py` | `reports/redteam/codex_*.md` |
| 红队审计 C（独立复核） | Linux DeepSeek Harness headless（`/usr/bin/dsh` 0.2.1-rc.2） | 由 `scripts/dsh_local.py` 在 `/root/dsh_desk` 调用；提示词限定只读；凭据 `~/.dsh/.env` | `reports/redteam/dsh_local_*.md` |
| 红队审计 B / 视觉观察 | 桌面 DeepSeek Harness（Session 1） | 用户转达；CUA 只读截图 QMT；不点击运行/交易；无元素树 | 对话回报 / review 审计 |
| CIO / 最终审批 | 用户 | 资金/参数/实盘/开启 `EXEC_ENABLED=True`/QMT 登录点击 | 批准/否决 |

## 运行日历（中国国情版）

按华尔街交易台的分工/检查点节奏运行，但时间、交易制度、假期全部按 A股调整：
盘前数据/外围快照 → **09:20 开盘前交易台简报**（集合竞价，不追单）→ 14:25/14:28
信号 → 14:29 风控预检+篮子同步 → 14:30-14:55 QMT 内置模型执行 → 15:05-15:20
中后台对账/合规/TCA → 17:00 后日更/研究/健康行/主管简报 → 20:00 CI+备份 →
22:xx 新闻/次日预检。完整时间表与周月季节奏见
`docs/desk_operating_calendar_cn_20270104.md`；机器可读日历
`config/desk_calendar.json`，核查工具 `scripts/desk_calendar_check.py`。
09:20 简报由 `scripts/desk_open_brief.py` 生成到 `reports/desk/open_brief_*.md/json`。

## 工作流

1. **日常只读循环（无 LLM 依赖）**
   - 14:25/14:28 信号 → 14:29 篮子构建+SHA256 同步 → QMT 模型 14:30–14:55
   - 15:05 快照解析 → 15:10 对账 → 18:40 健康行
   - 主控运行 `scripts/desk_brief.py` 生成只读主管简报，汇总市场/信号/
     快照/健康告警/研究流水线待决/人工待办；只给事实与决策队列，不下单。
2. **异常升级**
   - 健康告警/差异 → 主控派 W-H 任务做 Windows 侧取证（日志/文件/哈希）
     → 需要独立判断时调用 `scripts/codex_redteam.py`（只读 sandbox）
     → 仍不能解释则列为用户决策项；不自行修复上游激活下游。
3. **变更审计**
   - 主控实现并提交 → 生成不可变 `review/<sha>/` 副本 → Codex/桌面红队
     只读审计 → 通过后才部署/运行；执行模型投放由
     `scripts/deploy_builtin_models.py`（默认 dry-run；`--apply` 由用户执行）。
4. **研究流水线**
   - 主控用 `PRINCIPLES.md`/`GOALS.md`/`docs/EMPIRICAL_RESEARCH.md` 三件套
     判断新想法；`research_pipeline.py` 登记/N 单调/OOS 一次；
     红队独立复核；用户 decide；失败即关闭。

## 边界（硬）

- 只有 Linux 主控写生产代码/配置/结论；红队只读；W-H 仅按任务单写
  `win_harness` 工作区（及经批准的同步/投放目标）。
- 任何 LLM/agent 都不得调用下单接口；交易只由 QMT 内置模型在用户批准后执行。
- 不通过对话/Git 传完整账号/密钥；`.env` 不读不打印。
- 审计结论必须声明证据、失败模式、复现命令、盲区；无 P0/P1 明说，不制造发现。
- 同一错误第二次出现 → 固化为测试/健康行/守卫，不新增长期 prose。

## 已落地工具

- `scripts/desk_brief.py`：只读交易主管简报（`reports/desk/`）。
- `scripts/codex_redteam.py`：调用 Codex 只读红队审计并归档
  `reports/redteam/codex_*.md`（带 meta）。
- `scripts/dsh_local.py`：调用 Linux DeepSeek Harness headless 只读复核，
  归档 `reports/redteam/dsh_local_*.md`（带 meta）；Linux 端凭据位于
  `~/.dsh/.env`，运行目录固定 `/root/dsh_desk` 避开项目 `.env`。
- `scripts/desk_tca.py`：Execution TCA 分析师——从内置快照订单+本地日线
  基准计算成交/废单统计与滑点（无成交时指标为 null，不写 0），输出
  `reports/desk/tca_*.md/json`；局限：快照无订单到达时间戳，不能算 arrival mid。
- `scripts/desk_daily_recon.py`：Middle/Back Office 每日对账——账户算术、
  持仓市值汇总、浮盈亏、前快照日度变动、股票目标 vs 实际差异，输出
  `reports/recon/daily_recon_*.md/json` 与 `logs/daily_recon_state.json`。
- `docs/role_task_templates_20270101.md`：TCA / 独立模型验证等按需角色任务模板。
- `scripts/compliance_surveillance.py`：合规/交易监控每日只读扫描
  （黑名单/ST 持仓与目标、非 tick 价、单笔>10万、重复签名、废单率、
  负持仓、人工锁），输出 `reports/compliance/compliance_*.md/json`。
- `scripts/ci_gate.py`：本地 CI 门（pytest + 必需文档 + 研究登记校验），
  输出 `reports/ci/ci_*.md/json`；`scripts/backup_state.py`：无密钥状态备份
  到 `backups/state_*.tar.gz` + sha256 清单；`scripts/restore_drill.py`：
  解包校验最新备份（18/18 文件通过）。
- `scripts/risk_precheck.py`：交易前跨模型风控预检（股票单票5%/行业30%、
  CB 腿70%、预计单笔>10万、负持仓、人工锁），输出 `reports/risk/risk_precheck_*`。
- 邮件关闭期间告警写 `logs/alerts_local.jsonl` 本地 outbox（不丢失）。
- `scripts/sync_p3_baskets.py`、`deploy_builtin_models.py`、
  `builtin_snapshot.py`、`scripts/research_pipeline.py` 等既有链路。
- `scripts/analyst_overlay_plan_monitor.py`：分析师调低 overlay 的 plan-only 前向观察
  （默认不改信号；由 `desk_brief.py` 收盘后每日记录）。

## 职责矩阵（RACI，2027-01-02 优化）

| 工作项 | 负责执行（R） | 审批/知会（A/C） | 主通道 | 边界 |
|---|---|---|---|---|
| 日常代码/文档/数据清理/脚本修复 | Linux Claude（Head of Desk） | 用户知会；独立复核按需 | Git + CI | 不改变资金/参数/实盘权限 |
| 研究假设登记、回测、判读 | Linux Claude（研究） | 用户 decide（A）；红队独立复核（C） | `research_pipeline.py` + `review_pack` | 预注册、N 单调、OOS 一次；不得调参续命 |
| 参数/配置/资金/实盘开启 | 用户（CIO） | Linux Claude 准备变更包（R） | `decisions_registry.md` + 预登记三件套 | 任何策略参数变更须 A/B + 用户确认 |
| QMT 模型导入/启动/登录/截图 | Windows GUI（Codex computer-use，仅按任务授权） | 用户（A）；Linux 记录（C） | Codex thread + `outbox` 报告 | 只按白名单操作；绝不点击下单/execute 运行 |
| Windows 文件/任务/日志只读取证 | Windows headless（SSH/W-H） | Linux 派单与归档 | `win_harness` / SSH | 只读优先；写操作须具体点名单/任务 |
| 独立红队代码/模型复核 | Codex CLI 或 Linux DSH（二选一主责） | Linux 响应整改 | `reports/redteam/` | 不重复双跑同一任务；只读、无下单 |
| 盘前/收盘/中后台自动检查 | 确定性脚本（健康行/对账/合规/TCA） | Linux 处理异常；用户看决策队列 | `reports/desk|recon|compliance` + 健康行 | 异常进健康行/事件台账；不静默跳过 |
| 人工决策队列/周会 | 用户 + 三名成员 | 金融 A 主持、金融 B 研究复核、IT/Ops 运维 | `weekly_review` + `review_pack` + 决策登记册 | 周度例会只处理异常/待批/复验 |

**三人团队建议分工**：金融 A=Head of Desk/投委会（组合风险、券商、资金、最终审批）；
金融 B=研究负责人（假设设计、证据复核、CB 信用/基本面、红队验收）；
IT/Ops=平台/数据/安全/QMT Windows 运维与发布回滚。关键账号/模型操作至少双人可接手；
同一错误第二次出现 → 固化为测试/健康行/守卫，不新增长期 prose。

**授权分层**：① 日常修复/文档/清理/已批准规则内例行运行 → Head of Desk 可直接做并登记；
② 研究 decide、参数/配置、资金与实盘开关 → 用户明确批准；③ 不可逆/对外发送/真实下单 → 永远人工确认。
AI 通道主责不重叠：Codex 桌面负责 GUI；SSH/W-H 负责 Windows 只读取证；Codex CLI/Linux DSH 负责独立代码审计。
