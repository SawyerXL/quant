# QMT 内置模型参数核对（2027-01-02）

只读审计；不下单、不启动 execute 模型。

## 1. 当前保留模型与源码一致性

| Windows 导入文件 | 本地源文件 | SHA-256（本地 = Windows import_models） | 关键参数 |
|---|---|---|---|
| `P2_SNAPSHOT_V5.py` | `qmt_builtin/model_p2_snapshot_ready.py` | `b525eba4...b377f6cd9` | `ACCOUNT_ID=80008641`、`SNAPSHOT_ENABLED=True`、`ACCOUNT_DEBUG_ALL=False`、30s timer |
| `MODEL_P3_STOCK_EXECUTE_DAILY.py` | `qmt_builtin/model_p3_stock_execute_ready.py` | `4ae280d2...a540d2` | `CAPITAL=300000`、`TOTAL_CAPITAL=1000000`、`EXEC_ENABLED=False`、`RUN_DATE="AUTO"` |
| `MODEL_P2_CB_EXECUTE_DAILY.py` | `qmt_builtin/model_p2_cb_execute_ready.py` | `3e845794...7b953e` | `CAPITAL=700000`、`TOTAL_CAPITAL=1000000`、`EXEC_ENABLED=False`、`EXEC_DATE="AUTO"`、`MAX_PER_TICK=5` |
| `MODEL_P3_STOCK_DRYRUN.py` | `qmt_builtin/model_p3_stock_dryrun.py` | 保留 | `CAPITAL=300000`，无 `passorder` |

- `ACCOUNT_ID` 统一为仿真账户 `80008641`；`qmt_builtin/model_p1_readonly.py` 仍是占位符 `REPLACE_WITH_ACCOUNT_ID`（未导入策略列表，不参与）。
- 当前 V5 快照运行验证：2027-01-02 11:31:11 快照 26 持仓、0 委托，account 25 字段含标准 `curr_margin=566233.89`，无 `all_numeric` 调试字段；每 30s 输出正常。
- `EXEC_ENABLED=False`、`RUN_DATE/EXEC_DATE=AUTO`（以篮子日期元数据为硬闸），两个 execute 模型未启动/未运行。

## 2. QMT 策略交易界面设置（已于 2027-01-02 18:11 修正）

- 2027-01-02 18:07–18:11 Codex GUI 修正（outbox `report_20270102_param_fix.json`：
  `status=success`、`v5_running=true`、`errors=[]`）：
  - 修正前：策略交易主图 `沪深300(000300)`、周期 `日线`；模型研究默认周期 `日线`、
    默认品种 `000300 沪深300`、复权 `等比前复权`、快速计算 0。
  - 修正后：策略交易主图 `000001 上证指数`（选择上交所 000001，非平安银行）、
    周期 `1分钟`、模拟；模型研究默认周期 `1分钟`、默认品种 `000001 上证指数`、
    复权 `不复权`、快速计算 `500`；刷新间隔保持 0。
  - 重启后 QMT 日志 18:07–18:14 连续输出 `QMT_SNAPSHOT`，上下文显示
    `[SH000001][1分钟]`；18:14:51 快照 26 持仓/0 委托，`snapshot_pull.py` 已更新 latest，
    `desk_daily_recon` `ok=true breaks=[]`。
  - 注：修正后主图下方复权标签仍显示“等比前复权”（界面缓存/显示口径），
    但模型研究设置已保存“不复权”；V5 快照只用账户/持仓/委托接口，不依赖该标签。
  - Computer Use 对重启确认模态框返回激活失败，该确认框由用户手动点击“确定”完成重启。

## 3. 旧模型（已获用户批准删除的白名单）

`P2_SNAPSHOT.py`、`P2_SNAPSHOT_V2.py`、`P2_SNAPSHOT_V3.py`、`P2_SNAPSHOT_V4.py`、
`P2_DATAPROB.py`、`P2_DRYRUN.py`、`P2_ORDER_SMOKE.py`、`P2_RISK_DRYRUN.py`、
`P2_SELL_PROBE.py`、`P2_CB_EXECUTE.py`、`MODEL_P3_STOCK_SMOKE_READY.py`。
这些旧探针/旧版参数（如旧 P2 模型 CAPITAL=1,600,000、部分 SMOKE/PROBE_ENABLED=True）
不得再运行；`MODEL_P3_STOCK_SMOKE_READY.py` 本地已 `SMOKE_ENABLED=False`。

**清理执行（2027-01-02 16:25，用户明确批准后）**：
- 11 个旧模型源文件从 `F:\国金QMT交易端模拟\python\` 移动备份到
  `C:\quant_sim\model_cleanup_backup_20270102\`（11/11 已确认原路径不存在，可回滚）。
- 保留并复核存在：`P2_SNAPSHOT_V5.py`、`MODEL_P3_STOCK_EXECUTE_DAILY.py`、
  `MODEL_P2_CB_EXECUTE_DAILY.py`、`MODEL_P3_STOCK_DRYRUN.py`。
- QMT 日志 16:25:41 仍输出 `P2_SNAPSHOT_V5.py ... QMT_SNAPSHOT`，只读快照未受影响；
  execute 模型未启动。
- 注：QMT 客户端未重启，模型研究/模型交易界面列表可能需在界面刷新/重开后才反映
  文件删除；未重启 QMT（避免中断 V5 快照与登录态）。
