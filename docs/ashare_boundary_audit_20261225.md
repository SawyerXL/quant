# A股回测/执行边界审计（2026-12-25）

## 来源与范围

对照开源项目 `HKUDS/Vibe-Trading`（MIT）的 A 股测试思路，独立检查本仓库：
- `agent/tests/test_china_a_engine.py`（T+1、涨跌停、整手、佣金/印花税）
- `agent/tests/test_price_limit_lookahead.py`（涨跌停必须在执行时点判定，不能看收盘）
- `agent/tests/test_china_a_board_order_grid.py`（芯片/CDR/北交所最小手数与 1 股步进）
- `agent/backtest/engines/china_a.py`

只读参照，不引入外部依赖；测试用例为本仓库重写（`tests/test_ashare_boundary_audit_20261225.py`）。

## 已修复（低风险、明确规则缺口）

1. **689 科创板 CDR 涨跌停幅度错误**：
   - 原 `limit_status` 只识别 `688` 为 20%，`689` 落入 10% 档（+15% 会被误判涨停）。
   - 已改为 `68x/30x = 20%`，同步 `scripts/backtest_engine.py`、`backtest_engine_renorm.py`、`backtest_engine_lotfill.py`。
2. **689 最小买入单位应为 200 股**：
   - 同步修正 `qmt_builtin/p2_risk.py::lot_size`、`execution/trader.py::rebalance`、`scripts/daily_signal_a_v2.py`（3处）、`scripts/export_trades_a.py::_min_lot`，以及三个回测引擎的 lot 约束。
   - 保留我们原有的保守整手网格（688/689 以 200 股为步长、其他 100 股）；Vibe 的精确规则是科创板 200 股起、北交所 100 股起后按 1 股步进；我们使用更保守的整百/整二百步长，**不会产生非法委托**，但会比真实可买数量更少，属于已知保守近似，不在本次改动（若改会改变历史回测/实盘手数，需走 A/B）。
3. **`exec_t1_open=True` 路径按次日开盘价判涨跌停**（2026-12-25 修复）：
   - 新增 `limit_status_at_price(code, price, prev_close)`（与 `limit_status` 共用 `_board_limit_pct`，按昨收四舍五入到 0.01 的交易所口径）；三个引擎（main/renorm/lotfill）复用同一实现。
   - Step 0c：`pending_buys` 次日开盘价触及涨停 → 不成交、计入 `limit_up_blocked`；
   - Step 1b：`pending_exits` 次日开盘价触及跌停 → 不成交、保留 `pending_exits` 次日重试、计入 `limit_down_blocked`；
   - `exec_t1_open=True` 时关闭信号日收盘价涨跌停闸（Step 2 止损/Step 4 轮动买卖），由执行时点开盘价闸承接，避免用收盘价预判次日开盘（price-limit lookahead）。
   - 方向性用例（对照 Vibe `test_price_limit_lookahead.py`）：开盘在带内、收盘封涨停 → 仍成交；开盘封涨停、收盘开板 → 仍不可买；卖单开盘在带内、收盘跌停 → 仍可卖；卖单开盘封跌停、收盘回升 → 仍不可卖（三引擎覆盖）。
4. **附带修复沙箱引擎 `bear` 未定义残留**：`931be5f` 清理 `ma200_bear_pos` 时在 `backtest_engine_renorm.py` / `backtest_engine_lotfill.py` 留下引用未定义 `bear` 的 `if` 块（运行时触发即 NameError）；已删除残留、与主引擎默认行为一致。

## 已验证的现有规则

- 默认 `close` 执行模型：`limit_status` 按当日收盘价与昨收的涨跌停边界判定，涨停买入被跳过、跌停卖出被保留；与“信号日收盘成交”模型一致。
- 跌停历史昨收跨停牌回溯：`limit_status` 使用 `idx` 之前最后一个有效收盘，停牌期间不把 NaN 当昨收。
- ST 5% 档：回测引擎仍不区分 ST（原有盲区：无历史 ST 库）；实盘 `execution/trader._limit_prices` 用 `stock_info_full.is_st` 区分，保留该差异。
- 交易费用：我们引擎默认 `commission=0.0013` 是打包口径（佣金+印花+滑点）；Vibe 的 ChinaAEngine 分项默认（佣金万2.5最低5元、印花万5卖出、过户费、滑点）仅作对照，不改我们的参数。

## exec_t1_open 修复 A/B（smoke_t1_open.py 2 路径，主窗）

| 模式 | 改前 | 改后 |
|---|---|---|
| close 执行 | +3.41%（+5.22 / +1.61） | +3.41%（+5.22 / +1.61） |
| t1_open 执行 | +1.93%（+4.11 / −0.25） | +2.37%（+3.91 / +0.84） |

- close 路径逐位一致（修复只在 `exec_t1_open=True` 生效）。
- t1_open 路径均值 +0.44pp（路径差 −0.20pp / +1.09pp）；次日开盘按开盘价拦截涨停买入/跌停卖出后的净效应。close 与 t1_open 均值差由 1.48pp 收窄到 1.04pp，仍在 smoke 预期带（Δ<2.5pp）内。

**新闸门盲区**：仍不区分 ST 5% 档；开盘价恰好触及涨跌停即视为不可成交，未建模集合竞价成交量/盘中开板（偏保守）；权重引擎不建模现金约束，跌停卖单被保留重试时当日 pending 买单仍按计划开盘执行；开盘价缺失沿用原行为（买单跳过/卖单不做修正），不触发涨跌停判定。

## 因果性（未来函数）审计

对照 Vibe `factors/test_lookahead.py` 的“污染未来行”方法，新增两条引擎级因果性用例：

- `test_engine_decisions_do_not_use_future_rows`（close 模型）：把调仓日之后的行情/成交额乘以 50，历史净值与 `apply_filters` 选股结果逐位一致；
- `test_t1_open_decisions_do_not_use_rows_after_execution_day`（`exec_t1_open`）：把次日开盘成交之后的行情/成交额污染，已实现净值逐位一致。

## Vibe-Trading 其他可借鉴项（未接入）

- **Alpha Zoo**：5 组因子库共约 460 个定义（qlib158 157、gtja191 193、alpha101 103、academic 14、fundamental 21）；MIT/上游 Apache 归属清晰。仅作为未来预登记假设来源，不作为 alpha 背书。
- **Research Lab**：walk-forward、train/select/freeze/test、证据哈希与报告溯源；与现有预登记/验证记录纪律同向，不引入其重依赖。
- **完整安装试用未执行**：Vibe-Trading 依赖体量大（langchain/fastapi/weasyprint 等），且其 SECURITY 明确说明回测会执行生成代码且子进程可联网；无隔离容器需求前不在主服务器安装。

## 验证

- 新增测试：`tests/test_ashare_boundary_audit_20261225.py`（24 passed：4 个规则用例 + t1_open 涨停/跌停对称与方向性用例共 18 个 + 2 个因果性用例）。
- 全量测试：`521 passed`。
