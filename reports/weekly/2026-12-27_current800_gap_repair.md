# 当前 CSI800 2026 日线缺口修复（2026-12-27）

**对象**：当前官方 CSI800（`csi800_members_official.parquet` as_of 2026-12-21，800 只）
2026-01-01~2026-12-25 本地日线与交易日历的缺口。触发：今日 07:30
`coverage_scan_20261227.csv` 中当前 800 有 23 只候选缺口；另发现 5 只
2026 年首个本地 bar 晚于 1 月首个交易日的成员（001248/001399 等），一并核验。

**来源与方法**：`scripts/repair_current800_gaps_baostock_20261227.py`，baostock
`query_history_k_data_plus`（adjustflag=3 原始价，tradestatus 独立核验）；
股→万股 ÷1e4、元→万元 ÷1e4；只补本地缺失且 `tradestatus=1` 的日期；
重叠日 `local_close/bs_close` 中位数为 1.0000（前后锚均在 ±0.5%），
OHLC 括号、量价均值、身份、无>50%跳变、无重复日期全部通过。

## 修复明细（4 只 / 28 行）

| 代码 | 补入日期 | 行数 | 锚比值 | 说明 |
|---|---|---:|---:|---|
| 001248 | 2026-07-02, 07-03, 07-06 | 3 | post 1.0000 | 2026-07-02 为 baostock 首个交易日（新股首日） |
| 001399 | 2026-06-26 | 1 | post 1.0000 | 新股首日；6/29 已有行 pct_chg 同步重算为 −17.4762 |
| 600236 | 05-11,12,13,15,21,29; 06-05,09; 07-01,02,03,06 | 12 | pre/post 1.0000 | 14 个受洞影响的 pct_chg 一并重算（含 07-07 前收） |
| 601126 | 同上 12 天 | 12 | pre/post 1.0000 | 14 个受洞影响的 pct_chg 一并重算 |

- 600236/601126 均为 2026-12-21 新纳入/回归 CSI800 的成员，此前不在
  10-25 回填的 current800/PIT 名单内；001248 也不在 PIT 名单；001399 因
  缺首日未被 coverage scan 捕获。
- 已有行不覆写；除受洞边界影响的 pct_chg 外，其余已有字段保持不变。

## 停牌核验扩展

- 同步查询候选成员在 baostock 的 `tradestatus=0` 缺失日，写入
  `data_store/meta/verified_suspensions.parquet`：**151 行 / 20 只**
  （此前 54 行 / 8 只；原文件已备份 `data_store/backup_verified_suspensions_20261227.parquet`）。
- 修复后全量审计：当前 CSI800 2026-01-01~2026-12-25 范围内
  **0 只存在未解释的缺失日期**（所有缺失日均已进入 verified_suspensions 或
  不属上市后区间）。
- 剩余晚首日代码：001248（7/2 上市）、001257（3/31 上市）、001399（6/26 上市）、
  002049（1/5~1/14 停牌）、601112（1/29 上市），均已与 baostock 核对。

## 验收与残余

- `weekly_data_quality.py --out logs/weekly_data_quality_20261227_after_repair.json`
  重跑：行情/身份/财务/成分股/停复牌全 OK；分红除权仍 **1 项 FAIL：48 行
  除权除息日为 None**（未改动，另案）。
- 备份：原 4 只 2026 日线在 `data_store/backup_current800_gaps_20261227/`；
  verified_suspensions 原表在 `data_store/backup_verified_suspensions_20261227.parquet`。
- 日志：`logs/repair_current800_gaps_20261227.json`、`logs/weekly_data_quality_20261227_after_repair.json`。
- 盲区：只扫描了当前 CSI800 的 2026 年；未回扫 2019-2025 或非当前成员；
  baostock 原始价与本地 qfq 仅在重叠日锚校验（本次锚=1.0000）；600236
  2026-06-15 本地单日 qfq 差（0.976）为既有行未改动，留待复权口径审计。
- 测试：`.venv/bin/python -m pytest -q tests/test_verified_suspensions_20261227.py
  tests/test_research_pipeline.py tests/test_project_evolution.py` → 12 passed。
