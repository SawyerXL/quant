# 预登记：CB PIT 行业/ST 过滤 A/B（2026-12-14）

## 数据审计（先审计，后出数）

- 新建 PIT 数据：
  - Tushare SW2021 L1 行业成员历史 `pro.index_member_all`：
    `stock_industry_history_tushare.parquet`，5918 行，含 in_date/out_date。
  - 证券简称更名历史 `pro.namechange`：
    `stock_name_history_tushare.parquet`，8189 行，含 start/end。
- 当前 top25 校验（2026-12-01）：
  - PIT 行业缺失 0；PIT ST 与当前 ST 不一致 0；
  - PIT 行业与当前 `industry_l1` 不一致 3（当前“其他”3 只，PIT 归到真实行业）。
- 结论：**PIT 行业/ST 可用，可做历史 A/B**；不再受“当前快照回填”前视限制。

## 假设

在现有 A- 评级、top25、月度、等权 CB 腿上，加入：
1. PIT ST 剔除（正股简称含 ST）；
2. PIT 行业上限 5/25=20%；
3. 两者合并；
能否降低回撤/尾部，同时年化损失 ≤0.5pp、Sharpe 不低于基线？

## 规则

- 基线 A：现有 `cb_select` 口径（404/评级 A-+/规模 0.5亿/强赎/双低 top25）。
- B：A + PIT ST 剔除。
- C：A + PIT 行业≤5只（20%），按双低排名保留前 5。
- D：A + ST + 行业≤5只（主判据）。
- 两臂同一月度快照、top25 等权、CB 调仓 10bp；股票腿 A3；
  30/70 用 `three_piece_40_60.combo`（W_STOCK=.3，15% 熔断 B）。
- 窗口 2019-02~2026-09；OOS 2024+。
- 不调 topN/评级/其他过滤；不做事后择优。

## 判据（出数前锁）

- D 进入下一阶段需同时：
  1) 30/70 年化 ≥ A −0.5pp；
  2) Sharpe ≥ A；
  3) 最大回撤不差于 A；
  4) OOS 年化 ≥ A；
  5) 配对月频 delta 的 CI/MDE 说明。
- 若只降回撤、年化损失 >1pp → 只作 risk overlay，不作收益策略。
- B/C 只作描述；不因 B/C 好看就替代 D。

## 多重检验

- 新增 3 个组合检验（B/C/D）；累计约 115 次；不校正；不接策略、不下单。

## 盲区

- SW2021 行业与当前 `industry_l1` 有口径差；更名历史依赖 Tushare 完整性。
- 评级/规模/强赎仍是快照口径；CB 流动性/停牌未建模。
- 等权/月度/10bp 近似；不覆盖实盘执行。
