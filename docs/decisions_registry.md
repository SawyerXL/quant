# 决策登记册（Decision Registry）

> 记录会影响资金/风险/架构/执行权限的决定：日期、决定、批准人、依据、影响范围。
> 只追加；变更需新行引用旧行。与 CLAUDE.md/PRINCIPLES.md 一起作为审计依据。

| 日期 | 决定 | 批准人 | 依据/引用 | 影响 |
|---|---|---|---|---|
| 2026-11-17 | QMT 内置 Python 唯一执行通道；外部 xtquant/MiniQMT 冻结 | 用户 | docs/qmt_builtin_only_runbook_20261117.md | 执行架构 |
| 2026-12-14 | 30/70 配置应用（股票 300k / CB 700k），实际持仓未再平衡 | 用户 | memory alloc-30-70-config-applied-20261214 | 资金配置 |
| 2026-12-31 | 采用多智能体 desk 分工：Linux 主控/红队/Windows Ops/用户审批 | 用户 | docs/agent_desk_roles_20270101.md | 协作 |
| 2026-12-31 | 内置快照为主源，健康行/reconcile 切 builtin snapshot；旧外部链保留为历史 | 用户 | commit b1a0442 | 观测/对账 |
| 2026-12-31 | 执行模型每日化+默认 EXEC_ENABLED=False；日期元数据 511991 闸 | 用户 | commit ba66638 | 执行安全 |
| 2027-01-01 | 熔断基准改策略名义权益 1M（15% 禁买允卖）；manual_exec_lock 同步闸 | 用户（继续授权） | commit a8890ed | 风控 |
| 2027-01-01 | 允许桌面红队 GUI 模型导入（不点击运行）；后改为文件投放方式 | 用户 | commit 6d767de / 部署记录 | 执行部署 |
| 2027-01-01 | 保持外部链冻结；不因旧 .env 恢复外部自动任务（待清理遗留任务） | 待用户确认清理方式 | docs/agent_collaboration_protocol_20261231.md §6 | 遗留链 |
| 2027-01-01 | 暂时关闭邮件告警（默认 ALERT_EMAIL_ENABLED!=1 跳过；日志保留跳过事件） | 用户 | commit 365fc53 | 告警通道 |
| 2027-01-01 | 交易日 crontab v2 安装：交易前风控预检→篮子同步、15:15 对账/15:20 合规+TCA、18:45 主管简报、20:00 CI+备份+恢复演练 | 用户 | deploy/crontab_quant_20270101.txt（23:27:44 安装） | 自动运转 |
| 2027-01-01 | 只读人工审阅包（review_pack.py）；非交易日跳过执行链检查；日线 ingestion 前向 source+unit 标签+append-only lineage（历史不回填不猜） | 用户（继续授权） | commit eba744d / ef81899 / 4570dec | 治理/数据血缘 |
| 2027-01-01 | A股交易台运行日历中国化：借华尔街分工/检查点（盘前会09:20、收盘执行14:30-14:55、盘后对账、晚间研究、周月节律），时间/制度/假期按中国A股调整；新增开盘前简报+日历核查 | 用户（继续授权） | docs/desk_operating_calendar_cn_20270104.md / config/desk_calendar.json | 治理/运行节奏 |
| 2027-01-01 | 交易日 crontab v3 安装（含 09:20 开盘前简报）：`desk_calendar_check.py` 0 missing | 用户 | deploy/crontab_quant_20270104.txt（23:48:40 安装） | 自动运转 |
| 2027-01-01 | 消息面机制修复：官方源(证监会/上交所/深交所/财政部/中国政府网)为一等源+源覆盖状态；预检照交易日历最小7天窗口；FEED_INCOMPLETE 阻断预测登记 | 用户（继续授权/纠错） | scripts/news_capture.py / news_precheck.py / prediction_preflight.py | 研究/消息面治理 |
| 2027-01-02 | 批准 NAV/纸面账本方案A：归档旧账，2026-12-31 重置 NAV 起点=1.0（30/70 300k/700k）；satellite 统一核心1M；不伪造缺口桥接 | 用户 | docs/nav_paper_migration_decision_20270102.md | 观测/纸面账本 |
