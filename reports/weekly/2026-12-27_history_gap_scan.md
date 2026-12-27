# 当前 CSI800 历史（2019-2025）缺口扫描（2026-12-27）

**对象**：当前官方 CSI800（`csi800_members_official` as_of 2026-12-21，800 只）
本地日线 2019-01-02~2025-12-31；补今天只扫 2026 的缺口审计。

**方法**（只读）：对每只成员读本地 2019-2025 日线日期，在本地首末 bar
区间内与 `trade_calendar` 比对，列出缺失交易日；再逐只向 baostock
`query_history_k_data_plus`（adjustflag=3）查 `tradestatus`：
`0`=停牌（已核验）、`1`=交易日数据洞、无记录=其他。

## 结果

| 项 | 数值 |
|---|---:|
| 当前 CSI800 有本地缺口的成员 | 188 只 |
| 2019-2025 缺失 bond-days 总数 | 1,947 |
| baostock `tradestatus=0`（停牌） | **1,947（100%）** |
| baostock `tradestatus=1`（交易日数据洞） | **0** |
| baostock 无记录/其他 | **0** |

- 缺失最多的为长期停牌/重组股（如 000792 314 天、600816 56 天、002670 30 天），
  均为真实停牌（baostock `tradestatus=0`）；**当前 800 只成员 2019-2025
  无未解释交易日洞**（与 2026 扫/修结果一致）。
- 未写任何数据；不修改 `verified_suspensions` 表（该表目前只含 2026 年缺失的
  151 行/20 只；历史停牌核验结果在 JSON 记录中，若后续要扩大周检豁免可
  再入表）。

## 工件

- 脚本：`scripts/scan_current800_history_gaps_20261227.py`
- 结果：`logs/current800_history_gap_scan_20261227.json`（188 只逐只计数）
- 测试/运行：`.venv/bin/python scripts/scan_current800_history_gaps_20261227.py`（需 baostock）

**盲区**：只覆盖当前 800 只成员的 2019-2025；不覆盖非当前成员、2019 前、
退市后/上市前区间；baostock 自身的停牌标记为独立源；本地/源日历差异未逐日外审。
