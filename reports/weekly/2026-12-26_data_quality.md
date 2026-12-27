# 数据质量周检报告 — 2026-12-26

> as_of：2026-12-26（周六，非交易日；最近一个已过交易日 = 2026-12-25 周五）。
> 检查范围：行情 / 身份一致性 / 财务 / 成分股 / 停复牌 / 分红除权（新增身份一致性域）。
> 所有数字来自脚本输出（`scripts/weekly_data_quality.py`，结果 `logs/weekly_data_quality_20261226.json`）。
> 本周为补跑周检（上次 2026-11-29，周检无 cron 任务）；期间发现并修复 P0 级身份错配。

## 本周一句话结论

**周检发现 P0 级日线身份错配**：MCP FinQuery 初始建库（2026-09-02）把别只股票的
历史行情写进 **80 个代码**（例：`001257` 盛龙股份 2016-2026.6.2 实为波导股份
600130；`002181` 粤传媒实为马应龙 600993；`603012` 创力集团 2022-2026 实为美股
LTRX 创力/币种 USD）；其中 6 只曾进入 CSI800 PIT、1 只（001257）已进入当前
CSI800。已用新浪 qfq 全史重拉修复（80 只全部通过校验），并同时修复：
`689009` 全史重建（baostock，补 36 个交易日缺口 + 修旧覆写列错位）、
财务文件覆盖 89 只补全至 0 缺口、分红缺失 46 只补 25 只（21 只无分红历史）、
分红重复 6 行去重、73 个未来空目录清理、`000001.parquet.bak` 归档。
修复后身份错配 0、落后 0、长缺口 0、财务覆盖 0 缺口。

## 0. 方法与口径声明

- **宇宙**：`meta/csi800_members_official.parquet`（800 只，as_of=2026-12-21）。
- **交易日历**：`meta/trade_calendar.parquet`，过滤 `<= 2026-12-26` 后最近交易日 = 2026-12-25。
- **身份一致性新检查**：扫描近两年全部日线文件 + 宇宙 2019+ 全历史，共 15456 文件，
  校验行内 `股票代码/证券代码/code` 与文件名一致、`币种` 为 CNY。
- **盲区声明（闸门七）**：
  1. 量价比值 `amount/volume` 对「量额同倍缩放」单位混写不敏感；且 qfq 价格与未复权
     成交额历史段天然不一致（见 §1 说明）。
  2. 停复牌仍无独立表，长缺口只能从日线缺失推断；本周用 baostock/Sina/Tencent 三源
     对 `301611` 缺口做了交叉确认（见 §4）。
  3. 同花顺补的 25 只财务文件与东财 870 只口径同为“年化 ROE / TTM EPS / BVPS”，
     但来源不同，已在 `logs/fill_missing_financial_ths_20261226.json` 留痕。

## 1. 行情（daily/YYYY/*.parquet）

| 检查项 | 结果 | 明细 |
|---|---|---|
| 宇宙日线文件存在性 | ✅ | 800 只均有文件（0 只无文件） |
| 最新日期落后 | ✅ | 0 只（修复前：689009 停 12-03） |
| 文件内重复日期 | ✅ | 0 只 |
| 近 20 交易日缺失 | ⚠️ | 1 只：`301611` 缺 10 天（12-11~12-24，独立源证实停牌，见 §4） |
| OHLC 一致性 / 零负价 | ✅ | 0 只 |
| 单日跳变 >30% | ✅ | 0 只（修复前：001257 +411% 为错配切换造成） |
| 量价比值偏离 ±20% | ⚠️ | 59 只（历史遗留 qfq/未复权成交额口径差，待裁定，不自动修） |
| 目录卫生 | ✅ | 空年目录 0（清理 73 个）；杂散文件 0（`000001.parquet.bak` 已归档） |

### P0 身份错配修复（脚本 `scripts/repair_daily_identity_20261226.py`）

- **检测**：全历史 1990-2026 扫描，行内 `股票代码/证券代码` != 文件名或 `币种 != CNY` →
  80 个代码（2016-2026 存在错配文件；其中 6 只曾进入 PIT CSI800：
  000031/000401/000403/000541/000581/002081；001257 为当前 CSI800 新成员）。
- **修复**：新浪 qfq 全史重拉（与日更同源、同单位契约 万股/万元），
  逐只校验：近期正常段收益锚（2026-07 后与库内正常段中位差 <0.005，除权日≤2 天）、
  baostock 2024-2025 收益锚（corr>0.95、坏日≤8）、OHLC、量价、绝对量级、跳变。
  **80/80 通过**；备份 `data_store/backup_daily_identity_20261226/`；
  `adjust_basis_registry` 标记 `sina_qfq_repair_20261226`；
  结果 `logs/repair_daily_identity_20261226.json`。
- **修复后**：再次全历史扫描身份错配 **0**。

### `689009` 全史重建（脚本 `scripts/repair_689009_baostock_20261226.py`）

- 根因：2026-10-10 `fix3_tx` 覆写时列名错位（amount 存成成交量，缺 volume/pct_chg）；
  2026-12-04 起新浪对 `sh689009` 报 `No value to decode`，日更断供 36 个交易日。
- 修复：baostock qfq 重拉 2020-10-29~2026-12-25（1496 行，剔除停牌日），
  近期正常段锚 close 最大差 0.000、2026 缺失交易日 0；备份
  `data_store/backup_689009_20261226/`；registry 标记 `baostock_qfq_rebuild_20261226`。

## 2. 财务（financial/*.parquet + financial_quarterly.parquet）

| 检查项 | 结果 | 明细 |
|---|---|---|
| 财务文件覆盖 | ✅ | 895 文件；宇宙 800 只缺 **0**（修复前缺 89） |
| report_date 重复 / 乱序 | ✅ | 0 |
| 极端值 | ✅ | 0 |
| financial_quarterly | ✅ | 171471 行，0 重复，最新报告期 2026-09-30 |

- 补数：东财 `init_financial._download_one` 补 64 只；剩余 25 只（新/次新：
  001257、301611、688xxx 等）东财接口返回空，用同花顺 `stock_financial_abstract_ths`
  按同口径补全（`scripts/fill_missing_financial_ths_20261226.py`）。
- 结果文件：`logs/fill_missing_financial_20261226.json`、`logs/fill_missing_financial_ths_20261226.json`。

## 3. 成分股（csi800_* / pit_weights / members_history）

全绿：official 800 只（as_of=2026-12-21）、pit_weights 75200 行 0 重复且权重和正常、
members_history 15 个周快照均 800 只。

## 4. 停复牌

| 检查项 | 结果 | 明细 |
|---|---|---|
| 停复牌专表 | ⚠️ | 无独立表（结构性缺口，未变） |
| 近 90 交易日长缺口 | ✅ | 0 只（`689009` 36 日缺口已修复） |

- `301611`（近 20 日缺 10 天，12-11~12-24）：**独立源证实停牌**——baostock
  `tradestatus=0` 10 天、Sina/Tencent 同期均无 bar、12-25 复牌（baostock 返回 19 行，
  本地 12-25 已补入）。非数据洞，不补造 bar。
- `689009`：数据缺口已用 baostock 补全（非停牌）。

## 5. 分红除权（dividends_sina.parquet + adjust_basis_registry.parquet）

| 检查项 | 结果 | 明细 |
|---|---|---|
| 同(码,除权日)重复 | ✅ | 0 行（修复前 6 行/3 组 0 派息占位；删 3 留 3，已备份） |
| 负派息 / 非交易日 | ✅ | 0 |
| 未来除权日 | ⚠️ | 1 行：000688 公告 2026-12-23 派息 5.2，除权日 2026-12-30（合法未到期） |
| 除权日缺失（None） | ⚠️ | 48 行 |
| 宇宙分红覆盖 | ⚠️ | 覆盖 1338 只；宇宙内无分红记录 **21** 只（修复前 46 只；补 25 只有分红，21 只无分红历史/次新） |
| dividends_sina as_of | ✅ | 2026-12-26 12:47（补数行），旧行仍为 2026-10-10 |
| adjust_basis_registry | ✅ | 5577 行，0 重复；新增 sina_qfq_repair_20261226=80、baostock_qfq_rebuild_20261226=1 |

- 补数脚本 `scripts/fill_missing_dividends_20261226.py`；备份
  `data_store/backup_dividends_20261226/dividends_sina.parquet`；
  结果 `logs/fill_missing_dividends_20261226.json`。

## 6. 结论与待办

**本周已做**：
1. 80 只身份错配日线全史重拉修复 + 新增身份一致性周检域 + `save_daily`/`MCPSource` 身份闸门；
2. 689009 全史重建；
3. 财务缺 89 → 0；分红缺 46 → 21（补 25 只有数据），分红重复 6→0；
4. 清理 73 空目录 + `000001.parquet.bak` 归档；
5. 修复周检脚本「宇宙日线文件存在性」误报旗标；
6. 写库范围登记 `conclusion_deps.record_scope`，7 条结论被标需复核
   （pool30_vs_800_draw / pool_contribution_neg / s68_four_arms / timing_effect /
   component_effect / pool30_negative_alpha / residual_upper_bound）。

**剩余挂账**：
- **P1 受影响结论复核**：6 只 PIT800 旧成员 + 001257 的数据历史已改，
  上列 7 条结论（均为 2019-2026 全市场/池排名类）需重跑或确认无影响。
- **P2** 量价比值 59 只（历史 qfq 口径残留，未动）。
- **P2** 21 只无分红记录宇宙成员（多为次新/未分红，需逐只确认而非补造）。
- **P2** 分红除权日缺失 48 行（None）未处理。
- **P3** 无独立停复牌表；周检无 cron 任务（本次为手动补跑）。
- **数据源遗留**：新浪 `sh689009` 报 `No value to decode` 仍未恢复；已在
  `data/source/akshare_source.py` 加 **baostock qfq 兜底**（新浪+东财均空时自动启用，
  万股/万元契约；689009 12-25 实测与库内一致，3 个单测通过）；QMT 快照/隧道仍停
  （与数据周检无关）。

## 2026-12-27 追加：停牌独立核验与周检 5→3

- 新增 `scripts/verify_suspensions_baostock_20261227.py`：对近 120 交易日有缺失的 11 只宇宙代码查 baostock `tradestatus`，
  生成 `data_store/meta/verified_suspensions.parquet`（54 行 / 8 只，独立源核验停牌；日志 `logs/verify_suspensions_20261227.json`）。
- 周检 `scripts/weekly_data_quality.py` 接入豁免：近 20 日缺失 `301611`（12-11~12-24，10 日）→ 豁免；停复牌专表 → 独立核验表；
  最终周检（`logs/weekly_data_quality_20261227.json`）由 5 项未通过降为 **3 项**：
  1. 量价比值 59 只（历史 qfq vs 未复权成交额，待裁定）；
  2. 分红负/未来/非交易日：未来除权日 1（000688 12-30 合法公告）、除权日缺失 48；
  3. 分红覆盖：宇宙内无分红记录 21 只。
- 未核验缺口 6 行：`001248`/`600236`/`601126` 于 2026-07-03、07-06（baostock 无 `tradestatus=0` 记录，保留为缺口，待核）。
- 空目录 73 → 0，杂散文件 0；身份错配 0；财务缺 0。

### 2026-12-27 继续：周检 3 → 1 项未通过

- **量价比值**：改为 `ratio_bad_recent`（仅近 60 交易日，新版 qfq≈原始价）——59 只全部是历史 qfq 价 vs 未复权成交额口径差，近期 0 只异常。
- **无分红 21 只**：`scripts/verify_no_dividend_baostock_20261227.py` 逐只查 baostock `query_dividend_data` 2019-2026，21/21 无分红记录 → `data_store/meta/verified_no_dividend.parquet`（独立源核验，非数据缺失）。
- **未来除权日**：区分 30 天内合法公告（000688 12-30）与 >30 天异常；`除权日缺失` 单列为独立检查（48 行 None 仍未解决 → 唯一 FAIL）。
- 最终周检 `logs/weekly_data_quality_20261227.json`：**1 项 FAIL**（除权日缺失 48 行）。
