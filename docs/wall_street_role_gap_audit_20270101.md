# 对比华尔街交易公司岗位职责的缺口审计（2027-01-01）

> 目的：以机构 desk 的完整岗位/流程为清单，对照我们当前 3 人 + 多智能体
> 自动化体系，找“会直接影响资金安全或收益质量”的缺漏。
> 原则：1M 自营 + 3 人团队不照搬机构编制，按风险优先级补最小可用版本。

## 岗位/职能对照

| 机构职能 | 我们现状 | 缺口（按重要性） | 建议优先级 |
|---|---|---|---|
| CIO / 投资委员会 | 用户最终审批；Linux 交易主管简报 | 缺正式投资政策/决策记录（每次配比/参数裁定未集中入册）、定期业绩复盘会 | P1 |
| 基金经理/组合构建 | 30/70 定案；信号+篮子自动生成 | 缺组合层目标 vs 实际漂移监控、再平衡阈值政策、现金/流动性缓冲规则 | P1 |
| 量化研究/因子研究 | research_pipeline（预注册/N/OOS 一次/MDE）+ experiments | 缺因子/模型版本注册表、研究覆盖率与失败台账检索；DSR/walk-forward 模板刚补未强制 | P1 |
| 基本面/宏观/舆情研究 | 每日研究轨道、news_event_ledger、财报表（非 PIT） | 财报/宏观/新闻只有数据采集，缺结构化评分卡与影响跟踪；无专职宏观日历 | P2 |
| 交易执行/Execution Desk | QMT 内置模型（默认禁用）+ basket sync | 未完成 1 日 dry-run→smoke→5 日仿真；缺订单级 TCA（到达价/VWAP/滑点/成交率/废单率）、部分成交/撤单处理 | **P0** |
| 风控/CRO | p2_risk/p3_stock_plan/risk.py、15% 熔断、tick/整手/集中度 | ①内置模型未接 `manual_exec_lock`；②缺跨模型/跨腿实时总敞口与日内亏损上限、下单频率/错单熔断；③独立 pre-trade gateway 与策略代码同一文件；④002028 历史负持仓仍无清零证据 | **P0** |
| 交易前合规/ Surveillance | 黑名单/ST/涨跌停/停牌检查部分在模型内 | 缺禁买名单强校验（56 只黑名单未注入 QMT 模型）、异常交易监控（对倒/频繁撤单/异常价格）、人工 override 审计 | P1 |
| Middle Office / 对账 | builtin snapshot + reconcile + health line | 仅 target vs positions；缺每日现金/NAV/持仓/成交对账签字、公司行动/分红/利息、T+1 可用资金、broken trade 台账；今日 600000 多仓已告警未闭环 | **P0** |
| Back Office / 基金会计 | qmt_nav_track/cash_sweep 部分 | 缺独立 NAV/P&L 逐日归因（按腿/行业/个股）、费用/税/现金收益核算；旧 NAV/paper 账本停在 10-27 | P1 |
| Treasury / 资金 | 现金调度、打新、货基/逆回购 | 缺现金预测（新股/保证金/费用）、资金对账、闲置现金收益归因；旧外部打新任务状态待查 | P2 |
| 数据治理/Data Ops | data_quality_check、qfq registry、身份守卫、周检 | tick 采集自 10-30 缺口（83/200，117 崩溃）；qfq 漂移 002086 未核；缺 data lineage/source+unit 标签全量落盘 | **P0/P1** |
| 平台工程/DevOps | pytest、cron、健康行、SSH 隧道、多智能体审查 | 缺 CI（本地 pytest 非自动门）、依赖/环境锁、备份与恢复演练（代码/数据/配置）、QMT 登录失败/崩溃的 DR 剧本 | **P0/P1** |
| 模型风险/独立审计 | Codex 只读审计 + 桌面 DeepSeek 红队 | 刚建立；缺定期审计排程、finding 台账与整改验收、模型部署审批记录 | P1 |
| 网络安全/访问控制 | .env + SSH key + 账号末尾脱敏 | 缺密钥轮换/最小权限、交接双人复核、Windows 旧外部链 `.env` 与遗留任务未清理 | P1 |
| 灾备/BCP | 文档有 qmt_down_contingency | 缺定期演练（QMT 断线、SSH 断、数据源挂、Windows 重启）与恢复时间目标 | P1 |
| 销售/客户/IR/法务税务 | 基金说明书已做；个人资金不适用 | 暂不补（1M 自营）；如外部资金再评估 | P3 |

## 最该先补的 6 件事（可执行）

1. **执行链验收闭环（P0）**：模型文件已投放（`MODEL_P3_STOCK_EXECUTE_DAILY.py` /
   `MODEL_P2_CB_EXECUTE_DAILY.py`，SHA 已校验）；下一交易日 14:30–14:55 做
   dry-run plan 核对 → 用户批准小单 smoke → 5 日仿真；同步补订单级 TCA 报告
   （到达价/VWAP/滑点/废单率/成交率）。
2. **独立风控门（P0）**：内置模型加 `manual_exec_lock` 检查（或 sync 层在锁存在时
   拒绝投放/置 ABORT basket）；增加日内亏损上限、单日订单数上限、跨腿总仓位上限；
   002028 与多仓 600000 清零/处置由用户裁定并留痕。
3. **Middle/Back Office 每日对账（P0）**：在 builtin snapshot 基础上补
   cash/NAV/每日盈亏/费用/公司行动对账，输出每日 `reconciliation_report`，
   reconcile diff 必须闭环（当前 600000 多仓）。
4. **数据恢复（P0/P1）**：修 tick 采集（10-30 起缺口，Windows Task 崩溃，
   83/200 覆盖）；核 002086 qfq 漂移；补 2027-01-04 三层预测；
   恢复 stale NAV/paper 账本（改用 builtin snapshot）。
5. **运维韧性（P0/P1）**：备份代码/数据/配置（含 Windows `.env` 安全备份策略）、
   恢复演练、CI 自动跑 pytest/研究 gate、QMT 断线/重启 runbook 演练。
6. **治理与审计制度（P1）**：建立 `logs/decisions_registry.md`（每次参数/配比/
   EXEC_ENABLED 变更+批准人）、`logs/incidents_registry.md`（故障/告警/根因/整改）、
   定期 Codex/红队审计 + finding 台账；旧 Windows 遗留外部任务与 `.env` 决策待办。

## 备注

- 多智能体已按 `docs/agent_desk_roles_20270101.md` 分工：Linux 主控（交易主管）、
  QMT 内置模型（执行）、确定性代码（风控）、DeepSeek headless（Windows Ops）、
  Codex（只读红队 A）、桌面 DeepSeek（只读观察 B）、用户（CIO）。
- 下一步缺口关闭顺序按上表 P0 → P1；每项均走测试/健康行固化，不再新增纯 prose。
