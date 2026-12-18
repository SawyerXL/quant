# 预测台账 v2（2026-11-24）

## 目的与边界

把“预测准不准”从单一命中率改成可检验的**三腿 + 广度 + 样本门槛**记录。
本台账**只做测量**：不接信号链、不改仓位、不下单。任何要接策略的结论，
仍须走新假设登记、MDE/OOS、参数三件套。

## 时间线

| 时点 | 动作 | 产出 |
|---|---|---|
| 前一日 18:15 | 广度/指数快照 `market_daily_study.py` | `logs/market_daily_study.csv` |
| 前一日 18:25 | `prediction_ledger.py auto-base` | 下一交易日 h=1 三腿基准率（close 经自适应收缩），`edge_status=NO_EDGE`；**h=5 自动预测自 2026-12-18 暂时下线** |
| 前一日 22:48 | `news_precheck.py --date <今天> --lookback 1` | `logs/news_precheck_YYYYMMDD.json/.md`（人工预检前置；cron 待安装） |
| 目标日 09:03 | `preopen_check.py` | `logs/preopen_snapshot_YYYYMMDD.json`（A50/日经/恒生/USDCNH/美股/SOX） |
| 目标日 09:05 | `gap_nowcast.py --apply` | 多特征 gap 模型（pre-registration `research_registration_gap_multifeature_20261218.md`；OOS Brier 0.1931）追加当日 gap 腿修订行 |
| 目标日 09:03–09:30 | 人工/模型确认或修订，`register --preopen-confirmed` | 新台账行（旧行保留） |
| 目标日收盘后 | `score` 结算 close/gap/intra | 只填观测值，不改预测 |
| 每日 18:25 | `report` | `logs/prediction_score.json` v2 |
| 每日 19:45（ETF晚场数据后） | `prediction_ledger_588000.py auto-base/score/report` | `logs/prediction_ledger_588000.csv`、`prediction_score_588000.json`（target=588000/000688/159530/588170） |

## 字段

### 预测

| 字段 | 含义 |
|---|---|
| `p_up` / `direction` | 收盘/前收 方向概率（原有）；2026-12-18 起 auto-base 存自适应收缩后概率 |
| `p_up_raw` / `p_gap_up_raw` / `p_intra_up_raw` | 收缩前原始基准率/模型概率（审计用） |
| `calibration_shrink` / `calibration_n` | 自适应收缩 λ（0=不收缩，1=退化为0.5）与历史样本数 |
| `p_gap_up` / `gap_dir` | 开盘/前收 方向概率（仅 h=1；gap_nowcast 09:05 可修订） |
| `p_intra_up` / `intra_dir` | 收盘/开盘 方向概率（仅 h=1；可选） |
| `edge_status` | `MODEL` / `NO_EDGE` / `EVENT` / `BASE_RATE` |
| `event_tag` | 事件标签（如 `SOX10`），报告按标签分组 |
| `breadth_*` | T-1 收盘广度：上涨占比、中位涨跌、跌超1%占比、指数-中位背离 |
| `preopen_confirmed` | `yes/no/auto`；`yes` 表示 09:03 后确认/修订过，`auto`=NO_EDGE 自动基准 |
| `preopen_note` | 确认/修订摘要 |

### 结算

| 字段 | 含义 |
|---|---|
| `outcome_pct/up` | close[t]/close[t−1]−1（h=5 为 5 日窗口） |
| `outcome_gap_pct/up` | open[t]/close[t−1]−1（仅 h=1） |
| `outcome_intra_pct/up` | close[t]/open[t]−1（仅 h=1） |

> 旧行（2026-11-24 前）没有 `p_gap_up/p_intra_up`：**不回填预测概率**，
> 只回填可观测的 gap/intra 结果。因此三腿报告在旧样本上 gap/intra n=0，
> 这是“没测过”，不是“测了是 0”。

## 评分与门槛

- Brier 按腿分别计算；基线固定为 0.5 常值、常值基准率、扩展窗口基准率、
  自适应收缩 walk-forward 基线、MA200 条件基准率。
- **自适应校准（2026-12-18 起）**：`auto-base` 用过去已结算的 auto 历史选
  λ∈{0,.25,.5,.75,1} 最小化 Brier（p_cal=0.5+(1−λ)(p_raw−0.5)，n<30 不收缩，
  并列取更大 λ）；预登记见 `logs/research_registration_calibration_20261218.md`。
  未过技能门槛前只改善概率口径，不声明技能。
- **gap 腿模型（2026-12-18 起）**：`gap_nowcast.py` 用 A50 09:00/前收、
  SOX/纳指/SPY、FXI/KWEB/ASHR 对 SPY 的 β252 残差预测次日 gap；预登记
  `logs/research_registration_gap_multifeature_20261218.md`，IS 2016-2020、
  OOS 2021-2026 n=1444，Brier 0.1931 vs coin 0.25、命中 69.6%，已过预登记闸门。
- **技能门槛（出数前锁）**：n ≥ 60，且 Brier 优于 0.5 常值的幅度 > 1×SE
  （配对差分），才标 `SKILL_CANDIDATE`；否则 `INSUFFICIENT_N` / `NO_SKILL`。
- 校准表只做诊断；n<60 不做 isotonic/Platt，避免用 44 条样本拟合概率。
- `report` 另输出 **in-sample 收缩诊断**：把 p 向 0.5 收缩 0/25/50/75% 的 Brier；只用于判断是否过自信，n<60 不改概率。2026-11-26：n=50，Brier 0.2653→0.2610→0.2570→0.2534（75%），仍不如 p=0.5 的 0.25。
- 状态预测（`state_forecast_ledger.csv`）仍按原轨道单独评分；不因方向台账
  拆腿而改变其判据。

## 广度 nowcast

- 来源：`market_daily_study.csv` 的 `breadth_up_pct / breadth_median_pct /
  breadth_lt_neg1_pct / breadth_divergence`。
- 只记录 **T-1 收盘**广度（`latest_breadth` 强制 `date < market_date`），
  禁止把目标日收盘广度回填进预测。
- `breadth_divergence=1` 表示“指数方向与中位股票方向相反”，在报告中标
  `NARROW_RALLY`，用于提醒“指数强、个股弱”，**不直接改概率**。
- 广度是否具有次日预测力，当前样本不足；未登记假设前不进入 p_up。

## 09:03 外围快照

`preopen_check.py` 写 `logs/preopen_snapshot_YYYYMMDD.json`：

- A50 期货、日经期货、恒生期货、USDCNH、WTI、黄金；
- 标普/纳指/道指/SOX 最近收盘（含日期）；
- FXI/KWEB/ASHR（既有 `overnight_market`）；
- `gap_hint.a50_chg_pct`：**描述性开盘参考**，不是收盘方向预测。

`prediction_preflight.py` 读该文件：缺失/早于 09:00 时给
`preopen_snapshot_missing/stale` 告警；它不 fail 预测（外部源可能故障），
但让“没看外围就确认”可见。

## 命令

```bash
# 自动基准（收盘后）
python scripts/prediction_ledger.py auto-base

# 人工/模型登记（09:30 前；09:03 后加 --preopen-confirmed）
python scripts/prediction_ledger.py register \
  --market-date 2026-11-25 --horizon 1 \
  --p-up 0.55 --direction up --confidence mid \
  --p-gap-up 0.52 --p-intra-up 0.49 \
  --edge-status MODEL --event-tag "" \
  --rationale "..." --features "..." --preopen-confirmed

# 结算 + 报告
python scripts/prediction_ledger.py score
python scripts/prediction_ledger.py report

# gap 多特征盘前修订（09:05，09:03 快照之后）
python scripts/gap_nowcast.py --date 2026-12-18 --apply

# 科创50 专项台账（19:45，ETF晚场数据之后）
python scripts/prediction_ledger_588000.py auto-base
python scripts/prediction_ledger_588000.py score
python scripts/prediction_ledger_588000.py report

# 评估（含三腿/校准/样本门槛）
python scripts/prediction_eval.py
```

## 2026-12-18 改进

- 校准：最新评估（`logs/prediction_eval_20261218.md`）模型 Brier 0.2609、
  命中 40.0%，NO_SKILL；自适应收缩 walk-forward 基线 Brier 0.2572，
  仍差于 0.5 常值 0.25；生产 auto-base 在 n≥30 后自动向 0.5 收缩。
- gap 多特征：`logs/gap_multifeature_20261218.{json,md}` OOS Brier 0.1931，
  n=1444，PASS_DEPLOY_CANDIDATE；`gap_nowcast.py` 已实装。
- ETF 专项：`prediction_ledger_588000.py` 已实装（target 588000/000688/159530/588170；
  000688 用 `SH000688` 指数键，588170 拆分前价格按 1:3 复权，159530/588170 走新浪
  ETF 历史+收盘后实时补当日；额外记录 high/low/range 供做T研究）。
- 5 日自动预测暂时下线；历史行保留评估（Brier 0.2653 vs 0.25）。

## 2026-11-24 基线（迁移后首次报告）

- close：n=44，基准率 38.6%，Brier 0.2656 vs 0.5 常值 0.2500，命中 36.4%；
  `INSUFFICIENT_N`（n<60）。
- gap/intra：旧行无预测概率，n=0（`NO_DATA`）；历史已结算结果仅作描述：
  gap 上涨率 33.3%（n=24）、intra 50.0%（n=24）。
- 结论不变：**NO_SKILL，不允许据此改交易**。v2 只是把“哪里可能有时效”
  （gap）和“哪里是噪声”（收盘方向）分开记录。
