# A股交易台日历核查 20270101

- calendar: cn-a-share-20270101
- checkpoints: 36；missing: 0
- ok: True

## 检查点

| 时间 | 脚本 | 角色 | 状态 |
|---|---|---|---|
| 06:30 | scripts/build_cb_data.py | CB Data Ops | OK |
| 07:03 | scripts/data_quality_check.py | Data Ops | OK |
| 07:30 | scripts/calendar_coverage_scan.py | Data Ops | OK |
| 07:30 | scripts/archive_index_members.py | Data Ops | OK |
| 08:10 | scripts/build_cb_snapshot_recent.py | CB Data Ops | OK |
| 08:20 | scripts/qfq_drift_check.py | Data Ops | OK |
| 09:03 | scripts/preopen_check.py | Head of Desk | OK |
| 09:05 | scripts/gap_nowcast.py | Research | OK |
| 09:05 | scripts/cb_expiry_alert.py | CB Risk | OK |
| 09:10 | scripts/qmt_health_alert.py | Windows Ops | OK |
| 09:20 | scripts/desk_open_brief.py | Head of Desk | OK |
| 14:25 | scripts/daily_signal_a_grouped.py | Strategy | OK |
| 14:28 | scripts/cb_signal.py | Strategy | OK |
| 14:29 | scripts/risk_precheck.py | Risk | OK |
| 14:29 | scripts/sync_p3_baskets.py | Execution | OK |
| 14:50 | scripts/check_execution_chain.py | Execution | OK |
| 15:05 | scripts/qmt_snapshot_from_log.py | Middle Office | OK |
| 15:10 | scripts/reconcile.py | Middle Office | OK |
| 15:15 | scripts/desk_daily_recon.py | Middle Office | OK |
| 15:20 | scripts/compliance_surveillance.py | Compliance | OK |
| 15:20 | scripts/desk_tca.py | Execution TCA | OK |
| 15:42 | scripts/live_performance_track.py | Research | OK |
| 17:00 | scripts/daily_data_update.py | Data Ops | OK |
| 17:50 | scripts/check_config_alignment.py | Model Risk | OK |
| 18:10 | scripts/unit_consistency_check.py | Data Ops | OK |
| 18:15 | scripts/market_daily_study.py | Research | OK |
| 18:20 | scripts/market_state_forecast.py | Research | OK |
| 18:25 | scripts/prediction_ledger.py | Research | OK |
| 18:40 | scripts/daily_health_line.py | Risk/Ops | OK |
| 18:45 | scripts/desk_brief.py | Head of Desk | OK |
| 20:00 | scripts/ci_gate.py | Model Risk / DevOps | OK |
| 20:00 | scripts/backup_state.py | DevOps | OK |
| 22:35 | scripts/news_capture.py | Research | OK |
| 22:40 | scripts/check_tick_freshness.py | Data Ops | OK |
| 22:45 | scripts/news_event_ledger.py | Research | OK |
| 22:48 | scripts/news_precheck.py | Research | OK |
