# A股交易台运行日历（华尔街分工 × 中国国情）

> 原则：借华尔街的**分工、检查点、maker-checker、独立验证、每日对账**，
> 不照搬美股的交易时段/制度。所有时间均为北京时间（Asia/Shanghai），
> 交易日一律以 `data_store/meta/trade_calendar.parquet` 为准（闸门二十五）。
> 机器可读日历：`config/desk_calendar.json`；核查工具：`scripts/desk_calendar_check.py`。

## 1. 为什么这样排

| 华尔街惯例 | A股/中国调整 | 我们的落点 |
|---|---|---|
| 盘前研究晨会、盘前风控会 | A股无盘前连续交易；09:15-09:25 集合竞价，09:25 后不能撤单 | 09:03 外围快照 → 09:05 gap → 09:10 QMT 探针 → **09:20 开盘前交易台简报** |
| 开盘执行/盘中盯盘 | 09:30-11:30、13:00-15:00，**午间休市**；股票 T+1、涨跌停 | 不在开盘追单；本策略在 14:25/14:28 生成信号、14:30-14:55 QMT 内置模型执行 |
| 收盘执行/收盘价估值 | 15:00 收盘；不接受盘中价当收盘价 | 15:05 内置快照解析（快照自带价须≥15:00）→ 15:10 对账 |
| 中后台 EOD 对账/P&L | T+1 资金/持仓、佣金/印花税（卖出千 0.5）、委托价 tick | 15:15 每日对账、15:20 合规+TCA、15:42 实盘vs回测；差异进台账 |
| 晚间研究/次日准备 | 美股/ADR/A50 只影响 A股跳空；22:35 新闻联播、22:48 预检 | 17:00 日更 → 18:15 研究快照 → 18:40 健康行 → 18:45 主管简报 → 22:xx 新闻 |
| 周/月/季度例会 | 中国长假/调休、政策会议窗口、财报季 | 周一 CB 周更/成分归档；周日数据洞扫描；每月首个交易日 CB 调仓/regime；事件只作背景 |

**硬边界不变**：只有 QMT 内置 Python 模型能 `passorder`；默认
`EXEC_ENABLED=False`；任何 LLM/agent 不下单；外盘信号只改跳空不改收盘方向；
参数/部署/开启执行需用户批准；15% 回撤熔断 禁买允卖、人工确认恢复。

## 2. 交易日时间表（北京时间）

### 2.1 盘前（07:00-09:20）

| 时间 | 动作 | 负责角色 | 工具/产物 | 中国国情要点 |
|---|---|---|---|---|
| 07:03 | 数据质量检查 | Data Ops | `data_quality_check.py` | 先判交易日；节假日不按星期几推算 |
| 07:30（周一） | 指数成分归档 | Data Ops | `archive_index_members.py` | 防覆盖式源丢当期成分 |
| 07:30（周日） | 数据洞覆盖扫描 | Data Ops | `calendar_coverage_scan.py` | 周日无交易 |
| 08:10 | CB 当月快照补齐/月调仓准备 | CB Data Ops | `build_cb_snapshot_recent.py` | 快照日收盘后才可用，次日执行（snapdelay） |
| 08:20 | qfq 漂移检查 | Data Ops | `qfq_drift_check.py --top 30` | 除权日/复权口径 |
| 09:03 | 盘前检查 + 外围快照 + MA10 清单 | Head of Desk | `preopen_check.py` → `logs/preopen_snapshot_YYYYMMDD.json` | 美股/A50/ADR/USDCNH 只作 gap 提示 |
| 09:05 | gap 多特征 nowcast | Research | `gap_nowcast.py --apply` | 美股只改跳空；拆 gap/intraday |
| 09:05 | CB 到期/强赎硬提醒 | CB Risk | `cb_expiry_alert.py` | 公告源最后交易日 |
| 09:10 | QMT 内置快照模型存活探针 | Windows Ops | `qmt_health_alert.py` | 读 QMT 日志 QMT_SNAPSHOT 5分钟新鲜度；未登录/模型停→告警 |
| **09:20** | **开盘前交易台简报（盘前会）** | Head of Desk | `desk_open_brief.py` → `reports/desk/open_brief_*.md/json` | 09:15-09:25 集合竞价，不追单；只读确认清单 |

### 2.2 盘中（09:30-15:00）

| 时间 | 动作 | 负责角色 | 工具/产物 | 说明 |
|---|---|---|---|---|
| 09:30-11:30 | 上午连续交易 | QMT 内置模型（仅执行窗口）/ Risk | 链路由健康行与告警守卫 | 股票 T+1；不因隔夜外盘追方向 |
| 11:30-13:00 | 午间休市 | Head of Desk（只读） | 告警/新闻/状态检查 | 不产生成交；不按中午消息追单 |
| 13:00-14:25 | 下午连续交易 | QMT/ Risk | — | 无新增自动交易；异常升级 |
| 14:25 | Track A 股票信号 | Strategy | `daily_signal_a_grouped.py` → `signal_a_g0/g1.json` | 调仓日按 `rebalance_schedule.py` |
| 14:28 | CB 信号 | Strategy | `cb_signal.py` → `signal_cb_latest.json` | 月度 snapdelay；非调仓日仅风险过滤 |
| 14:29 | 交易前风控预检 + 篮子同步 | Risk + Execution | `risk_precheck.py` → `sync_p3_baskets.py --build` | high violation 阻断同步；人工锁 fail-closed |
| 14:30-14:55 | QMT 内置模型执行窗口 | Execution | `MODEL_P3_STOCK_EXECUTE_SIM` / `MODEL_P2_CB_EXECUTE_SIM`（2027-01-02 按批准启用；旧 DAILY 默认禁用） | 日期元数据 511991；配置/资金闸门 fail-closed；15% 回撤禁买允卖；卖出先于买入 |
| 14:50 | 执行链缺失检查 | Execution | `check_execution_chain.py` | 14:30 链中断/CB 未执行发现 |
| 14:55 | QMT 终端健康检查 | Windows Ops | `qmt_health_alert.py` | 盘后快照前确认 |

### 2.3 收盘后中后台（15:00-16:00）

| 时间 | 动作 | 负责角色 | 工具/产物 | 中国国情要点 |
|---|---|---|---|---|
| 15:05 | 内置快照解析 | Middle Office | `qmt_snapshot_from_log.py` → `logs/qmt_snapshot_latest.json` + 日归档 | 只采信收盘后≥15:00 快照 |
| 15:10 | 目标 vs 实际对账 | Middle Office | `reconcile.py --track a` | 调仓日/信号日期核对 |
| 15:15 | 每日账户/持仓对账 + 基线 | Middle/Back Office | `desk_daily_recon.py`、`baseline_snapshot.py` | 45.14 等差异进 `reports/recon/` |
| 15:20 | 合规监控 + TCA | Compliance / Execution TCA | `compliance_surveillance.py`、`desk_tca.py` | 黑名单/ST/非 tick/单笔>10万/废单率 |
| 15:40 | CB 月度调仓验证 | CB Ops | `verify_cb_monthly_rebalance.py` | 仅调仓日，非调仓日跳过 |
| 15:42 | 实盘 vs 回测跟踪 | Research | `live_performance_track.py` | 口径/路径不可比需标注 |
| 15:45 | 做T信号结算 | Strategy | `settle_t_signals.py` | 做T仅持仓票底仓、1/3 仓 |
| 15:55 | 执行成本拉取 | Execution TCA | `measure_execution_costs.py --pull` | 无成交/缺数据写 None |

### 2.4 晚间数据/研究/治理（17:00-23:00）

| 时间 | 动作 | 负责角色 | 工具/产物 |
|---|---|---|---|
| 17:00 | 全市场日线更新 | Data Ops | `daily_data_update.py` |
| 17:42 | 指数/regime 回填 | Data Ops | `web.scheduler._update_daily_data` |
| 17:50 | 配置一致性闸门 | Model Risk | `check_config_alignment.py` |
| 18:10 | 单位一致性审计 | Data Ops | `unit_consistency_check.py` |
| 18:15 | 每日市场结构快照 | Research | `market_daily_study.py` |
| 18:20 | 次日状态概率 | Research | `market_state_forecast.py` |
| 18:25 | 预测台账 | Research | `prediction_ledger.py auto-base/score/report` |
| 18:40 | 健康行（每日含周末，dead-man） | Risk/Ops | `daily_health_line.py` |
| 18:45 | 收盘后交易主管简报 | Head of Desk | `desk_brief.py` |
| 19:10 | P0 告警清扫 | Ops | `p0_alerts.py --sweep` |
| 19:37 | ETF 晚间补跑 | Data Ops | `_update_etf_daily` |
| 19:45 | ETF 专项预测台账 | Research | `prediction_ledger_588000.py` |
| 20:00 | 本地 CI + 状态备份 + 恢复演练 | Model Risk/DevOps | `ci_gate.py`、`backup_state.py`、`restore_drill.py` |
| 22:35 | 新闻联播/全球快讯 | Research | `news_capture.py` |
| 22:40 | tick 新鲜度兜底 | Data Ops | `check_tick_freshness.py` |
| 22:45 | 消息面候选事件 | Research | `news_event_ledger.py` |
| 22:48 | 次日预测前置预检 | Research | `news_precheck.py --date $(date +%F) --lookback 1` |

## 3. 周/月/季节奏

- **周一**：06:30 CB 全量周更；07:30 指数成分归档；09:20 开盘前简报；周内按上表。
- **周日**：07:30 数据洞覆盖扫描；20:00 后无交易，不开新研究假设除非过筛选门槛。
- **每月 1 日 08:00**：regime 面板刷新 + 前向纸面；首个交易日 CB 调仓（snapdelay）。
- **季度/政策窗口**：两会、政治局会议、中央经济工作会议、LPR/MLF、财报季只作
  A 层背景；B 层事件必须结构化、可回测、T+1 开盘、过闸门十九/MDE/OOS。
- **周末复盘（周六）**：`scripts/desk_weekly_review.py` 生成 `reports/desk/weekly_review_YYYYMMDD.md/json`（本周市场/组合对账/健康告警/研究队列/数据质量/新闻覆盖/日历/下周准备）；
- **每周研究审阅**：用 `scripts/review_pack.py` 看研究假设待 decide、工程候选、结论复核；人类决定，不自动通过。

## 4. 角色与升级路径（华尔街分工映射）

| 华尔街职能 | 本台角色 | 权限 |
|---|---|---|
| CIO / 投委会 | 用户 | 资金/参数/实盘/开启 EXEC_ENABLED/例外批准 |
| Head of Desk / 交易主管 | Linux Claude | 只读汇总、代码/配置/流程写入（需提交+测试），不下单 |
| Execution Desk | QMT 内置模型 + 篮子同步 | 唯一 passorder；默认禁用；日期闸/人工锁/风控 |
| Risk / CRO | `risk_precheck.py`、`execution/risk.py`、熔断 | 确定性 veto；禁买允卖；15% 线人工恢复 |
| Middle Office | `desk_daily_recon.py`、`reconcile.py`、TCA | 对账、差异清单、不修改订单 |
| Compliance / Surveillance | `compliance_surveillance.py` | 黑名单/ST/价格/单笔/废单率告警 |
| Data Ops | 数据质量/单位/血缘/qfq/覆盖 | 异常可见；修复需独立源确认+备份 |
| Model Risk / 红队 | Codex A、Linux DSH C、Windows headless、桌面 DSH B | 只读复核；无下单/无写生产 |
| Windows Ops | DeepSeek Harness headless Session 0 | 按任务单取证/同步工作区 |

**升级顺序**：确定性告警/健康行 → 主控只读定位 → Windows 取证 → 红队独立
复核 → 仍不解升级用户决策；不自行修复上游激活下游（闸门二十）。

## 5. 当前落地与待办

- 已安装 crontab v3（`deploy/crontab_quant_20270104.txt`，2027-01-01 23:48:40 安装），
  覆盖上表全部检查点，含 09:20 `desk_open_brief.py`；核查 0 missing。
- 核查：`.venv/bin/python scripts/desk_calendar_check.py`（对照已安装 crontab 与
  `config/desk_calendar.json`，缺失项退出 1；产物 `reports/desk/calendar_check_*.md/json`）。
- 已知未闭环（非排程问题）：QMT 内置模型已通过 GUI 导入，只读快照 `P2_SNAPSHOT_V5` 运行中（execute 模型已保存未启动）；45.14/43.88 对账差额已关闭（QMT `total=cash+m_dCurrMargin`，gap 为 CB 估值口径差）；NAV/纸面账本已于 2026-12-31 按 30/70 重置为种子 1.0；002028 已澄清为旧外部 Matrix 账户历史伪影、当前内置账户无该券；600000 100 股已决定保留（测试遗留，监控）；tick 采集缺口（券商无法开通 XtMiniQmt，已按方案 C 暂停、告警保留）；邮件维持暂时关闭（本地 outbox）；真实 1M 账户/QMT 权限待券商。
- 自动化边界：预测人工三层登记、研究 decide、参数变更、实盘开启仍需用户；其余
  数据/对账/健康/告警/CI/备份按本日历自动运转。
