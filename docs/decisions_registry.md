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
| 2027-01-02 | QMT 只读快照 P2_SNAPSHOT_V5 部署（Codex GUI 导入，模拟模式只读运行）；45.14/43.88 对账差额按 QMT `total=cash+m_dCurrMargin` 根因关闭 | 用户 | docs/incidents_registry.md / commit 7e0aa03 / memory windows-codex-computer-use-20270102 | 执行观测 |
| 2027-01-02 | 券商无法开通 XtMiniQmt 权限 → tick 前向采集按方案 C 暂停（`config/tick_collection_status.json` paused=true）；健康行告警保留 | 用户 | docs/incidents_registry.md（2027-01-02 tick 暂停行） | 研究数据 |
| 2027-01-02 | 禁用 Windows 11 个遗留外链计划任务（MatrixAutoStart/Quant-StopLoss/Quant-T0/T0Watch/TrackACheck/TrackA_Daily/Setup/RepairRebal/IPO-0920/Fix_002028_1000/1330） | 用户 | docs/windows_legacy_tasks_cleanup_20270102.md / commit 6c36143 | 执行安全 |
| 2027-01-02 | 3 个待 decide 假设按预注册判据判 failed（box_breakout / shortline_video_proxy / cb_conversion_arb）；10 个已解决工程候选 retire | 用户 | logs/research_pipeline.jsonl (seq 13-15) / logs/evolution_ledger.jsonl (seq 15-24) / reports/desk/review_pack_20270102.md | 研究治理 |
| 2027-01-02 | 600000 100 股处置：保留为 P3 smoke 测试遗留（不自动卖）；黄金/现金不处理 | Claude（用户授权按最优方案决定） | docs/002028_600000_forensics_20270102.md；成本 10.2403/现价 11.58/市值 1,158/浮盈 +133.97；非策略持仓 | 模拟账户观测；recon/compliance 继续标 stock_extra（低级别）；不启动 execute 模型/不下单；未来真实账户独立无残留 |
| 2027-01-02 | 邮件告警通道：维持暂时关闭（ALERT_EMAIL_ENABLED!=1），本地 outbox + 健康行告警继续；模拟期不恢复邮件外发 | Claude（用户授权按最优方案决定） | monitoring/alerts.py；用户 2027-01-01 原决定；当前 3 条已知告警会形成日常噪音 | 告警不丢失（local JSONL）；实盘前/告警降噪后再评估恢复 |
| 2027-01-02 | 10 条历史结论：维持 needs_review/冻结，不引用未复验结论；不沿用旧数值进入当前 30/70 决策 | Claude（用户授权按最优方案决定） | logs/conclusion_review_state.json；历史写库依赖交集 | 研究治理；后续引用前按 `conclusion_deps.py` 依赖表逐条复验 |
| 2027-01-02 | 剩余 3 个工程候选（策略守护 unknown / 旧日期预测占位 / 结论复核）按 monitor/已转移关闭，evolution 14/14 retired | Claude（用户授权按最优方案决定） | evolution_ledger seq 26-28；audit_ok=true；review_pack pending_hypotheses=0, evolution_candidates=0, conclusions_needs_review=10 | 工程队列清空；结论治理与周一人工登记仍由对应流程跟踪 |
