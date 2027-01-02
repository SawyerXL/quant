# 分析师调低 overlay：plan-only 前向观察协议（2027-01-02 启动）

**目的**：在 `ANALYST_AVOID_DAYS=0` 生产默认不变的前提下，前向记录“若启用
20 交易日调低回避”的名单、与当前 g0/g1 信号的命中/重叠、数据新鲜度，
为是否启用 `ANALYST_AVOID_DAYS` 提供 live-plan 证据。

**依据**（已有研究，不新增假设、不再调参）：
- 预登记 `logs/research_registration_analyst_overlay_20261101.md`（N=90）
  与 30/70 复核（N=93，`docs/study/33_analyst_overlay_30_70_20261114.md`）：
  30/70 par baseline 10.60%/1.331/−14.66% vs overlay 10.66%/1.336/−14.66%，
  配对 +0.048pp / t0.87 / CI[−0.060,+0.156] / MDE0.155pp；OOS 8.61→8.77；
  股票腿 g0 DD −15.11→−13.98；**PASS 非劣、无实质收益，默认关闭**。
- 负面数据（评级调低）作为回避过滤有机制解释；不把 positive 当多头 alpha。

**执行**：
- 脚本 `scripts/analyst_overlay_plan_monitor.py`，由收盘后 `desk_brief.py`
  每日调用（也可手动 `--as-of YYYY-MM-DD`）。
- 只写 `logs/analyst_overlay_plan_state.json` / `.jsonl`，不写信号、不改
  `data_store/meta/signal_a_g0/g1.json`，不下单。
- 记录：日期、20 交易日 window、黑名单数量/代码、g0/g1 信号日期与持仓数、
  是否组调仓日、黑名单与持仓重叠数、数据新鲜度（`data_freshness`）。

**观察期**：1–2 个月（至少覆盖 2 个完整月度/双周调仓周期）；若数据陈旧
（>10 天）标 `data_stale_warning` 先查数据链，不再继续观察前先修复。

**启用判据（预先锁定）**：观察期覆盖命中/重叠可解释、无数据陈旧导致的
执行闸门失败、且 `ANALYST_AVOID_DAYS=20` 在 paper/plan-only 中未破坏
复权/停牌/信号日期/篮子校验；全部满足才提配置变更（需用户确认）。
否则维持默认关闭。
