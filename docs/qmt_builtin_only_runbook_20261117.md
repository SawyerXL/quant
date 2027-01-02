# QMT 内置 Python 唯一通道迁移 runbook（2026-11-17）

> 用户裁定：独立交易单元/极速通道被叫停，**只能通过 QMT 内置 Python
> 模型交易**；外部 xtquant/MiniQMT 类外接冻结。
> 本 runbook 只做迁移与只读验证；**任何 passorder 都要单独批准**。

## 0. 当前状态

- 新 UAT 客户端 2.1.19 目录存在 `bin.x64` + 同级 `userdata_mini`；
- Windows `XtItClient.exe` 在运行；外部 xtquant 探针仍 `result=-1`，
  但**外部链已冻结，不再作为交易/快照主路径**；
- 旧 `.env QMT_PATH`（2.0.13）不再更新、不再用于交易；
- 内置资产：
  - `model_p1_readonly.py`：只读；
  - `model_p2_snapshot_ready.py`：只读账户/持仓/委托快照；
  - `model_p2_cb_execute_ready.py`：CB 批量执行（仿真已验证过）；
  - `model_p3_stock_dryrun.py`：股票差量 plan，无 `passorder`；
  - `model_p3_stock_execute_ready.py`：股票 execute，默认
    `EXEC_ENABLED=False`，未运行；
- 默认：仿真户（模型内 ACCOUNT_ID）、P3 `CAPITAL=300000`（2×15，
  30/70 目标）；若改 40/60 2×20，需先改模型 CAPITAL 并重跑 dry-run。

## 1. P1 只读（第一步，不下单）

在 2.1.19 QMT「模型研究 → Python 模型」：

1. 新建模型，编码 GBK，粘贴 `qmt_builtin/model_p1_readonly.py`；
2. 默认品种 000001.SH，周期 1 分钟，不复权，快速计算 500；
3. 模型交易 → 模拟，运行；
4. 通过标准：
   - 读到篮子（哨兵完整）；
   - `get_trade_detail_data` 读到账户/持仓；
   - 定时器触发；
   - 无 `passorder`、无报错。

## 2. P2 内置快照（替代外部 qmt_snapshot）

1. 导入 `model_p2_snapshot_ready.py`，模型交易 → 模拟；
   - **2027-01-02 复核**：新建策略交易若沿用 QMT 默认会变成主图
     `沪深300` / 周期 `日线`；旧 `P2_SNAPSHOT` 是 `000001.SH` /
     `1分钟` / 不复权 / 快速计算 500。V5 只读快照仅用
     `ContextInfo.run_time("snapshot_timer","30nSecond",...)` + 账户/
     持仓/委托读取，不依赖主图标的或K线周期，因此快照功能正常；但后续
     新建 execute 模型仍应按第1节设置为 `000001.SH` / `1分钟` /
     不复权 / 快速计算 500，避免默认参数混入。
2. 每 30 秒输出 `QMT_SNAPSHOT {json}`；
3. Linux 侧用 `scripts/qmt_snapshot_from_log.py` 读 QMT 日志解析；
4. 通过标准：
   - 能读到账户/持仓/委托；
   - 负持仓不被静默丢弃（002028 必须出现在 raw/negative 字段）；
   - 快照时间戳/日志可追踪；
   - 无 `passorder`。

> 外部 `qmt_snapshot.py` 不再作为实盘快照；只保留历史日志/研究。
> 2026-12-31 接线：`daily_health_line.py` 的 `builtin_snapshot` 字段与
> `reconcile.py` 的离线持仓优先读 `logs/qmt_snapshot_latest.json`；
> 旧 `qmt_positions_latest.json` / `qmt_snapshot_state.json` 仅作历史保留
> （内置快照有效时不再报旧外部链失败；旧负持仓 002028 仍以 legacy 提醒保留）。

## 3. P3 股票 dry-run（无 passorder）

1. Linux 生成篮子：
   ```bash
   .venv/bin/python scripts/build_qmt_baskets.py \
     --signal-dir /data/quant_data_store/meta \
     --out-dir /root/quant/qmt_builtin/baskets_staging
   ```
2. 复制 `target_a_g0.csv`/`target_a_g1.csv`/`industry_code.csv` 到
   `C:/quant_sim/p3_stock_baskets/`；
3. 导入 `model_p3_stock_dryrun.py`，运行；
4. 检查 `[P3] plan`：
   - 目标与哨兵条数一致；
   - 差量 = 目标 − 持仓（负持仓按 0）；
   - T+1、100/200 股整手、0.01 tick、涨跌停、5% 单票、30% 行业、
     10 万拆单、现金缓冲；
   - **无 passorder**。
5. 若 plan 与手工预期不一致 → 停，不进入 execute。

## 4. P3 execute 仿真 smoke（需要用户批准）

只有第 1–3 步全过、且用户明确批准后才做：

1. 用**样本篮子/单票小单**先冒烟，不直接用全组合；
2. `model_p3_stock_execute_ready.py` 内 `EXEC_ENABLED=True` 仅限
   仿真 UAT；`RUN_DATE` 必须改为当日，one-shot latch；
3. 只允许仿真户；单笔/单票/总资金上限按模型内风控；
4. 成交后核对：委托=成交=持仓；无废单；无重复下单；
5. 当天 smoke 通过后，再做 **5 日仿真**（每日篮子重建、快照、对账）；
6. 任何 `result=-1`/废单/未知持仓 → 立即停，回 P1/P2 只读。

## 5. CB P2 批量复验

1. 导入 `model_p2_cb_execute_ready.py`（仿真，`EXEC_ENABLED` 按需）；
2. 25 只 CB + 哨兵，5 单/30s；每票只下一次；
3. 先 dry-run/plan，再用户批准后 smoke；
4. 检查 tick/整手/10万/集中度/在途/负持仓。

## 6. Gate 0 / 100 万不变

内置通道只解决“交易方式”，不解决：

- 002028 −399 未清零；
- 快照/对账仍需内置 P2 快照跑通；
- 真实 1M QMT 权限/账户；
- tick 83/200；
- 30/70/40/60 配置切换需用户裁定。

**100 万切换、30/70 patch、实盘下单都不在本 runbook 内。**

## 7. 角色分工

| 事项 | 谁做 |
|---|---|
| QMT 模型导入/运行、账户登录、权限确认 | 用户/券商 |
| 篮子生成、日志解析、测试、对账脚本 | 本仓库 |
| 任何 `EXEC_ENABLED=True` / passorder | 用户单独批准 |
| 100 万/配比切换 | 用户裁定 + Gate 0 |

## 8. 停止条件

- 篮子哨兵不完整/文件缺失 → ABORT，不交易；
- 账户/持仓字段读不到 → 回 P2 数据探针；
- 负持仓未显示 → 不进入执行；
- 任何外部 xtquant 依赖被重新引入 → 停，回到内置模型；
- 废单/重复单/未知持仓 → 停，人工核对。

## 9. 无GUI自动化链（2026-12-31）

- 14:25 `daily_signal_a_grouped.py`、14:28 `cb_signal.py`（既有 cron）；
- 14:29 `sync_p3_baskets.py --build`：构建 `target_a_g0/g1.csv`、
  `target_cb.csv`、新增 `industry_code.csv`（L1→稳定整数码），
  经 SSH 上传到 `C:/quant_sim/p3_stock_baskets/` 与 `C:/quant_sim/p1_baskets/`，
  逐文件 SHA-256 校验，信号日期非当日/篮子不完整即 fail-closed，
  状态写 `logs/p3_basket_sync_state.json`（健康行 `basket_sync` 告警）；
- 15:05 `qmt_snapshot_from_log.py` 解析内置快照 → `logs/qmt_snapshot_latest.json`
  （替换旧外部 `qmt_snapshot.py` cron）；
- 15:10 `reconcile.py --track a`（内置快照优先）；
- 18:40 `daily_health_line.py` 读内置快照 + 篮子同步状态；
- 仍待人工/验证：QMT 登录与模型启动；execute 模型 `RUN_DATE`/`EXEC_ENABLED`
  日期门需另行批准改造；桌面 App 会话（Session 1）CUA 已实测能截取 QMT 窗口
  （标题 `80008641 - 国金QMT交易端模拟 2.1.36.0`，1806×965），但无元素树
  （getAccessibilityTree 不支持/崩溃），只能像素级读屏，未做点击/输入；
  SSH/headless 在 Session 0 无读屏能力。CUA 可用于视觉核对，不得用于柜台界面下单。

## 10. 执行模型每日化/默认禁用改造（2026-12-31）

- 篮子新增日期元数据 `511991.SH,<YYYYMMDD>`（`build_qmt_baskets.py` 写入）；
  执行模型要求日期元数据==当日，缺失/不符 ABORT（`stale_basket_date`/`basket_date_missing`）。
- `model_p3_stock_execute_ready.py`：`EXEC_ENABLED=False`、`RUN_DATE="AUTO"`（工作日）、
  执行窗口 14:30-14:55、按交易日重置 latch/basket 缓存、缺失篮子不缓存、
  `parse_target(expected_date=...)` 校日期；dry-run 期间只打印 plan，不下单。
- `model_p2_cb_execute_ready.py`：`EXEC_ENABLED=False`（原 run copy 为 True）、
  `EXEC_DATE="AUTO"`、执行窗口 14:30-14:55、按交易日重置、日期元数据闸、
  CAPITAL=700000 / TOTAL_CAPITAL=1000000（30/70），CB 仓位上限 70% 总名义；
  新增卖出轮换（先卖不在目标/超目标的 CB，T+1 can_use、跌停、单笔 10 万检查），
  先卖后买，每 30s 最多 5 单，每票每日一次。
- 新增测试 `tests/test_daily_exec_models.py`（日期元数据、日切重置、dry-run 无单、
  CB 卖出轮换 opType=24）；全量 564 passed。
- **仍未开启任何下单**：两模型默认禁用；启用 `EXEC_ENABLED=True` 需要用户单独批准
  并先在仿真做 smoke/5 日验证；实盘/100 万仍冻结。
- 2027-01-01 风控修补：熔断基准改为策略名义权益
  `TOTAL_CAPITAL(1M)+(账户total−模型首tick total)`，跟踪峰值并取 dd；
  15% 触发后**只禁新买、允许卖出**（B 案），`waiting_blocked` 不置 done；
  CB 模型原 `max(total,CAPITAL)` 在仿真 997 万种子户下 dd≈0 的漏洞已修。
  局限：模型重启后峰值重置；`open()` 在 QMT 模型交易被禁（Forbidden fileIO），
  `manual_exec_lock` 只能由 `sync_p3_baskets.py` 在上传前检查本地+Windows
  权威锁并 fail-closed（锁在场不投放新篮子，旧篮子日期元数据过期→ABORT）。

## 11. 主策略仿真执行启用（2027-01-02 19:25）

- 用户批准后，QMT 模拟账户 80008641 上已导入/启动两个 enabled 副本：
  `MODEL_P3_STOCK_EXECUTE_SIM`（股票 300k，19:21:40 启动）与
  `MODEL_P2_CB_EXECUTE_SIM`（CB 700k，19:25:03 启动）；源码默认
  `EXEC_ENABLED=False` 不变，enabled 副本只存在于 Windows
  `C:/quant_sim/import_models/*_ENABLED.py` 与 QMT 模型目录。
- 两条策略交易条目均为：模拟、主图上证指数 `000001.SH`、1 分钟、不复权、
  快速计算 500；`P2_SNAPSHOT_V5` 继续运行；执行中策略数=3。
- 2027-01-02（周六）启动后日志只出现 `outside_run_date`/`outside_exec_date:
  no plan/order`，委托表为空（orders_today=0），无手动下单；完整证据见
  `reports/desk/enable_exec_sim_20270102.json`。
- 2027-01-04 周一 14:30-14:55 首次交易窗口：P3 按 bear 空目标卖 `600000×100`；
  CB 按月度 snapdelay 调仓。异常处置仍按第 8 节停/回退。
