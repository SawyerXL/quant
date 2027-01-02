# 主策略仿真执行启用评估（2027-01-02；已批准并启用）

## 启用完成记录（2027-01-02 19:25 CST）
- 用户已明确批准并授权在模拟账户 80008641 启用 `MODEL_P3_STOCK_EXECUTE_SIM` 与
  `MODEL_P2_CB_EXECUTE_SIM`（`EXEC_ENABLED=True`，模拟模式），并允许股票执行模型在
  周一交易窗口按 bear 空目标卖出遗留 `600000 × 100 股`。
- Codex 桌面端完成（报告 `reports/desk/enable_exec_sim_20270102.json`，Windows 原件
  `C:\quant_sim\win_harness\outbox\report_20270102_enable_exec.json`，`status=success`）：
  - `MODEL_P3_STOCK_EXECUTE_SIM`：QMT 已保存版本与批准源一致（EXEC_ENABLED=True、
    CAPITAL=300000、TOTAL_CAPITAL=1000000、RUN_DATE=AUTO、14:30-14:55），
    2027-01-02 19:21:40 启动。
  - `MODEL_P2_CB_EXECUTE_SIM`：从批准源导入保存（EXEC_ENABLED=True、CAPITAL=700000、
    TOTAL_CAPITAL=1000000），2027-01-02 19:25:03 启动。
  - 两个策略条目均为账户 80008641（第十套股票）、模拟、上证指数 000001.SH、1 分钟、
    不复权、快速计算 500；`P2_SNAPSHOT_V5` 继续运行；执行中策略数=3。
  - 2027-01-02 为周六：日志仅 `outside_run_date` / `outside_exec_date: no plan/order`；
    委托表为空，orders_today=0；无手动下单。
  - Linux 独立复核（19:49-19:50）：内置快照 `19:49:51` 仍输出（26 持仓/0 委托），
    QMT 日志 P3/P2 持续输出 enabled 启动后的 `outside_*` 闸门行。
- 2027-01-04（周一）14:29 篮子同步后进入 14:30-14:55 交易窗口：P3 按 bear 空目标处理
  `600000 × 100` 卖出；CB 腿按月度 snapdelay 调仓（1 月首交易日）。15:05 快照/
  15:10/15:15 对账/15:20 合规 TCA 复核；异常立即停模型并回退。


## 启用前状态（2027-01-02 18:xx 历史记录）
- **运行中只有** `P2_SNAPSHOT_V5`（只读快照，2027-01-02 18:14:51 最新快照 26 持仓/0 委托）；
  参数已修正为 `000001.SH`（上证指数）/ `1分钟` / 不复权 / 快速计算 500，日志上下文
  `[SH000001][1分钟]`。
- **已保存未启动**：`MODEL_P3_STOCK_EXECUTE_DAILY`（股票腿 300k）、
  `MODEL_P2_CB_EXECUTE_DAILY`（CB 腿 700k），两者代码内 `EXEC_ENABLED=False`、
  `RUN_DATE/EXEC_DATE="AUTO"`；QMT 日志中两个模型启动/输出命中均为 0。
- 当前 QMT 侧篮子：`target_a_g0/g1` = 哨兵+日期 `20261231`、`target_cb` = 25 只 CB +
  日期 `20261231`；周一 14:29 篮子同步会按当日信号更新。当前 g0/g1 为 bear 空目标，
  CB 最新信号为 `2026-12-01` 快照、`rebalance=False`；周一 2027-01-04 是 1 月首个
  交易日，按月度 snapdelay 规则应执行 CB 月度调仓。
- 当前账户 25 只 CB 持仓与最新 CB 信号目标有 6 只差异（缺 110093/110095/111009/
  113059/113647/118031，多 113051/113052/113053/123113/123119/127040），执行模型
  启动后会在信号日期/篮子日期闸通过时按差量处理。

## 模型 scoping 复核（开启前已确认）
- `p3_stock_plan.is_stock/is_cb_or_fund` 把 CB/基金排除在股票腿之外；股票 execute
  的 `plan_orders` 只处理股票持仓，不会误卖 CB。
- CB execute 的卖出循环 `if not _is_cb(code): continue`，不会碰股票持仓。
- 风险硬规则：两个模型均有 `EXEC_ENABLED=False` 默认、日期元数据 `20251191`/篮子日期闸、
  单笔 10 万、单票 5%、CB 70% 上限/总资本 1M、15% 回撤熔断（B 方案禁买允卖）、`passorder`
  tick 归一；不经过外部 xtquant 链。

## 若要周一启用主策略仿真（需用户明确批准）
1. **明确批准**：`EXEC_ENABLED=True`（仅仿真账户 80008641）+ 启动两个 execute 模型。
2. 生成本地 enabled 版本（不改默认 `EXEC_ENABLED=False` 源码语义，或用户批准改源码后
   commit）并上传/经 Codex GUI 更新保存模型（QMT 模型需 GUI 导入，plaintext 覆盖不生效）。
3. 在 QMT 模型交易创建/启动两个策略条目：账户 80008641、模拟、主图 `000001.SH`、
   周期 1 分钟、不复权、快速计算 500；确认策略列表出现两个执行模型。
4. **600000 决策冲突**：股票 bear 目标为空 → P3 execute 启动后会按差量卖出遗留
   `600000 × 100 股`（当前市值约 1,158 元）。此前在只读模式下决定“保留”；若启用
   主策略，需确认纠正为“随目标卖出”（清理 smoke 残留），否则不启动股票 execute。
5. 周一 14:29 篮子同步后检查 `manifest.json` 日期=20270104；14:30-14:55 观察
   `[P3EXEC]`/`[EXEC]` 日志；15:05 快照、15:10/15:15 对账、15:20 合规/TCA；
   出现废单/超限/未知持仓立即停并回退 `EXEC_ENABLED=False`。

**在用户明确批准第 1 项前，不启动 execute 模型、不下单、保持只读观测。**
（2027-01-02 19:25 已按用户批准完成启用；见本文顶部启用完成记录。）
