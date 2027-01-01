# 交易主管简报（只读） 2027-01-01T23:23:51

- 市场日期: 2026-12-31
- 特征: {"vol20": 8.91, "ret1": 0.76, "ma200_dist": -7.04}
  - 预测 abs_ret_ge_1pct: p=0.1684 (base=0.2548, ok)
  - 预测 abs_ret_ge_1.5pct: p=0.0678 (base=0.1169, ok)

## 信号
```json
{
 "g0": {
  "signal_date": "2026-12-31",
  "regime": "bear",
  "holdings_n": 0,
  "capital": 0
 },
 "g1": {
  "signal_date": "2026-12-31",
  "regime": "bear",
  "holdings_n": 0,
  "capital": 0
 },
 "cb": {
  "signal_date": "2026-12-31",
  "regime": null,
  "holdings_n": 25,
  "capital": 700000
 }
}
```

## 篮子同步/快照
- 篮子同步: {"ts": "2027-01-01T22:19:16", "date": "2026-12-31", "ok": true, "skipped": null, "error": null, "signal_dates": {"g0": "2026-12-31", "g1": "2026-12-31", "cb": "2026-12-31"}}
- 内置快照: {"status": "ok", "ts": "2026-12-31 15:04:53", "fresh": true, "expected_date": "2026-12-31", "positions_count": 26, "orders_count": 0, "account": {"total_assets": 9971365.94, "cash": 9405133.31, "market_value": 566277.77}, "negative_positions": {}, "alert": null}

## 健康告警
- 旧快照历史负持仓记录 ['002028'] 未在新内置快照出现（执行层仍按0隔离，缺清零证据）
- qfq漂移候选 1 只: ['002086'] (新除权重锚? 核对公告后重锚)
- 卫星100w5w账本停滞: 最新2026-10-27 < 上一交易日2026-12-31 (18:25 cron?)
- CB趋势过滤纸面账本停滞: 最新2026-10-27 < 上一交易日2026-12-31
- 方向台账只有 auto-base，无人工三层预测: 2027-01-04 (rows=1, auto=1); 需补 A/B/C/D 登记或明确说明
- tick采集缺失: 最新20261030 < 上一交易日20261231 (Windows 15:10任务; 自动重试=False)
- tick采集覆盖不足: 83/200 skipped=[] errors=117
- 执行链检查问题: ['a: signal_date=20261231 ≠ 今天 20270101（信号链未刷新，执行器会 skip）', 'cb: signal_date=20261231 ≠ 今天 20270101（信号链未刷新，执行器会 skip）']

## 风控/合规/对账状态
- 风控预检: {"ts": "2027-01-01T23:18:19", "date": "2026-12-31", "ok": true, "high_n": 0, "report": "/root/quant/reports/risk/risk_precheck_20261231.json"}
- 合规监控: {"ts": "2027-01-01T23:08:53", "date": "2026-12-31", "ok": true, "findings_n": 1, "high_n": 0, "report": "/root/quant/reports/compliance/compliance_20261231.json"}
- 每日对账: {"ts": "2027-01-01T22:53:44", "date": "2026-12-31", "ok": false, "breaks": ["cash+market 9971411.08 != total 9971365.94 (diff 45.14)"], "report": "/root/quant/reports/recon/daily_recon_20261231.json"}
- 本地告警最近: 8 条

## 研究流水线待决
- H20261227_box_breakout: 达瓦斯箱体突破日线版（CSI800 PIT，2019-2026） (testing)
- H20261227_cb_conversion_arb: 可转债折价转股套利（T收盘折价信号，T+1开盘买CB，T+2收盘估值卖） (testing)
- H20261227_shortline_video_proxy: 头条短线打法日线代理（小盘活跃+昨日强势，T+1开盘，TP11%/SL6.6%/次日低开割） (testing)

## 需人工决定/关注
- 健康行有 8 条告警待查看/处置
- 下一交易日三层预测需人工登记
- 研究流水线 3 个假设待人审 decide
- 每日对账 异常: /root/quant/reports/recon/daily_recon_20261231.json

> 本简报只汇总事实，不构成下单指令；任何交易需用户批准。
