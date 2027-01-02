# Audit artifact index (2027-01-02)

为什么有这份索引：2027-01-02 Codex 审计在只含 Git 已提交内容的镜像里运行，
19 个引用文件全部看不到——它们的根因是当时只在 Linux 工作树未跟踪，或位于
被 `.gitignore` 忽略的 `logs/`。本索引钉住已入 Git 的文件 sha256 与复现边界，
让独立审计从任意 clone 都能拿到脚本/登记/结果/文档。

- 生成日期：2027-01-02
- 仓库基线：`main`（本索引与所列文件同一提交）
- 数据边界：`data_store/`（parquet 等）按项目策略不入 Git；仅凭本仓库可复核
  代码路径、口径、登记判据与冻结结果，**不能**在无数据环境重跑数值。
- `logs/config_10_90_20261215.patch`：历史未应用补丁，`git apply --check`
  失败（损坏）；保留为证据，**不得应用**。现行配置 30/70、熔断 15%。
- F4 修复：`scripts/backtest_cb_doublelow.py` 与
  `scripts/backtest_cb_suspension_audit.py` 已改用
  `data.cb_select.schedule_rebalance_due` 的 snapdelay 默认口径；
  旧同 bar 结果需显式 `schedule="monthly_same_bar"` 复现。

## 文件清单

| 文件 | 字节 | sha256 |
|---|---:|---|
| `logs/alloc_30_70_combo_nav_20261113.csv` | 126,627 | `d4dd8c8ca4e9bc152a7466ae28d650832493c458d1c0b117a22d0b2064f75553` |
| `logs/cb_live_alignment_snapdelay_nav.csv` | 396,190 | `8e9d829e20365e136bd623d89efcc8b37f0eeb75615450730ae73ea85146740e` |
| `logs/risk_budget_frontier_20261214.json` | 5,797 | `4c77aec4ee50512f9d6717bf34139e68dfa54094b7bad2f82402019a33ddef0d` |
| `logs/risk_budget_frontier_20261214.md` | 2,278 | `d1502d877fbe6bc8e77ae8599452cd1193834f5def96b2b687db3ecd48b73ec0` |
| `scripts/cb_true_doublelow_ab_20261214.py` | 8,712 | `c6daa354ae35971293152ac3f4eae4f0f002560069b2c30d01b49de78c9a4a48` |
| `scripts/cb_pit_industry_ab_20261214.py` | 8,882 | `6496f8f30e5f3f4025dfbfa4b3f34fb80d365b4acb041d07ccd7c58952769fb4` |
| `logs/research_registration_cb_true_doublelow_20261214.md` | 2,819 | `58aa10e26ff3d5eb0f9d029e50095ea2126fdfc49d287943004c339ae16ec689` |
| `logs/research_registration_cb_pit_industry_ab_20261214.md` | 2,183 | `931d07c6a27214bf9ac3825ced94dd5d591d410f40d2e010d65f1a2279df8d84` |
| `logs/cb_true_doublelow_ab_20261214.json` | 945 | `4b7b33afd094343d30e47ecfd8b9cc7f466d7ee0d41bc41420ba7a40d6ec290e` |
| `logs/cb_true_doublelow_ab_20261214.md` | 950 | `bb49552b881229bb3d9d330538ab3ad05a9dce16e3565a6a916cec71bf9b695c` |
| `logs/cb_pit_industry_ab_20261214.json` | 1,951 | `b056c049d53b99a8882a4dbb8f02164acbfb5cd711abc440ccd9ac8d0e8b99dd` |
| `logs/cb_pit_industry_ab_20261214.md` | 1,311 | `483a97677e43f58d89663103543e2392d72dde116d19ea25e628dbcfd3297baf` |
| `logs/config_10_90_20261215.patch` | 4,693 | `806db0fdd8fc0522f24ee9fea1392dfb6defd4a103d7f5ee848616cf64b362c2` |
| `docs/alloc_10_90_paper_plan_20261214.md` | 1,025 | `172d1d940ddbc1ca9a2eb947285f678703e4f5aebefcc7f6e7c0a32b2a6b0b2d` |
| `docs/alloc_30_70_switch_plan_20261214.md` | 1,996 | `202cbf372462271c4d15b59a62124a6fe0a0ba1abe46572f38eca7271b1e3367` |
| `scripts/star50_core_t_overlay_20261214.py` | 11,952 | `9440176126eec747f8b6b6628cf74b0e4ef8806a316d882b1ef1a10e50349981` |
| `scripts/stock_leg_index_ab_20261214.py` | 8,136 | `32bda6c66d041106e9afaf86837a2f1443a963bca441e1f20c668b8d4e02f3b8` |
| `scripts/cb_clause_event_20261214.py` | 7,861 | `ed557596b9962765aba8f1792a600b8ca0dedc4e332f4991e5bd8bbcbf02b5dc` |
| `scripts/index_rebalance_sse50_20261214.py` | 6,864 | `572ace0a104cb845442538986c31060a7c77b70d897850e62154d6d340ccb657` |
| `logs/research_registration_star50_core_t_overlay_20261214.md` | 3,599 | `c2f0747537e24f63a71f4b45d7d0922d1af507be8c182209b808b3617d49b8b2` |
| `logs/star50_core_t_overlay_20261214.json` | 3,280 | `07b30cda0f4c21d109fc00e57e4a0d2a6efeef021eb648b666d3318c185295f8` |
| `logs/star50_core_t_overlay_20261214.md` | 2,407 | `7e023d9cb504f6a2340ee3f490ba393ebad9ab1a84feea1fa77c7ddecc39a9fc` |
| `logs/research_registration_cb_clause_event_20261214.md` | 3,207 | `3bd284b2d6efcc5142beb62eb73d905932eb51126605cc8d5188e7f95fad8784` |
| `logs/cb_clause_event_20261214.json` | 4,345 | `a235d83974a1eade8125f663451c797df160f847eaa205be2a52d70bbd74cdfa` |
| `logs/cb_clause_event_20261214.md` | 2,246 | `dc46ea56385d026706d2abb72030e3edb40952bd57e895d85154198cad907028` |
| `logs/research_registration_index_rebalance_sse50_20261214.md` | 1,800 | `f0e5707994aebb539a5d68e684df2c918682c6a6b80b2bc3a7a730fe4a92752a` |
| `logs/index_rebalance_sse50_20261214.json` | 1,572 | `84fbdf04e954f2d68e8c735a4b14755d52491b1d9e0ff561f014054b0c4e0281` |
| `logs/index_rebalance_sse50_20261214.md` | 1,043 | `5a949fde978a773ab769c4044c1e97ffa46eef808a2abd4d2753802ed9714335` |
| `logs/research_registration_stock_leg_index_20261214.md` | 2,854 | `3cfc8bbf85ce457e3390dc8921fd93baece69068705dc1d736a69ad33d1acd40` |
| `logs/stock_leg_index_ab_20261214.json` | 2,592 | `1b65490b3b5b7609c2103106db8dc9dc9d4cd54310f3455fb7116c0b634266b1` |
| `logs/stock_leg_index_ab_20261214.md` | 2,013 | `fb05a5fbf0795672e9a01792980609fef6099fbb1593d4724cbfcb84c0d3d6cb` |
| `logs/config_30_70_20261109.patch` | 5,255 | `3ccdc62f9d5b7032a7306699c127fb0794860e081e452cf490b164e7e21d5ca8` |
| `logs/alloc_30_70_stock_nav_20261113.csv` | 131,590 | `301b315c9bde135c34a0fd25b99b51cd48ae3eebef3a059b67f866b39560c828` |
