# 分红表缺除权日清理（2026-12-27）

**对象**：`data_store/meta/dividends_sina.parquet` 中 48 行 `除权除息日=None`
（2026-12-27 周检最后 1 项 FAIL）。

**取证**：
- 对新浪原始接口 `stock_history_dividend_detail` 重拉 46 个涉及代码（2026-12-27，
  002354 短暂 XML 失败，已单独复核）；
- 用 Tushare `pro.dividend` 独立源拉取同 46 个代码全量实施记录对照；
- 逐行分类结果写入 `data_store/meta/dividend_exdate_exceptions.json`
  （同内容日志 `logs/dividend_exdate_classification_20261227.json`）。

## 结论

| 分类 | 行数 | 证据 | 周检处理 |
|---|---:|---|---|
| 非现金转增/送股记录（`派息=0` 且除权日 None） | **44** | 原始新浪 `转增>0`（43/44 直接 + 002354 单独复核转增 7.84/10股；Tushare `stk_co_rate>0` 一致）；无现金分红事件 | 单独列为“非现金转增记录”（OK，信息项）；不计入现金分红除权日缺失 |
| 现金分红（`派息>0`）源缺失且 Tushare 亦无 ex_date | 3（002192 2017-08-31 / 2018-10-18 / 2019-10-29） | 新浪 raw ex_date=None；Tushare 匹配实施行 `ex_date=None`（记录日分别为 2017-04-28/2018-04-24/2019-04-23） | 列入“已知源缺失例外”，显式披露，不猜日期 |
| 现金分红源缺失且 Tushare 无对应记录 | 1（600572 2004-06-30，派息 6.0） | 新浪 raw ex_date=None、record_date=2004-03-29；Tushare 无匹配实施记录 | 同上 |

- 未做任何**猜测填充**（未用红股上市日/登记日推算）；原始数据未改动；
  `dividends_sina.parquet` 原文件保持原样。
- 周检逻辑 `scripts/weekly_data_quality.py` 更新为：
  - `除权日缺失` 只对 `派息>0` 的现金分红计 FAIL；已知源缺失例外单列，未知=0 才通过；
  - `非现金转增记录` 作为信息项（44 行，不产生现金分红事件）。
- 周检重跑（`logs/weekly_data_quality_20261227_after_exdate.json`）：
  **0 项未通过**（行情/身份/财务/成分股/停复牌/分红除权全部 OK）。
- 测试：新增 `tests/test_dividend_exdate_classification_20261227.py`；
  `.venv/bin/python -m pytest -q tests/test_dividend_exdate_classification_20261227.py
  tests/test_verified_suspensions_20261227.py` → **6 passed**。

## 工件

- `scripts/classify_dividend_exdate_20261227.py`
- `data_store/meta/dividend_exdate_exceptions.json`
- `logs/dividends_raw_48codes_20261227.parquet`（原始新浪重拉缓存）
- `logs/tushare_dividend_46codes_20261227.parquet`（独立源对照缓存）
- `logs/weekly_data_quality_20261227_after_exdate.json`
- `scripts/weekly_data_quality.py`、`tests/test_dividend_exdate_classification_20261227.py`

**盲区**：Tushare 对 600572 2004 记录无对应行；002192 三条旧记录的 ex_date 在
两源均缺；原始新浪对早期送转记录的分红方案字段可能不完整；本次只核验
除权日缺失语义，不重新审计分红金额/历史覆盖。
