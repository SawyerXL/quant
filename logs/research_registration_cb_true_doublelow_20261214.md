# 预登记：真双低 vs 价格单因子（2026-12-14）

## 背景

项目已知：`cb_snapshots.premium` 恒 0，现行“双低”实际是 **price-only**；
用户 2026-09-29 曾定案“price-only 是定案不是欠账”。但 Tushare
`cb_daily` 提供 `cb_value/cb_over_rate` 历史，可重建真实转股溢价率。
现在重新检验：**真双低（price + premium）是否优于 price-only**。

## 数据审计（先审计，后出数）

- Tushare `cb_daily` 字段：`ts_code,trade_date,close,cb_value,cb_over_rate`；
  按 `cb_snapshots` 的 95 个月度快照日取截面。
- 快照日映射：取 snapshot_date 之前最近交易日；同一交易日全市场 CB。
- 覆盖率、premium 分布、与 `cb_snapshots.price` 的差异先报。
- PIT：用快照日收盘的 `cb_over_rate`，下一交易日执行；无前视。

## 假设

真双低（price + premium）比 price-only 更接近“股债性价比较低”的
原始定义；若历史 A/B 改善 30/70 的年化/Sharpe/回撤，则替换排序轴。

## 规则

- 两臂同一 `cb_select` 过滤（404/评级 A-+/规模 0.5亿/强赎），
  同一 top25、月度、等权、CB 调仓 10bp。
- A：price-only（现行，`dblow=price`）。
- B：真双低（`dblow=price+cb_over_rate`）。
- 30/70：股票腿 A3、CB 腿对应两臂；`three_piece_40_60.combo`，
  W_STOCK=.3，15% 熔断 B。
- 窗口：快照覆盖 2019-02~2026-09；OOS 2024+。

## 判据（出数前锁）

- B 进入下一阶段需同时：
  1) 30/70 年化 ≥ A +0.5pp；
  2) Sharpe ≥ A；
  3) 最大回撤不差于 A；
  4) OOS 年化 ≥ A；
  5) 配对月频 delta 的 CI/MDE 说明。
- 若只降回撤/收益不升 → 只作风险 overlay；若年化更差 → FAIL。
- 不调 topN/评级/其他过滤；不做事后择优。

## 多重检验

- 新增 1 个 A/B；累计约 116 次；不校正；不接策略、不下单。

## 盲区

- Tushare `cb_over_rate` 口径/单位需核对；快照日溢价可能不是盘中实时。
- 快照日映射到最近交易日，可能有一日差。
- 等权/月度/10bp 近似；CB 流动性/停牌未建模。

## 2026-12-14 16:55 追加：赎回/临期过滤重跑

- 发现当前真双低 top25 含 128142 新乳转债（12-14 赎回）；原 A/B 未排除
  在赎/临近赎回券，paper 却排除了 → paper 与历史 A/B 不同构。
- 追加：用当前 `cb_redemptions` + `cb_expiry_watch`（强赎状态含
  “已公告强赎/临近到期”）的代码集合，在历史所有快照中排除；
  **该集合是当前快照，不是历史 PIT 赎回公告**，只能作“赎回污染
  敏感性检验”，不能冒充 PIT 过滤。
- 规则/窗口/成本不变；若排除后真双低仍 FAIL → 关闭；若翻正 →
  只能算“待复核”，仍需历史 PIT 赎回数据。
