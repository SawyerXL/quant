# 工程自进化台账（自动生成，勿手改）

- as_of: 2026-12-27T05:40:08+00:00
- 候选总数: 14；audit_ok=True

| ID | 状态 | 层 | 优先级 | 标题 | 证据 |
|---|---|---|---|---|---|
| EV-0bb8c4fe | candidate | ops | P2 | 健康行告警: 链隔离锁状态不可读(SSH失败)——未知≠无锁, 请人工核对 | logs/daily_health_line.json: 链隔离锁状态不可读(SSH失败)——未知≠无锁, 请人工核对 |
| EV-2dff337b | candidate | execution | P1 | 健康行告警: 负持仓伪影 1 只: ['002028'] (执行层已按0隔离, 修复窗口 2026-10-29 前) | logs/daily_health_line.json: 负持仓伪影 1 只: ['002028'] (执行层已按0隔离, 修复窗口 2026-10-29 前) |
| EV-3548e59b | candidate | research | P2 | 策略守护: 有策略处于 watch/retired/unknown | logs/strategy_guard_state.json: combo_30_70:unknown,combo_40_60:unknown,cb_leg_n60:unknown,stock_leg_2x20:unknown |
| EV-35bad676 | candidate | data | P1 | 周检未通过: 行情/量价比值 | weekly_data_quality_20261226.json: 59只 amount/volume 偏离均价±20% |
| EV-621f9152 | candidate | ops | P2 | 健康行告警: 链隔离锁: 不可读(SSH失败) (源=win_ssh_fail) | logs/daily_health_line.json: 链隔离锁: 不可读(SSH失败) (源=win_ssh_fail) |
| EV-9633151b | candidate | data | P1 | 周检未通过: 停复牌/停复牌专表 | weekly_data_quality_20261226.json: 无独立停复牌表；停牌只能从日线缺失/close<=0推断。此检查为推断口径，非独立源。 |
| EV-9663728c | candidate | data | P1 | 周检未通过: 行情/近20交易日缺失 | weekly_data_quality_20261226.json: 1只缺失近20交易日数据 |
| EV-a24083f4 | candidate | ops | P2 | 健康行告警: tick新鲜度状态异常: ssh: connect to host 127.0.0.1 port 2222: Connection refused  | logs/daily_health_line.json: tick新鲜度状态异常: ssh: connect to host 127.0.0.1 port 2222: Connection refused  |
| EV-c4b12842 | candidate | prediction | P2 | 健康行告警: 方向台账只有 auto-base，无人工三层预测: 2026-12-28 (rows=1, auto=1); 需补 A/B/C/D 登记或明确说明 | logs/daily_health_line.json: 方向台账只有 auto-base，无人工三层预测: 2026-12-28 (rows=1, auto=1); 需补 A/B/C/D 登记或明确说明 |
| EV-c65cdba2 | candidate | data | P1 | 周检未通过: 分红除权/负/未来/非交易日 | weekly_data_quality_20261226.json: 负派息0, 未来除权日1, 除权日缺失48, 除权日非交易日(2019+)0 |
| EV-e40f7869 | candidate | data | P1 | 周检未通过: 分红除权/分红覆盖与新鲜度 | weekly_data_quality_20261226.json: 覆盖1338只, 宇宙内无分红记录21只, as_of=2026-12-26 12:47:57 |
| EV-e7cbe821 | candidate | general | P2 | 健康行告警: CB趋势过滤纸面账本停滞: 最新2026-10-27 < 上一交易日2026-12-25 | logs/daily_health_line.json: CB趋势过滤纸面账本停滞: 最新2026-10-27 < 上一交易日2026-12-25 |
| EV-ea674f84 | candidate | research | P2 | 结论复核: 10 条结论被数据写入标需复核 | logs/conclusion_review_state.json: pool30_vs_800_draw,pool_contribution_neg,s68_four_arms,timing_effect,component_effect,pool30_negative_alpha,lookahead_constan |
| EV-f87ede46 | candidate | general | P2 | 健康行告警: 卫星100w5w账本停滞: 最新2026-10-27 < 上一交易日2026-12-25 (18:25 cron?) | logs/daily_health_line.json: 卫星100w5w账本停滞: 最新2026-10-27 < 上一交易日2026-12-25 (18:25 cron?) |

闭环：scan → candidate → accepted(人) → implemented → verified(人+测试/证据) → promoted(人, runbook/test/gate/skill/doc)。
