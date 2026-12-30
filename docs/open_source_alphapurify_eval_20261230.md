# 开源项目评估：AlphaPurify（2026-12-30）

**对象**：`https://github.com/eliasswu/AlphaPurify`（MIT，Python ≥3.10，v1.0.6，
单作者 Elias Wu，2026-11-30 最后提交 `ca5aa85`，664 stars）。
本次仅只读源码审查（克隆到临时目录），未安装、未执行仓库代码，未改生产配置。

## 定位

- 轻量因子研究工具箱，4 个模块：
  - `AlphaPurifier`：40+ 截面去极值/中性化/标准化方法；
  - `FactorAnalyzer`：IC/Rank IC、分位数多空/多头/空头统计、换手/成本、Plotly 报告；
  - `Database`：parquet 因子数据读写/合并（依赖 duckdb）；
  - `Exposures`：组合/纯因子暴露与收益归因。
- 依赖：pandas/polars/duckdb/plotly/numpy/scipy/pyarrow/joblib/scikit-learn/tqdm。
- README 宣称 “Rust vectorized”；仓库内无 Rust 源码/构建文件，实际为
  Python + Polars/Arrow memory-map + joblib。

## 可借鉴点

1. `AlphaPurifier` 的截面 winsorize（MAD/IQR/quantile 等）与 `multiOLS`
   neutralize 按 `trade_date` 分组，方向正确，可作为因子清洗算法参考；
2. Polars/Arrow 内存映射 + 多进程的快速 IC/分层研究思路，适合探索性粗筛；
3. `trace()` 截面快照/Plotly 交互报告对归因排查有参考价值；
4. MIT 许可，可保留版权声明后借鉴源码。

## 不可直接采用的原因（源码审计）

1. **不是 A 股回测引擎**：`FactorAnalyzer.calc_stats_for_period`（FactorAnalyzer.py:565）
   用单一 `price_col` 的 close→close(t+1) 作为 `fut_ret_1`；无 T+1 开盘、无涨跌停/
   停牌/ST/新股/退市、无 100 股手数/tick、无 PIT 宇宙、无复权与分红审计；
   停牌时按 symbol `shift(-1)` 跨缺口，缺失日收益以 0 填（`fill_null(0)`），会把
   跨停牌收益错误归到复牌日；无基准/超额、默认成本 3bp fee+10bp slippage+0 税。
2. **默认前视风险**：`ResearchConfig.fac_shift` 默认 None；t 日因子直接用于
   t→t+1 close 收益；README 示例未设 `fac_shift`。测试因子也是
   `factor = 0.2 * future_ret + noise`，未检查无前视。
3. **Exposures 方向 bug**：`PortfolioExposures.calc_stats`（Exposures.py:205-211）
   与 `PureExposures.calc_stats`（Exposures.py:846-852）用 `shift(1)` /
   `shift(rebalance_period)` 正 shift（Polars 取过去值）计算 `price_fut`，
   `fut_ret = price_fut/price - 1` 实际是**过去收益**，归因结果不能用。
4. **配置 API bug**：`ResearchConfig` 字段默认值尾逗号成 tuple
   （`base_rate: float = 0.02,` 等），初始化 `[0]` 索引；按文档传 float/字符串
   会 TypeError/IndexError/`ValueError`；测试只覆盖默认 tuple 路径。 
5. **测试浅/疑似坏**：3 个测试文件只断言非空/符号；`tests/test_Exposures.py:61`
   写 `base_df=df()`，fixture 返回 DataFrame（不可调用），测试本身会 TypeError；
   无 CI；无 A 股规则/成本/无前视测试。
6. **其他**：`AlphaPurifier.neutralize(scale_X=True)` 用全样本均值/标准差
   （跨时间前视，默认 False）；预处理缺值静默 `dropna` 无健康行；各类 ML
   中性化方法未审计。

## 决策

- **不安装进主环境/生产，不替换 `backtest_engine`，不接 QMT/信号链**；
- 不投入当前优先级；若未来恢复因子研究，可在独立临时 venv 中借鉴
  `AlphaPurifier` 的截面清洗实现，任何筛选结果须经我们自己的
  `research_pipeline` 预登记 + A 股引擎复验；
- `Exposures` 模块在修复 shift 方向 bug 前不得使用；
- 当前项目瓶颈仍是 QMT 登录/快照恢复、执行成本校准与风险预算；AlphaPurify
  不产生 alpha，也不解决执行/成本问题。
