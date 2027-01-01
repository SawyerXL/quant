# 待人工审阅包（只读）

- 生成时间: 2027-01-01T15:38:49+00:00
- 性质: **只读汇编；不替人类做 decide / accept / 清 flags**
- 当前健康行: ts=2027-01-01 23:33:06，alerts=8，tunnel=up，daily_recon_ok=False，basket_sync_ok=True
- 最新周检: logs/weekly_data_quality_20270101.json（as_of=2027-01-01，FAIL=0）

## 1. 研究流水线：待人类 decide 的假设

### H20261227_box_breakout — 达瓦斯箱体突破日线版（CSI800 PIT，2019-2026）

- N=121；阶段=testing；decision=None；data_as_of=2026-12-25
- 结果字段 verdict_suggested=FAIL
- artifact: `reports/research/box_breakout_20261227_events.parquet` sha256=32b7a09ec9ae2124…
- 判据未通过项: oos_cost30_ew_mean_pos, oos_matched_excess_pos, oos_matched_t_ge_1, oos_net_ew_above_mde, oos_net_ew_day_t_ge_2, oos_net_ew_event_mean_pos
- IS net20_ew: 事件均值 -0.746%/事件，t_day=-2.74，n=25324，日数=940
- OOS net20_ew: 事件均值 -0.291%/事件，t_day=-2.09，n=22801，日数=920，胜率=40.8%
- OOS net20_matched: 事件均值 -0.535%，t_day=-3.71；OOS net30_ew: -0.491%
- MDE gate=0.610%
- 预注册判据:
  - OOS（2023-01-02~2026-10-30）箱体突破事件 T+1开盘→T+20收盘 相对同日CSI800等权/匹配基准的净超额均值>0 且日聚类t>=2.0
  - 成本后：扣20bp/边仍>0；成本+50%仍>0
  - 对照：超额必须超过同规模/同20日动量/同成交额分位的匹配基准1×SE，否则视为动量/规模beta
  - 可执行：涨停封板/停牌导致的不可成交比例与样本量披露；有效事件>=500且>=200交易日，否则UNDERPOWERED

人类决定命令（示例，需人类本人执行）：
```bash
.venv/bin/python scripts/research_pipeline.py decide --id H20261227_box_breakout --verdict <passed|failed|closed|suggestive|underpowered> --by <人类> --criteria-met <true|false> --notes "<依据预注册判据的人工判读>"
```

### H20261227_shortline_video_proxy — 头条短线打法日线代理（小盘活跃+昨日强势，T+1开盘，TP11%/SL6.6%/次日低开割）

- N=122；阶段=testing；decision=None；data_as_of={'daily': '2026-12-25', 'float_shares': '2026-10-23'}
- 结果字段 verdict_suggested=未提供
- artifact: `reports/research/shortline_video_proxy_20261227_events.parquet` sha256=a833b54cc57e69cb…
- 判据未通过项: 结果未提供 criteria_eval，需人工按预注册判据逐条判读
- IS: 净均值 -0.053%/笔，t_day_net=-0.43，n=3296
- OOS: 净均值 0.530%/笔，t_day_net=0.30，n=2662，日数=744，胜率=32.6%
- OOS 超额(净): 0.283%，t_day_excess=-0.54；剔除top5%后净均值=-0.666%
- 盈亏比=2.41，PF=1.16；成本敏感性 OOS={'0.0023': 0.006297651085131371, '0.0033': 0.005297651085131369, '0.00495_cost_plus50pct': 0.0036476510851313655, '0.0053': 0.0032976510851313707}
- 年度净均值: 2019:-0.41%, 2020:0.26%, 2021:0.15%, 2022:-0.59%, 2023:0.21%, 2024:1.56%, 2025:0.08%, 2026:-0.10%
- 预注册判据:
  - OOS（2023-01-01~2026-12-25）事件净均值>0 且按入场日期聚类 t>=2.0
  - 扣除双边0.33%成本仍>0；成本+50%仍>0
  - 同时报胜率/平均盈利/平均亏损/盈亏比/期望值，不以高胜率代替期望
  - 有效事件>=200；若<200标UNDERPOWERED
  - 与同期等权全样本（或CSI800）同持有期基准比较，净超额必须>0

人类决定命令（示例，需人类本人执行）：
```bash
.venv/bin/python scripts/research_pipeline.py decide --id H20261227_shortline_video_proxy --verdict <passed|failed|closed|suggestive|underpowered> --by <人类> --criteria-met <true|false> --notes "<依据预注册判据的人工判读>"
```

### H20261227_cb_conversion_arb — 可转债折价转股套利（T收盘折价信号，T+1开盘买CB，T+2收盘估值卖）

- N=123；阶段=testing；decision=None；data_as_of={'cb_daily': '2026-12-25', 'fetched': '2026-12-27', 'value_analysis': '2026-12-25'}
- 结果字段 verdict_suggested=FAIL
- artifact: `reports/research/cb_conversion_arb_20261227_events.parquet` sha256=3030e4a18e3f84b8…
- 判据未通过项: oos_above_mde, oos_cost30_pos, oos_net_mean_pos, oos_t_day_ge_2, oos_trimmed_top5_pos
- IS: 净均值 -1.845%/事件，t_day=-1.76，n=20
- OOS: 净均值 -1.663%/事件，t_day=-2.23，n=207，日数=145，胜率=39.1%
- OOS 剔除top5%后=-2.479%，MDE gate=1.452%，成本敏感性 OOS={'0.0013': -0.015929882014121773, '0.0020': -0.016629882014121775, '0.0030_stress': -0.017629882014121776}
- 年度净均值: 2022:-2.49%, 2023:-1.68%, 2024:-2.54%, 2025:-0.62%, 2026:-1.19%
- 预注册判据:
  - OOS（2024-01-01~2026-12-25）事件净收益均值>0 且按信号日聚类 t>=2.0
  - 扣往返20bp后仍>0；成本+50%（30bp）仍>0
  - 有效事件>=100且>=50信号日；否则UNDERPOWERED
  - 剔除最高5%事件后净均值>0（收益不能由少数尾部事件贡献）
  - 净均值>=max(0.50%, 实际MDE80)
  - 同时报胜率/均盈/均亏/盈亏比/平均折价/尾部集中度；若只是市场beta/尾部风险则FAIL

人类决定命令（示例，需人类本人执行）：
```bash
.venv/bin/python scripts/research_pipeline.py decide --id H20261227_cb_conversion_arb --verdict <passed|failed|closed|suggestive|underpowered> --by <人类> --criteria-met <true|false> --notes "<依据预注册判据的人工判读>"
```

## 2. 工程自进化候选

| ID | 优先级 | 层 | 事件 | 标题 | 证据 |
|---|---|---|---|---|---|
| EV-35bad676 | P1 | data | candidate | 周检未通过: 行情/量价比值 | weekly_data_quality_20261226.json: 59只 amount/volume 偏离均价±20% |
| EV-9633151b | P1 | data | candidate | 周检未通过: 停复牌/停复牌专表 | weekly_data_quality_20261226.json: 无独立停复牌表；停牌只能从日线缺失/close<=0推断。此检查为推断口径，非独立源。 |
| EV-9663728c | P1 | data | candidate | 周检未通过: 行情/近20交易日缺失 | weekly_data_quality_20261226.json: 1只缺失近20交易日数据 |
| EV-c65cdba2 | P1 | data | candidate | 周检未通过: 分红除权/负/未来/非交易日 | weekly_data_quality_20261226.json: 负派息0, 未来除权日1, 除权日缺失48, 除权日非交易日(2019+)0 |
| EV-e40f7869 | P1 | data | candidate | 周检未通过: 分红除权/分红覆盖与新鲜度 | weekly_data_quality_20261226.json: 覆盖1338只, 宇宙内无分红记录21只, as_of=2026-12-26 12:47:57 |
| EV-2dff337b | P1 | execution | candidate | 健康行告警: 负持仓伪影 1 只: ['002028'] (执行层已按0隔离, 修复窗口 2026-10-29 前) | logs/daily_health_line.json: 负持仓伪影 1 只: ['002028'] (执行层已按0隔离, 修复窗口 2026-10-29 前) |
| EV-e7cbe821 | P2 | general | candidate | 健康行告警: CB趋势过滤纸面账本停滞: 最新2026-10-27 < 上一交易日2026-12-25 | logs/daily_health_line.json: CB趋势过滤纸面账本停滞: 最新2026-10-27 < 上一交易日2026-12-25 |
| EV-f87ede46 | P2 | general | candidate | 健康行告警: 卫星100w5w账本停滞: 最新2026-10-27 < 上一交易日2026-12-25 (18:25 cron?) | logs/daily_health_line.json: 卫星100w5w账本停滞: 最新2026-10-27 < 上一交易日2026-12-25 (18:25 cron?) |
| EV-0bb8c4fe | P2 | ops | candidate | 健康行告警: 链隔离锁状态不可读(SSH失败)——未知≠无锁, 请人工核对 | logs/daily_health_line.json: 链隔离锁状态不可读(SSH失败)——未知≠无锁, 请人工核对 |
| EV-621f9152 | P2 | ops | candidate | 健康行告警: 链隔离锁: 不可读(SSH失败) (源=win_ssh_fail) | logs/daily_health_line.json: 链隔离锁: 不可读(SSH失败) (源=win_ssh_fail) |
| EV-a24083f4 | P2 | ops | candidate | 健康行告警: tick新鲜度状态异常: ssh: connect to host 127.0.0.1 port 2222: Connection refused  | logs/daily_health_line.json: tick新鲜度状态异常: ssh: connect to host 127.0.0.1 port 2222: Connection refused
 |
| EV-c4b12842 | P2 | prediction | candidate | 健康行告警: 方向台账只有 auto-base，无人工三层预测: 2026-12-28 (rows=1, auto=1); 需补 A/B/C/D 登记或明确说明 | logs/daily_health_line.json: 方向台账只有 auto-base，无人工三层预测: 2026-12-28 (rows=1, auto=1); 需补 A/B/C/D 登记或明确说明 |
| EV-3548e59b | P2 | research | candidate | 策略守护: 有策略处于 watch/retired/unknown | logs/strategy_guard_state.json: combo_30_70:unknown,combo_40_60:unknown,cb_leg_n60:unknown,stock_leg_2x20:unknown |
| EV-ea674f84 | P2 | research | candidate | 结论复核: 10 条结论被数据写入标需复核 | logs/conclusion_review_state.json: pool30_vs_800_draw,pool_contribution_neg,s68_four_arms,timing_effect,component_effect,pool30_negative_alpha,lookahead_constant,a0_800_negative,cb_backtest_results,residual_upper_bound |

说明：台账原始候选状态均为 event=candidate；当前周检 FAIL=0、健康行 alerts=8（见下），不代表候选已关闭，需人类逐项 accept/retire。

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
- 每日对账未通过: /root/quant/reports/recon/daily_recon_20261231.json breaks=['cash+market 9971411.08 != total 9971365.94 (diff 45.14)']
- 卫星100w5w账本停滞: 最新2026-10-27 < 上一交易日2026-12-31 (18:25 cron?)
- CB趋势过滤纸面账本停滞: 最新2026-10-27 < 上一交易日2026-12-31
- 方向台账只有 auto-base，无人工三层预测: 2027-01-04 (rows=1, auto=1); 需补 A/B/C/D 登记或明确说明
- tick采集缺失: 最新20261030 < 上一交易日20261231 (Windows 15:10任务; 自动重试=False)
- tick采集覆盖不足: 83/200 skipped=[] errors=117
- 执行链检查问题: ['a: signal_date=20261231 ≠ 今天 20270101（信号链未刷新，执行器会 skip）', 'cb: signal_date=20261231 ≠ 今天 20270101（信号链未刷新，执行器会 skip）']

## 5. 数据来源指纹

- `logs/research_pipeline.jsonl` sha256=61ff256802520e51bbea61d0bac046d556b9ca94b4c92b8dda2d3701c151d2b8
- `logs/evolution_ledger.jsonl` sha256=b7bd28278e0a4f2457792bfcd9b040ff1224f13e34668253f430590d2ad0fd9d
- `logs/conclusion_dependencies.json` sha256=ff36c68135c4b4a26987a630b1c531c975b0aa8178cb07f66fdba26ea94ee77c
- `logs/conclusion_review_state.json` sha256=f5c3698869b9ed86ec6717ad7accc475d8b8451965e3d947dfee8bf882c9e6db
- `logs/daily_health_line.json` sha256=1b8203953536102ce839f0650d3fb20398be2160a32345ade41b30fb2c3859cf
- `logs/weekly_data_quality_20270101.json` sha256=3f8978d74e78fb5127352c040b8da2651a1098fd265c1c95b474b16d9253254c
