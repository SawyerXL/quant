# EMPIRICAL-RESEARCH — 实证研究流程卡（草案，2027-01-01）

> 借用 Lauren Tan 的 `/empirical-research`：新需求/新想法先对照
> `PRINCIPLES.md` 与 `GOALS.md` 做实证检验，用实验和测量，不靠自评。

## 五步

1. **对齐原则**：这个需求/策略是否违反 PRINCIPLES？
   ——数据可得且过闸门？不依赖前视/数据末端？不绕过 QMT 内置唯一通道与审批？
   不违反多重检验/参数变更纪律？违反则停或改写成合规假设。
2. **定目标与验收**：写出可测量指标、基准、成本/口径、MDE、OOS 窗口、
   kill 条件、累计 N；对应 GOALS 的阈值（含 DSR/walk-forward/参数平台）。
   登记时点+已知数据范围必须写明（锁判据先于数据）。
3. **预注册**：走 `scripts/research_pipeline.py` + `research_gate.py`
   （N 递增、MDE、OOS 仅一次、人类登记 actor）；不网格、不事后调参。
4. **实证运行**：冻结 `as_of`；先 IS 诊断、后 OOS 一次；
   结果落 JSON/parquet 工件带 SHA256；成本压力、匹配基准、尾部/聚类检验。
   出现口径/身份/复权/停牌问题 → 标记待复核，不进入决策。
5. **独立核验与裁决**：报告数字来自脚本（手记须标注）；红队/独立副本复核；
   机器校验 criteria；裁决 adopt/adapt/reject（passed 须一次 OOS+criteria_met）。
   失败即关闭并记账，不换个名字重试同一数据。

## 禁止

- 用回测后见之明改判据、换门槛、挑窗口；把同期相关当领先。
- 自评"看起来有效"代替机器可复现指标；跳过数据三查。
- 未登记先看 OOS；同一假设多次 OOS；用累计 N 不可查的方式报告显著性。

## 机械支撑（已有）

`scripts/research_pipeline.py`（hash 链状态机）、`scripts/research_gate.py`
（登记必填项）、`docs/research_registration_*.{md,json}`（预注册模板）、
`scripts/assert_*.py`/`tests/`（口径与数据闸门）、`daily_health_line.py`。
