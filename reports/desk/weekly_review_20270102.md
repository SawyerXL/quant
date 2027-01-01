# 周末交易台复盘（只读） 2027-01-02

- 生成时间: 2027-01-02T00:04:27
- 性质: 周末复盘/下周准备；只读，不构成交易指令。

## 1. 本周市场

- 区间: 2026-12-28 → 2026-12-31（4 个交易日）
- 上证: 3610.97（周 +1.50%），MA200 -7.04%，vol20 8.9
- CSI800: 4403.66（周 +2.09%），MA200 -12.47%
- 科创50: 1238.45（周 +0.31%），MA200 -19.99%
- 最后交易日: 上证 +0.76%，广度上涨 85.2% / 中位 +1.61% / 跌超1% 6.4%，涨停 89/跌停 38

## 2. 组合/中后台状态

- 快照: ts=2026-12-31 15:04:53，持仓 26 只，总资产 9971365.94，现金 9405133.31，市值 566277.77
- 每日对账: {"ts": "2027-01-01T23:28:09", "date": "2026-12-31", "ok": false, "breaks": ["cash+market 9971411.08 != total 9971365.94 (diff 45.14)"]}
- 合规: {"ts": "2027-01-01T23:28:09", "date": "2026-12-31", "ok": true, "high_n": 0}
- 风控预检: {"ts": "2027-01-01T23:28:09", "date": "2026-12-31", "ok": true, "high_n": 0}
- TCA: {"as_of": "2027-01-01T23:28:09", "snapshot_ts": "2026-12-31 15:04:53", "snapshot_date": "2026-12-31", "status": "no_orders", "order_counts": {"total": 0, "fill": 0, "cancel": 0, "reject": 0, "other": 0}, "fills_count": 0, "weighted_slippage_bp": {"prev_close": null, "open": null, "close": null, "vwap": null}, "fills": [], "limitations": ["snapshot has no order arrival timestamp; arrival mid not co

## 3. 健康行告警

- 旧快照历史负持仓记录 ['002028'] 未在新内置快照出现（执行层仍按0隔离，缺清零证据）
- 每日对账未通过: /root/quant/reports/recon/daily_recon_20261231.json breaks=['cash+market 9971411.08 != total 9971365.94 (diff 45.14)']
- 卫星100w5w账本停滞: 最新2026-10-27 < 上一交易日2026-12-31 (18:25 cron?)
- CB趋势过滤纸面账本停滞: 最新2026-10-27 < 上一交易日2026-12-31
- 方向台账只有 auto-base，无人工三层预测: 2027-01-04 (rows=1, auto=1); 需补 A/B/C/D 登记或明确说明
- tick采集缺失: 最新20261030 < 上一交易日20261231 (Windows 15:10任务; 自动重试=False)
- tick采集覆盖不足: 83/200 skipped=[] errors=117

## 4. 研究与人工队列

- 研究流水线待决: 3 条
  - H20261227_box_breakout: 达瓦斯箱体突破日线版（CSI800 PIT，2019-2026） (testing)
  - H20261227_shortline_video_proxy: 头条短线打法日线代理（小盘活跃+昨日强势，T+1开盘，TP11%/SL6.6%/次日低开割） (testing)
  - H20261227_cb_conversion_arb: 可转债折价转股套利（T收盘折价信号，T+1开盘买CB，T+2收盘估值卖） (testing)
- 审阅包: {"pending_hypotheses": 3, "evolution_candidates": 14, "conclusions_needs_review": 10}

## 5. 数据质量 / 血缘 / 消息覆盖 / 日历

- 周检: weekly_data_quality_20270101.json as_of=2027-01-01 FAIL=0
- 日线血缘: {"status": "missing", "note": "forward tagging starts next trading-day update"}
- 消息源覆盖: {"ts": "2027-01-01T23:56:03", "sources_ok": ["sina_global", "csrc", "sse", "szse", "mof", "gov_cn"], "sources_fail": [], "precheck_file": "news_precheck_20270101.json", "n_material": 265, "n_policy_hit": 340, "feed_incomplete": false}
- 日历覆盖: {"ok": true, "n_missing": 0, "missing": []}
- 下一批交易日: 2027-01-04, 2027-01-05, 2027-01-06, 2027-01-07, 2027-01-08

## 6. 下周准备（A股时间）

- 周一 07:03 数据质量 → 09:03 外围快照 → 09:05 gap nowcast → 09:10 QMT 探针 → 09:20 开盘前简报
- 周一 14:25/14:28 信号 → 14:29 风控预检+篮子同步 → 14:30-14:55 QMT 内置模型（默认禁用）
- 人工事项：研究流水线 decide、周一 09:03 后预测确认/登记、45.14/002028/600000/tick/NAV 迁移等待解
