# 预测精度改进实施记录（2026-12-18）

## 1. 校准修正（priority 1）

- 预登记：`logs/research_registration_calibration_20261218.md`（09:23，已知数据范围写明）。
- 新机制：`prediction_ledger.py`
  - `adaptive_shrinkage()`：只用过去已结算 auto=base 历史选择 λ∈{0,.25,.5,.75,1}；
    `p_cal = 0.5 + (1-λ)(p_raw-0.5)`；n<30 不收缩；并列取更大 λ。
  - `cmd_auto_base` 未来行写入 `p_up_raw / p_gap_up_raw / p_intra_up_raw /
    calibration_shrink / calibration_n`；close 走校准，gap/intra 在 n≥30 后同规则。
  - `AUTO_HORIZONS = (1,)`：h=5 自动预测暂时下线（历史行保留评估）。
- 最新评估（`logs/prediction_eval_20261218.md`）：
  - 模型（历史 raw）：Brier 0.2609 / 命中 40.0% / NO_SKILL；
  - adaptive_shrink_wf 基线：Brier 0.2572（仍差于 coin 0.25）；
  - 结论：仍 NO_SKILL；新 auto-base 行在 n≥30 后会收缩到 0.5，不再把 53% 当方向观点。

## 2. 09:03 多特征 gap 模型（priority 2，已部署自动修订）

- 预登记：`logs/research_registration_gap_multifeature_20261218.md`（09:23）。
- 脚本/产物：
  - `scripts/gap_multifeature_20261218.py` →
    `logs/gap_multifeature_20261218.{json,md}`；
  - 部署参数（tracked）：`config/gap_model_20261218.json`；
  - 盘前修订：`scripts/gap_nowcast.py`（读取 09:03 snapshot + offshore cache +
    A50 历史）。
- 特征：A50 09:00/前收、SOX、纳指、SPY、FXI/KWEB/ASHR 对 SPY 的 β252 残差。
- 结果（as_of=2026-12-17，n=2093；IS 2018-05-07~2020-12-31 n=649；
  OOS 2021-01-04~2026-12-17 n=1444）：
  - full：Brier **0.1931** / LogLoss 0.5682 / 命中 **69.6%** / 基准上涨率 39.4%；
  - vs coin 0.25：mean Brier diff −0.0569，SE 0.0051，MDE80 0.0143；
  - 滚动重拟合 OOS Brier 0.1891 / 命中 71.4%；
  - 判据：**PASS_DEPLOY_CANDIDATE**（n≥200、Brier<0.25、>1SE、命中>基准+1SE）。
- 2026-12-18 09:26 已向主台账追加当日 gap 修订：p_gap=0.9837（A50 +0.04%、
  SOX +8.65%、纳指 +4.14%、SPY +3.30%、FXI残差 -1.00%、KWEB -1.72%、
  ASHR -1.63%）；valid=ok（09:30 前）。
- 风险提示：校准分箱显示高概率桶偏乐观（>=.60 预测均值 75.6% vs 实际 67.6%），
  极端概率不宜按字面解读。

## 3. ETF 专项台账（588000/000688/159530/588170；2026-12-18 扩项）

- `scripts/prediction_ledger_588000.py`：target=588000、000688、159530、588170。
  - 000688 必须读 `SH000688` 指数键（已防止同名个股 000688）；
  - 588170 新浪 ETF 日线未复权，2026-07-06 前价格按 1:3 拆分复权；
  - 159530/588170 走 `ak.fund_etf_hist_sina` + 收盘后实时快照补当日；
  - 588000/000688 走本地日线库。
- 三腿 close/gap/intra、自适应校准、特征含 MA20/MA200 距离、vol20、09:03 snapshot
  的 SOX/纳指/A50/USDCNH；额外记录 `outcome_high_pct / outcome_low_pct /
  outcome_range_pct` 供后续做T研究；输出 `logs/prediction_ledger_588000.csv`、
  `logs/prediction_score_588000.json`。
- 首次自动登记需今日 19:37 数据更新后运行（cron 待用户批准；可手动执行
  `python scripts/prediction_ledger_588000.py auto-base`）。

## 4. 消息面预检补链（priority 4）

- 根因：`news_precheck.py` 从未进入 cron；最后一次产物为 2026-12-02。
- 脚本验证：`python scripts/news_precheck.py --date 2026-12-17 --lookback 1`
  成功产出 `logs/news_precheck_20261217.{json,md}`（material=72、policy_hit=51）。
- 待安装 cron（auto mode 因“未授权持久化”阻止修改 crontab；需用户明确确认）：

```cron
48 22 * * * cd /root/quant && /root/quant/.venv/bin/python scripts/news_precheck.py --date $(date +\%Y-\%m-\%d) --lookback 1 >> /root/quant/logs/cron_news_ledger.log 2>&1
5 9 * * 1-5 cd /root/quant && /root/quant/.venv/bin/python scripts/gap_nowcast.py --apply >> /root/quant/logs/cron_preopen.log 2>&1
45 19 * * 1-5 cd /root/quant && /root/quant/.venv/bin/python scripts/prediction_ledger_588000.py auto-base >> /root/quant/logs/cron_prediction.log 2>&1 && /root/quant/.venv/bin/python scripts/prediction_ledger_588000.py score >> /root/quant/logs/cron_prediction.log 2>&1 && /root/quant/.venv/bin/python scripts/prediction_ledger_588000.py report >> /root/quant/logs/cron_prediction.log 2>&1
```

## 5. 5日预测下线（priority 5）

- `AUTO_HORIZONS=(1,)`；最新评估 h=5 Brier 0.2653 vs 0.25、命中 34.2% vs 基准 65.8%，
  不再自动登记；历史行保留供评估。

## 6. 验证

- 新增 `tests/test_prediction_improvements_20261218.py`（校准/auto-base/nowcast/
  588000 台账）。
- 全量 `pytest -q`：**496 passed in 9.35s**。
- 未改任何信号链/交易执行/仓位；只读研究轨道。
