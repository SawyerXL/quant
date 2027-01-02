# 交易主管简报（只读） 2027-01-02T20:01:03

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
- 内置快照: {"status": "ok", "ts": "2027-01-02 19:49:51", "fresh": true, "expected_date": "2026-12-31", "positions_count": 26, "orders_count": 0, "account": {"total_assets": 9971367.2, "cash": 9405133.31, "market_value": 566277.77, "asset_balance": 9971367.2, "balance": 9971367.2, "frozen_cash": 0.0, "frozen_commission": 0.0, "position_profit": -28716.91, "buy_wait_money": 0.0, "sell_wait_money": 0.0, "entrust_asset": 9971367.2, "assure_asset": 9971367.2, "total_debit": 0.0, "fetch_balance": 9405133.31, "commission": 0.0, "curr_margin": 566233.89, "pre_balance": 9971367.2, "init_balance": 0.0, "frozen_mar

## 健康告警
- 方向台账只有 auto-base，无人工三层预测: 2027-01-04 (rows=1, auto=1); 需补 A/B/C/D 登记或明确说明
- tick采集缺失: 最新20261030 < 上一交易日20261231 (Windows 15:10任务; 自动重试=None)
- tick采集覆盖不足: 83/200 skipped=[] errors=117

## 风控/合规/对账状态
- 风控预检: {"ts": "2027-01-01T23:28:09", "date": "2026-12-31", "ok": true, "high_n": 0, "report": "/root/quant/reports/risk/risk_precheck_20261231.json"}
- 合规监控: {"ts": "2027-01-01T23:28:09", "date": "2026-12-31", "ok": true, "findings_n": 1, "high_n": 0, "report": "/root/quant/reports/compliance/compliance_20261231.json"}
- 每日对账: {"ts": "2027-01-02T18:15:03", "date": "2027-01-02", "ok": true, "breaks": [], "report": "/root/quant/reports/recon/daily_recon_20270102.json"}
- 本地告警最近: 10 条

## 研究流水线待决
- 无

## 分析师调低 overlay plan-only
- status=non_trading_day as_of=2027-01-02 blacklist_n=None overlap=None fresh=None

## 需人工决定/关注
- 健康行有 3 条告警待查看/处置
- 下一交易日三层预测需人工登记

> 本简报只汇总事实，不构成下单指令；任何交易需用户批准。
