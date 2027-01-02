# coding: utf-8
"""CB 月度日程唯一实现：snapdelay 与实盘一致（2027-01-02 审计 F4）。"""
import pandas as pd
import pytest

from data.cb_select import schedule_rebalance_due


def test_snapdelay_never_trades_on_snapshot_day():
    snap = pd.Timestamp("2026-10-01")
    assert schedule_rebalance_due("snapdelay", snap, snap, None) is False
    # 旧同 bar 口径仅用于显式复现
    assert schedule_rebalance_due("monthly_same_bar", snap, snap, None) is True


def test_snapdelay_trades_first_day_after_snapshot_once():
    snap = pd.Timestamp("2026-10-01")
    day = pd.Timestamp("2026-10-09")
    assert schedule_rebalance_due("snapdelay", day, snap, None) is True
    assert schedule_rebalance_due("snapdelay", day, snap, snap) is False
    assert schedule_rebalance_due("snapdelay", pd.Timestamp("2026-10-12"),
                                  snap, snap) is False


def test_snapdelay_holiday_snapshot_rolls_to_next_trading_day():
    snap = pd.Timestamp("2026-02-01")  # 周日
    assert schedule_rebalance_due("snapdelay", pd.Timestamp("2026-02-01"),
                                  snap, None) is False
    assert schedule_rebalance_due("snapdelay", pd.Timestamp("2026-02-02"),
                                  snap, None) is True


def test_unknown_schedule_raises():
    with pytest.raises(ValueError, match="unknown schedule"):
        schedule_rebalance_due("bogus", pd.Timestamp("2026-10-01"),
                               pd.Timestamp("2026-10-01"), None)
