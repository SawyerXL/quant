# 事故/异常登记册（Incidents Registry）

> 任何 P0/P1 告警、数据/对账差异、执行链异常、人工 override 都登记；
> 状态 open/closed；关闭需证据。只追加整改记录。

| 发现日期 | 事件 | 严重度 | 状态 | 证据/根因 | 整改/下一步 |
|---|---|---|---|---|---|
| 2026-10-28 | 外部 xtquant 链 connect=-1 连续失败（T0 2735 次/止损 1091 次），心跳停 | P1 | open（待用户决定遗留链处置） | Windows `.env` 仍指旧 Matrix/申万路径+旧账号；非当前国金 | 保持内置唯一通道；禁用遗留自动任务待用户批准，不恢复旧链 |
| 2026-10-30 | tick 采集缺口：最新文件 20261030，覆盖 83/200，117 worker 崩溃 | P1 | open | 2027-01-01 22:40 Windows tick_collect.log 全部200码报"无法连接xtquant服务"（疑似 QMT 终端数据服务未就绪/登录状态或外部 xtdata 通道受限）；早期为 worker 0xC0000409 崩溃 | 先确认 QMT 登录/数据服务是否可用；必要时改数据源/降级补采；补历史缺口 |
| 2026-12-31 | 14:29 篮子同步超时：industry_code.csv raw base64 90KB 被 PowerShell 读超时 | P1 | closed | 大文件 stdin ReadToEnd 90s 超时 | 改 gzip 上传（22.5KB base64），15:14 重跑 PASS 10 文件（commit c1b7c8c） |
| 2026-12-31 | QMT 对账多仓 600000（P3 smoke 遗留 100 股，bear 目标空） | P2 | open（用户裁定） | reconcile 15:10 告警 + 邮件 | 需用户决定是否清仓；执行层目前无可卖/不自动 |
| 2026-12-31 | 002028 历史负持仓记录未在新内置快照出现，清零证据缺 | P1 | open | 旧 positions_latest.json negative -399；新快照无该字段 | 执行层按0隔离；需券商/柜台清零证据后关闭 |
| 2026-12-31 | CB 模型熔断基准用 max(total,CAPITAL)，仿真 997 万种子户 dd≈0 永不触发 | P0 | closed | 旧代码 nav_high 计算错误 | 改策略名义权益 1M + 首tick基准/峰值；15%禁买允卖，测试覆盖（commit a8890ed） |
| 2026-12-31 | QMT "新建策略交易" Qt owned 模态窗 CUA 不可枚举，红队导入失败 | P2 | closed | owned modal 不在 getWindows；CUA WINDOW_CHANGED | 改文件投放 `deploy_builtin_models.py`，hash 校验成功 |
| 2027-01-01 | 每日对账发现 cash+market 9,971,411.08 vs total 9,971,365.94，差 45.14 元 | P1 | open | 快照账户字段 m_dBalance/m_dAvailable 口径差未知（可能冻结/调整） | 需只读取证原始字段（改 snapshot 模型记录更多字段后重启），根因关闭前保持告警 |
| 2027-01-01 | 旧快照/纸面账本停滞（卫星 100w5w、CB overlay 最新 2026-10-27） | P2 | open | 快照冻结历史遗留；NAV 链未接 builtin snapshot | 迁移 NAV/paper 账本到 builtin snapshot 后恢复 |
| 2027-01-01 | 模型文件投放存疑：QMT python 目录现有模型为 base64url 加密存储，plaintext 文件投放可能不在模型列表 | P1 | open | 下载 P2_SNAPSHOT.py 4966B base64url→3722B 密文（与 repo 源等长），非明文；已投放两个 plaintext execute 文件未在 QMT 界面核验 | 需 QMT 重启/界面确认；若不在列表，回退 GUI 导入（用户操作）或找官方支持的导入路径 |
| 2027-01-01 | qfq 漂移候选 002086（basis=unknown_unaudited） | P2 | closed | 审计：本地 2810 日 vs baostock qfq(adj2) max_abs_diff=0.00876，raw!=qfq(18.45) 由 62 行分红/送转解释；registry 改 basis=qfq source=baostock_qfq_audit_20270101 | qfq_drift_check 复跑 flags=0；脚本 scripts/audit_002086_basis_20270101.py |
| 2027-01-01 | 消息面预检漏掉 A股改革措施：12-31 证监会《证券市场先行赔付指导意见》、全国人大常委会《金融法》、12-29 沪深交易所做市规则、12-31 LOF/REITs 安排、12-31 国常会等 | P1 | open（已修复待下一交易日预检实跑复核） | 四根因：①news_capture 仅新浪快讯+CCTV，无证监会/交易所/财政部/中国政府网官方源（本地 feed 对先行赔付/金融法/注册会计师 0 命中）；②news_precheck lookback=1，周一周五发布被周末截断；③CCTV pub_time=YYYYMMDD 与 YYYY-MM-DD 过滤不匹配，CCTV 行全部漏扫；④taxonomy/POLICY_PAT 缺先行赔付/金融法/社保基金/做市/REITs/LOF 等；且缺源覆盖门闩（闸门十四） | news_capture 增 5 个官方源+news_capture_state.json；lookback 日历感知且最小 7 天；pub_time 统一 ISO；taxonomy/POLICY_PAT 扩充；precheck 输出 source_coverage/feed_incomplete，prediction_preflight 对 FEED_INCOMPLETE fail-closed；2027-01-01 重跑已捕获先行赔付/金融法/做市/LOF/REITs/社保基金；tests 5 项；当前报告已补 A 层 |
| 2027-01-02 | 纸面账本/NAV 迁移方案A执行：旧 NAV(停10-27,63行)+satellite+CB overlay 归档；2026-12-31 重置 NAV 种子1.0（30/70 300k/700k） | P2 | closed | 用户批准「按你的建议继续」；旧账见 logs/archive/nav_paper_migration_20270102.json；旧口径1M/600k与新口径不混接 | 新 nav_history 1行 seed；satellite CORE=1M seed；overlay seed；qmt_snapshot_from_log 15:05 后自动 rebuild；健康行 alerts 7→5；测试 reset 过滤 |
| 2027-01-02 | 45.14 对账差额更新为 43.88，原始字段已取回 | P1 | open | V3 快照 raw account: total/balance/asset_balance/assure_asset/entrust_asset/pre_balance 均 9,971,367.20；cash/fetch_balance 9,405,133.31；market 566,277.77（stock_value 1,158 + loan_value 565,119.77，fund_value 0）；frozen_cash/frozen_commission/frozen_margin/buy_wait/sell_wait/commission/total_debit/cash_in 全 0；position_profit −28,716.91；cash+market−total=43.88；12-31 total 9,971,365.94→01-02 9,971,367.20（+1.26，cash/market 未变） | 现有字段无法解释；下一步建议 V4 输出全部 account 属性/券商结算口径核对；根因关闭前保持告警 |
| 2027-01-02 | 45.14→43.88 对账差额根因关闭 | P1 | closed | V4 全字段取证：m_dCurrMargin=566,233.89；QMT 账户恒等式 total = cash(9,405,133.31)+curr_margin(566,233.89)=9,971,367.20 = balance/pre_balance/asset_balance；market 566,277.77 − curr_margin 43.88 为 CB 估值/占用口径差；12-31 implied curr_margin=566,232.63，同型差额 45.14（QMT 总量 +1.26 来自 curr_margin 变化，cash/market 未变） | desk_daily_recon 改用 curr_margin 恒等式并报告 market_vs_margin_gap；builtin_snapshot 兼容 V4 all_numeric 回退；2027-01-02 实跑 ok=true breaks=[] gap=43.88；健康行告警 5→4；测试 4项通过 |
