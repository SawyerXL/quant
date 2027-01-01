# NAV / 纸面账本迁移方案（待用户拍板，2027-01-02）

> 状态：**已获用户批准并执行（2027-01-02）**。旧文件已归档；新 NAV 起点 2026-12-31（30/70，种子 1.0）；旧 10-20→10-27 账本保留在 `logs/archive/`。
> 用户批准：2027-01-02「按你的建议继续」——方案 A + satellite 统一按 30/70 口径。
> 背景：外部 xtquant 快照链冻结在 2026-10-27；新内置快照链只有 2026-12-31 一份（`logs/qmt_snapshot_archive/snapshot_20261231.json`）。`qmt_nav_track.detect_gaps` 对 >20 天缺口 fail-closed，因此 NAV/纸面账本停在 10-27，健康行 2 条告警。

## 1. 现状事实（机器读出）

- 旧 `logs/qmt_nav_history.parquet`：63 行，2026-07-20 → 2026-10-27；旧口径 1M 股票 + 600k CB（不是当前 30/70 的 300k/700k）；最后一行：
  - `nav_a=1.019927`, `nav_cb=0.991557`, `nav_combined=1.009288`
  - 股票持仓 1 只、CB 25 只。
- 新内置快照 `2026-12-31 15:04:53`：26 只持仓
  - 股票：600000 100 股，市值 1,158.00 元（合规 low extra；是否清仓待用户）
  - CB：25 只，市值 565,119.77 元
  - 账户：total 9,971,365.94 / cash 9,405,133.31 / market 566,277.77（有 45.14 算术差，见另案）
- 纸面账本（都停在 10-27）：
  - `logs/satellite_cb_paper.csv` 6 行（10-20 初始化 + 10-21..27）；state `start_date=2026-10-20`, `nav_cb_start=0.990097`, `nav_combined_start=1.008510`
  - `logs/cb_overlay_paper.csv` 5 行（10-21..27），paper_nav=1.000395
- 缺口：2026-10-28 → 2026-12-30 无任何可用持仓快照（>20 天），无法按真实持仓/收盘价重建；只能用未来快照做前向 NAV。

## 2. 方案比较

| 方案 | 做法 | 优点 | 缺点/风险 | 结论 |
|---|---|---|---|---|
| **A. 归档重置（推荐）** | 把旧导航/纸面账本原样归档为 legacy-through-20261027；以 2026-12-31 内置快照为**新起点**，NAV 种子=1.0（30/70：股票 300k、CB 700k）；之后每个内置快照日按现有 `qmt_nav_track` 逻辑前向计算；纸面账本从新起点重新开始 | 口径清晰、无伪造数据、与 30/70 配置一致；下一交易日 15:05 快照后即有 2 点 NAV；健康行告警可闭环 | 丢失 10-28→12-30 期间连续 NAV（本来就不存在）；旧 10-20→10-27 纸面记录需另存 | **推荐** |
| B. 等补齐快照 | 恢复 10-28→12-30 的持仓快照后再重建 | 历史连续 | 外部链已冻结、柜台无历史快照可导出；不可行；告警长期挂着 | 不选 |
| C. 用指数/估算桥接 | 用指数或估算持仓补 10-28→12-30 收益 | NAV 曲线不断 | 伪造 mark-to-market，违反数据闸门/口径纪律；无法审计 | 拒绝 |

## 3. 方案 A 执行清单（批准后做）

1. **备份/归档**（不删除）：
   - `logs/qmt_nav_history.parquet` → `logs/archive/qmt_nav_history_legacy_through_20261027.parquet`
   - `logs/satellite_cb_paper.csv` / `logs/satellite_cb_paper_state.json` → `logs/archive/`
   - `logs/cb_overlay_paper.csv` → `logs/archive/`
   - 记录 `as_of=2026-12-31`、旧末值、原因、批准记录。
2. **NAV 重建**：给 `qmt_nav_track` 增加显式 `--reset-from 2026-12-31` 参数（一次性命令，不写死日期；不改默认 fail-closed 行为），只使用 `date >= 2026-12-31` 的快照；首行种子：
   - 股票腿 equity=300,000、CB 腿 equity=700,000，nav_a=nav_cb=nav_combined=1.0
   - invested_a≈1,158（600000 100股）、invested_cb≈565,120（25只CB），n_pos=1/25/26
   - 之后每日按现有价格/收益/费用/现金利息逻辑前向推进。
3. **纸面账本重置**：
   - `satellite_cb_paper_state.json` 重新初始化：`start_date=2026-12-31`, `nav_cb_start=1.0`, `nav_combined_start=1.0`；注意 `satellite_cb_paper.py` 的旧核心规模常量 CORE=1.6M/CORE_100W=1M 与 30/70 口径需一并核对后再重启（只影响纸面，不下单）。
   - `cb_overlay_paper.py`：重置后 live NAV 首日无收益率，需在脚本中跳过首日（或从第二个快照日起算），不能让 backtest nav 与 12-31 新起点混接；旧的 10-21→10-27 5 行归档。
4. **验证**：重跑后检查首行 nav=1.0/收益 0、新快照次日收益有限；`restore_drill`；健康行 2 条纸面账本告警消失；旧文件仍在 archive 可追溯。
5. **文档**：更新 incidents_registry（纸面账本停滞关闭方式）、daily_health_line 说明、memory；若用户以后要恢复连续曲线，只能用新一段前向，不回填。

## 4. 需要用户确认的点

- 是否批准 **方案 A（2026-12-31 重置起点，旧账归档）**？
- 600000 的 100 股 extra 是否要在重置前/后清仓（另案，不影响 NAV 种子，影响下一快照收益/持仓）。
- `satellite_cb_paper` 是否还要保留旧 1.6M 核心规模档，还是统一按 30/70（1M 核心 + 5 万卫星/其它档）重算（纸面口径，需明确后才重启）。

> 批准后我按清单执行并留痕；未批准前继续按 fail-closed 告警，不静默恢复。


## 5. 执行记录（2027-01-02）

- 归档清单：`logs/archive/nav_paper_migration_20270102.json`
  - 旧 NAV：`logs/qmt_nav_history.parquet` 63行 2026-07-20→2026-10-27 → `logs/archive/nav_history_legacy_through_20261027.parquet`（sha256 `5ad3125...`）
  - 旧 satellite：`logs/archive/satellite_cb_paper_legacy_through_20261027.csv` / `..._state_legacy...json`
  - 旧 overlay：`logs/archive/cb_overlay_paper_legacy_through_20261027.csv`
- `scripts/qmt_nav_track.py`：加 `build_nav(reset_from=...)` / `rebuild_and_save(reset_from=...)` / `--reset-from`；元数据 `logs/qmt_nav_history.meta.json` 记录 `reset_from=2026-12-31`；默认 fail-closed 行为不变（不带 reset 且无 meta 时仍会因 >20 天缺口报错）。
- 新 NAV 种子（2026-12-31）：`nav_a=1.0, nav_cb=1.0, nav_combined=1.0`，`invested_a=1,158`（600000 100股），`invested_cb=565,120`（25只CB），`n_pos=1/25/26`；对账：`logs/qmt_nav_history.parquet` 1 行。
- `scripts/satellite_cb_paper.py`：`CORE=1,000,000`（30/70口径统一）；state 重置 `start_date=2026-12-31, nav_cb_start=1.0, nav_combined_start=1.0`，新 seed 行 `2026-12-31 sat_ret=0 combined_nav=1.0`。
- `scripts/cb_overlay_paper.py`：live 首日无收益时写 seed 行 `2026-12-31 cb_ret=0 paper_ret=0 paper_nav=1.0`；后续第二快照日起按 combined_nav 锚定 backtest 末值+新 live 收益前向推进；不伪造缺口收益。
- `scripts/qmt_snapshot_from_log.py`：15:05 解析快照后自动调用 `rebuild_and_save()`（失败只记录 error 不阻断快照解析；NAV 重建日志可见）。
- 健康行验证：alerts **7→5**（卫星/CB overlay 停滞两条消失）；剩余 5 条为 002028、45.14、人工三层预测、tick缺失/覆盖（均 Windows/人工侧）。
- 测试：`tests/test_nav_track.py` 增 reset 过滤用例；CI 全量待跑。
