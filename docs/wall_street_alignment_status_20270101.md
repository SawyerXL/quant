# 华尔街岗位/流程对标状态（2027-01-01 更新）

> 参照机构交易台的前台/中台/后台/治理四层职责，标注当前覆盖度：
> ✅ 基本覆盖（代码+流程可执行） / 🟡 部分覆盖（有工具但缺闭环或验证） /
> ⛔ 缺口 / N/A 不适用于 1M 自营。

## 前台 Front Office

| 华尔街职能 | 我们现状 | 覆盖 | 余缺 |
|---|---|---|---|
| CIO / 投资委员会 | 用户最终审批；PRINCIPLES/GOALS/decisions_registry/desk_brief | 🟡 | 固定例会/绩效复盘、投委会决议留痕 |
| 基金经理 / 组合构建 | 30/70 配置已应用；信号→篮子自动；每日对账目标vs实际 | 🟡 | 再平衡漂移带、现金/流动性缓冲规则、风险预算动态监控 |
| 卖方/买方研究（基本面/宏观/舆情） | daily market study、news_event_ledger、财报表（非PIT已判无alpha） | 🟡 | 结构化宏观日历/事件评分卡；当前无稳定 alpha 证据，不扩编 |
| 量化研究 / 因子研究 | research_pipeline（预注册/N/OOS一次/MDE）、DSR 模板、回归/审计 | 🟢 | 因子/策略版本注册表；独立模型验证定期化 |
| 交易执行 / Execution Desk | QMT 内置模型（默认禁用、日期元数据、人工锁、熔断、CB 卖出轮换）；TCA 脚本 | 🟡 | 真机 dry-run/smoke 未跑（模型文件格式/导入待你回 Windows 核实）；订单到达时间戳/部分成交/撤单监控缺失 |
| 销售/客户关系/投资者关系 | 基金说明书已做 | N/A（1M 自营） | 若接外部资金再评估 |

## 中台 Middle Office

| 华尔街职能 | 我们现状 | 覆盖 | 余缺 |
|---|---|---|---|
| 风控 / CRO | p2_risk/p3_stock_plan/risk.py；15% 熔断按策略1M权益、禁买允卖；健康行；确定性 veto | 🟢 | 跨模型/跨腿实时总敞口、日内亏损上限、下单频率上限、独立 pre-trade gateway、压力/流动性测试 |
| 交易前合规 | 篮子构建黑名单(56)+ST fail-closed | 🟡 | 实时黑名单/限售/合规库维护、人工 override 审计 |
| 交易监控 / Surveillance | compliance_surveillance.py（非tick/单笔>10万/重复签名/废单率/负持仓/人工锁） | 🟡 | 需时间戳/对手方字段才能做对倒/撤单频率/时间窗模式；合规定期复核签字 |
| Middle Office 对账 | desk_daily_recon.py：账户算术/持仓市值/浮盈亏/日变动/目标vs实际 | 🟡 | 45.14 差额根因待 QMT 原始字段；公司行动/分红/利息；T+1 可用资金；差异闭环 |
| Treasury / 资金 | cash_sweep；打新任务存在但失败 | 🟡 | 现金预测、新股申购重试、闲置现金收益、旧外部链遗留任务清理 |
| 数据治理 / Data Ops | 单位/身份/复权审计、覆盖检查、tick 新鲜度；日线 ingestion 前向 source+unit attrs + daily lineage log（2027-01-01 起） | 🟡 | **tick 采集 10-30 起缺口（xtquant 服务不可用）**；历史日线 lineage 未回填（显式 unknown/null）；数据备份验收 |
| 模型风险 / 独立验证 | Codex Red Team A、Linux DSH Red Team C、模板 B | 🟢 | 定期审计排程、finding 整改验收、模型清单/部署审批记录 |

## 后台 Back Office

| 华尔街职能 | 我们现状 | 覆盖 | 余缺 |
|---|---|---|---|
| 交易确认/清算 | 快照 positions/orders + reconcile | 🟡 | 当前无成交，链未跑通；结算/资金交收/T+1 可用性尚缺 |
| 基金会计 / NAV / P&L | qmt_nav_track / live_performance_track / desk_daily_recon | 🟡 | NAV/paper 账本停 10-27（需迁 builtin snapshot）；费用/税/逐日归因（腿/行业/个券） |
| 对账差异管理 | reconcile + daily_recon + incidents_registry | 🟡 | 600000 多仓待裁定；002028 清零证据缺；45.14 open |
| IT / 平台 SRE / DevOps | 585 tests、ci_gate、backup_state、cron、health line、SSH隧道；只读 review_pack 人工队列 | 🟡 | QMT 断线 DR 演练、密钥轮换、告警邮件已临时关需替代通道；人工队列需人逐项处置 |
| 内部审计 / 红队 | Codex + Linux DSH + Windows headless + 桌面 DSH + 两本登记册 | 🟢 | 定期审计、整改闭环追踪 |

## 治理与灾备

| 职能 | 现状 | 覆盖 | 余缺 |
|---|---|---|---|
| 政策/原则 | PRINCIPLES.md / GOALS.md / EMPIRICAL_RESEARCH / CLAUDE.md | 🟢 | 定期评审删冗余、规则机械化盘点落地 |
| 决策/事故台账 | decisions_registry.md / incidents_registry.md | 🟢 | 自动关联提交/告警、整改验收状态字段化 |
| 业务连续性/DR | qmt_down_contingency 文档；backup_state 脚本 | 🟡 | 恢复演练（RTO/RPO）、Windows 配置备份/密钥轮换、QMT 登录失败演练 |
| 法务/税务/审计合规 | 不适用当前规模 | N/A | 若资金外部化再补 |

## 当前最关键的未对齐项（按风险排序）

1. **执行链真机验收**（模型文件加密格式/导入/重启后模型列表 + dry-run/smoke/5日仿真）——Windows 侧待你回来确认。
2. **对账差异闭环**：45.14 差额（需新版 snapshot 原始账户字段）、600000 多仓、002028。
3. **tick 数据与数据治理**：xtquant 服务不可用/历史缺口；qfq 002086 已修（2027-01-01）；日线 ingestion 前向 source+unit+lineage 已实装（历史未回填）。
4. **跨模型实时风控与订单生命周期**：独立 pre-trade gateway、日内亏损/下单频率/跨腿敞口、订单时间戳与 TCA 实成交。
5. **运维韧性**：CI 定时化、备份恢复演练、DR 演练、邮件关闭后的告警替代通道（健康行文件/仪表板）。
6. **治理制度化**：定期投委会/模型验证排程、finding 整改验收、决策登记与部署联动。


## 2027-01-01 夜更新（本轮补齐）

- 新增 `scripts/review_pack.py`：只读汇编 3 个待人类 decide 的假设、14 个 evolution candidates、10 条 needs_review 结论，输出 `reports/desk/review_pack_20270101.{md,json}`；不替代人类决定。
- 修复 `check_execution_chain.py` 节假日误报：按 trade_calendar 跳过非交易日并写 clean skipped state；健康行告警 8→7。
- 日线 ingestion 前向血缘：`AkshareSource`/`MCPSource` 在返回 DataFrame.attrs 打 `source`+`unit`，ETF/指数写入口显式 source；`save_daily` 追加 `data_store/meta/lineage/daily_YYYYMMDD.jsonl`（缺失标签显式 unknown/null，不从数值猜）。历史文件暂不可回溯。
- 本地 CI 585 passed；三个提交 eba744d / ef81899 / 4570dec。
