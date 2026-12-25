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

## 已验证的现有规则

- 默认 `close` 执行模型：`limit_status` 按当日收盘价与昨收的涨跌停边界判定，涨停买入被跳过、跌停卖出被保留；与“信号日收盘成交”模型一致。
- 跌停历史昨收跨停牌回溯：`limit_status` 使用 `idx` 之前最后一个有效收盘，停牌期间不把 NaN 当昨收。
- ST 5% 档：回测引擎仍不区分 ST（原有盲区：无历史 ST 库）；实盘 `execution/trader._limit_prices` 用 `stock_info_full.is_st` 区分，保留该差异。
- 交易费用：我们引擎默认 `commission=0.0013` 是打包口径（佣金+印花+滑点）；Vibe 的 ChinaAEngine 分项默认（佣金万2.5最低5元、印花万5卖出、过户费、滑点）仅作对照，不改我们的参数。

## 未修复的已知差异（需 A/B 后才能动）

**`exec_t1_open=True` 路径缺少“次日开盘价涨跌停”判定**：
- `backtest_engine.py` Step 0c 的 `pending_buys` 直接按次日开盘价成交，没有再判断次日开盘是否涨停；
- Step 1b 的 `pending_exits` 直接按次日开盘价卖出，没有再判断次日开盘是否跌停；
- `limit_gate` 目前只在信号日收盘检查（适合 close 执行模型，但不适合 T+1 open 执行模型）。
- 已加入 `xfail` 记录用例：`tests/test_ashare_boundary_audit_20261225.py::test_t1_open_limit_up_at_open_is_blocked`。
- 影响面：`exec_t1_open` 默认 False，生产回测使用 close 模型；但研究脚本 `smoke_t1_open*.py` 及部分 A/B 使用该开关。修复会改变这些研究工件，需单独跑 smoke/A-B 后合入，本次未改。

## Vibe-Trading 其他可借鉴项（未接入）

- **Alpha Zoo**：5 组因子库共约 460 个定义（qlib158 157、gtja191 193、alpha101 103、academic 14、fundamental 21）；MIT/上游 Apache 归属清晰。仅作为未来预登记假设来源，不作为 alpha 背书。
- **Research Lab**：walk-forward、train/select/freeze/test、证据哈希与报告溯源；与现有预登记/验证记录纪律同向，不引入其重依赖。
- **完整安装试用未执行**：Vibe-Trading 依赖体量大（langchain/fastapi/weasyprint 等），且其 SECURITY 明确说明回测会执行生成代码且子进程可联网；无隔离容器需求前不在主服务器安装。

## 验证

- 新增测试：`tests/test_ashare_boundary_audit_20261225.py`（4 passed, 1 xfailed）。
- 全量测试见提交前 pytest 输出。
