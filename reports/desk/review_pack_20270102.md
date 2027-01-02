# 待人工审阅包（只读）

- 生成时间: 2027-01-02T07:51:18+00:00
- 性质: **只读汇编；不替人类做 decide / accept / 清 flags**
- 当前健康行: ts=2027-01-02 15:27:26，alerts=4，tunnel=up，daily_recon_ok=True，basket_sync_ok=True
- 最新周检: logs/weekly_data_quality_20270101.json（as_of=2027-01-01，FAIL=0）

## 1. 研究流水线：待人类 decide 的假设

（无）
## 2. 工程自进化候选

| ID | 优先级 | 层 | 事件 | 标题 | 证据 |
|---|---|---|---|---|---|
| EV-2dff337b | P1 | execution | candidate | 健康行告警: 负持仓伪影 1 只: ['002028'] (执行层已按0隔离, 修复窗口 2026-10-29 前) | logs/daily_health_line.json: 负持仓伪影 1 只: ['002028'] (执行层已按0隔离, 修复窗口 2026-10-29 前) |
| EV-c4b12842 | P2 | prediction | candidate | 健康行告警: 方向台账只有 auto-base，无人工三层预测: 2026-12-28 (rows=1, auto=1); 需补 A/B/C/D 登记或明确说明 | logs/daily_health_line.json: 方向台账只有 auto-base，无人工三层预测: 2026-12-28 (rows=1, auto=1); 需补 A/B/C/D 登记或明确说明 |
| EV-3548e59b | P2 | research | candidate | 策略守护: 有策略处于 watch/retired/unknown | logs/strategy_guard_state.json: combo_30_70:unknown,combo_40_60:unknown,cb_leg_n60:unknown,stock_leg_2x20:unknown |
| EV-ea674f84 | P2 | research | candidate | 结论复核: 10 条结论被数据写入标需复核 | logs/conclusion_review_state.json: pool30_vs_800_draw,pool_contribution_neg,s68_four_arms,timing_effect,component_effect,pool30_negative_alpha,lookahead_constant,a0_800_negative,cb_backtest_results,residual_upper_bound |

说明：台账原始候选状态均为 event=candidate；当前周检 FAIL=0、健康行 alerts=4（见下），不代表候选已关闭，需人类逐项 accept/retire。

## 3. 写库后待复核结论

| 结论ID | 标题 | 状态 | 原因数 | 最近写库 | 来源 | 范围 | 依赖 |
|---|---|---|---|---|---|---|---|
| residual_upper_bound | 成交额侧残留率95%上界 0.85%(352单元0命中) | 安全(对当前库状态有效; 库被写后需复验) | 2 | 2026-12-26 12:52:58 | repair_daily_identity_20261226 | 1990-01-01~2026-12-25 | 残留率描述的是库本身 |
| pool30_negative_alpha | 成交额TOP30池负alpha(−4.3pp主窗/−8.1pp OOS) | 数值待确认 | 2 | 2026-12-26 12:52:58 | repair_daily_identity_20261226 | 1990-01-01~2026-12-25 | 全市场成交额排名(含OOS窗口) |
| timing_effect | 择时效应 +2.41/+2.87/+4.38pp(三元组绑定, 数值待确认) | 数值待确认 | 69 | 2026-12-25 17:42:02 | web_scheduler | 2026-08-01~2026-12-25 | 五档择时输入 |
| component_effect | 组件效应 +3.75/+1.31pp(数值待确认) | 数值待确认 | 69 | 2026-12-25 17:42:02 | web_scheduler | 2026-08-01~2026-12-25 | 五档择时输入 |
| s68_four_arms | §6.8 四臂表(反转过一次, 二次复核) | 数值待确认 | 82 | 2026-12-21 17:58:50 | daily_data_update | 2026-12-21~2026-12-21 | A0基准成员 [2026-09-15: 成分表是14张历史快照的载体, 重写影响全窗, end改开放] |
| pool_contribution_neg | 池贡献 −6.22/−7.31pp(数值待确认) | 数值待确认 | 15 | 2026-12-21 17:58:50 | daily_data_update | 2026-12-21~2026-12-21 | A0基准成员 [2026-09-15: 成分表是14张历史快照的载体, 重写影响全窗, end改开放] |
| pool30_vs_800_draw | 0.30%档 现网vs800等权+现金 统计平局(−0.63pp三切点, 判读矩阵第二档, \|差\|<0.15σ) | 待干净库复核 | 82 | 2026-12-21 17:58:50 | daily_data_update | 2026-12-21~2026-12-21 | 800等权基准成员 [2026-09-15: 成分表是14张历史快照的载体, 重写影响全窗, end改开放] |
| lookahead_constant | 前视偏差常数 +8.69pp/年(可复用常数) | 安全(不依赖成交额) | 13 | 2026-12-21 17:58:50 | daily_data_update | 2026-12-21~2026-12-21 | PIT成员快照 vs 当前快照 [2026-09-15: 成分表是14张历史快照的载体, 重写影响全窗, end改开放] |
| a0_800_negative | §0 800池负数(不选股一侧, 唯一可信数字之一) | 安全(不依赖成交额) | 13 | 2026-12-21 17:58:50 | daily_data_update | 2026-12-21~2026-12-21 | 800等权基准 [2026-09-15: 成分表是14张历史快照的载体, 重写影响全窗, end改开放] |
| cb_backtest_results | 可转债全市场等权回测(+7.4%/年 夏普0.90; 双低=低价, 溢价率冗余) | 安全(对CB数据; 2026-09-14 快照表曾被周更覆盖成过期版本, 数据修复待用户定) | 18 | 2026-12-21 06:35:01 | build_cb_data | 2019-02-01~2026-12-01 | cb_snapshots+日线 [2026-09-15: 载体型数据(快照表)一律开放端] |

## 4. 当前健康行告警（用于对照上面队列）

- 旧快照历史负持仓记录 ['002028'] 未在新内置快照出现（执行层仍按0隔离，缺清零证据）
- 方向台账只有 auto-base，无人工三层预测: 2027-01-04 (rows=1, auto=1); 需补 A/B/C/D 登记或明确说明
- tick采集缺失: 最新20261030 < 上一交易日20261231 (Windows 15:10任务; 自动重试=None)
- tick采集覆盖不足: 83/200 skipped=[] errors=117

## 5. 数据来源指纹

- `logs/research_pipeline.jsonl` sha256=841dcf30cee90cb8d49ef502f8b9481afb9f103e61870fe7bc2195aaecb4b1ed
- `logs/evolution_ledger.jsonl` sha256=ae213b66806b3b3aedd1a926c91663048d61937c7e7cd03e84c8a2c9637e7a38
- `logs/conclusion_dependencies.json` sha256=ff36c68135c4b4a26987a630b1c531c975b0aa8178cb07f66fdba26ea94ee77c
- `logs/conclusion_review_state.json` sha256=f5c3698869b9ed86ec6717ad7accc475d8b8451965e3d947dfee8bf882c9e6db
- `logs/daily_health_line.json` sha256=c350c46a5d4ac32413acdb5742c2796e87b30445f063ba1c25a0cd287c7587f7
- `logs/weekly_data_quality_20270101.json` sha256=3f8978d74e78fb5127352c040b8da2651a1098fd265c1c95b474b16d9253254c
