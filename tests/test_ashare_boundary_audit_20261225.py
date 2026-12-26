"""A股边界规则审计用例（2026-12-25）。

对照 HKUDS/Vibe-Trading（MIT）的 ChinaAEngine / price-limit lookahead /
board order grid 测试思路，独立复核我们自己的回测/执行实现：
  - 689 科创板 CDR 应沿用科创板 ±20% 与 200 股最小买入单位；
  - 涨跌停判定按昨收取整到 0.01；
  - close 执行模型按收盘价判涨跌停；exec_t1_open 按次日开盘价判涨跌停
    （Vibe price-limit-lookahead 对照，2026-12-25 修复）。
"""
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from backtest_engine import apply_filters, limit_status, run_backtest  # noqa: E402
from scripts.backtest_engine_renorm import run_backtest as run_backtest_renorm  # noqa: E402
from scripts.backtest_engine_lotfill import run_backtest as run_backtest_lotfill  # noqa: E402
from backtest_config import DEFAULT_CONFIG  # noqa: E402
from qmt_builtin.p2_risk import limit_band, lot_size, round_buy_qty  # noqa: E402
from execution.trader import _limit_prices  # noqa: E402
from daily_signal_a_v2 import _calc_shares  # noqa: E402

ENGINES = [run_backtest, run_backtest_renorm, run_backtest_lotfill]
ENGINE_IDS = ["main", "renorm", "lotfill"]


def _panel(vals):
    return pd.DataFrame({"689009": vals, "000001": [10.0] * len(vals)},
                        index=pd.bdate_range("2026-01-01", periods=len(vals)))


def test_star_cdr_689_band_is_20pct_not_10pct():
    # +15%: inside ±20% band; old prefix rule (only 688) wrongly marked up
    p = _panel([100.0, 115.0])
    assert limit_status(p, 1, "689009") is None
    # +20%: upper boundary
    p2 = _panel([100.0, 120.0])
    assert limit_status(p2, 1, "689009") == "up"
    # -20%: lower boundary
    p3 = _panel([100.0, 80.0])
    assert limit_status(p3, 1, "689009") == "down"


def test_689_rules_in_p2_and_trader():
    assert limit_band("689009") == 0.20
    assert lot_size("689009") == 200
    assert round_buy_qty("689009", 199) == 0
    assert round_buy_qty("689009", 200) == 200
    limits = _limit_prices(["689009"], {"689009": 10.0}, set())
    assert limits["689009"]["up"] == pytest.approx(12.0)
    assert limits["689009"]["down"] == pytest.approx(8.0)


def test_daily_signal_689_min_lot():
    # budget=35,000 / price=100 = 350 shares; 689 needs 200-lot (old code used 100)
    shares = _calc_shares(["689009"], {"689009": 100.0}, 35_000.0)
    assert shares["689009"] == 200


def test_close_execution_uses_close_based_limit_gate():
    """默认 close 执行模型下，收盘涨停的买入被跳过（与执行价=收盘一致）。"""
    n = 30
    idx = pd.bdate_range("2024-01-02", periods=n)
    closes = np.full(n, 100.0)
    closes[20] = 110.0  # 调仓日收盘涨停（主板 +10%）
    panel = pd.DataFrame({"000001": closes}, index=idx)
    amt = pd.DataFrame({"000001": np.full(n, 1e8)}, index=idx)
    cfg = replace(DEFAULT_CONFIG, pool_size=1, min_bars=5, max_vol20=999,
                  commission=0.0, enable_stops=False, enable_take_profit=False,
                  enable_ma10_exit=False, lot_size=0, limit_gate=True)
    _, info = run_backtest(panel, amt, [str(idx[20].date())], cfg, None)
    assert info["limit_up_blocked"] == 1
    assert info["trades"] == 0


@pytest.mark.parametrize("engine", ENGINES, ids=ENGINE_IDS)
def test_t1_open_limit_up_at_open_is_blocked(engine):
    """Vibe price-limit-lookahead 对照：次日开盘即涨停时买入不应成交。"""
    n = 300
    idx = pd.bdate_range("2024-01-02", periods=n)
    panel = pd.DataFrame({"000001": np.full(n, 100.0)}, index=idx)
    openp = panel.shift(1).ffill().copy()
    # 调仓日 idx[260] 收盘 100；次一交易日 idx[261] 开盘直接 +10% 涨停
    openp.loc[idx[261], "000001"] = 110.0
    panel.loc[idx[261], "000001"] = 110.0
    amt = pd.DataFrame({"000001": np.full(n, 1e8)}, index=idx)
    cfg = replace(DEFAULT_CONFIG, exec_t1_open=True, limit_gate=True,
                  pool_size=1, min_bars=5, max_vol20=999, commission=0.0,
                  enable_stops=False, enable_take_profit=False,
                  enable_ma10_exit=False, lot_size=0, max_position_pct=1.0)
    _, info = engine(panel, amt, [str(idx[260].date())], cfg, None,
                     open_panel=openp)
    assert info["trades"] == 0
    assert info["limit_up_blocked"] >= 1


@pytest.mark.parametrize("engine", ENGINES, ids=ENGINE_IDS)
def test_t1_open_limit_down_at_open_blocks_sell(engine):
    """exec_t1_open 次日开盘跌停时卖单应受阻（保留下周期重试）。"""
    n = 300
    idx = pd.bdate_range("2024-01-02", periods=n)
    panel = pd.DataFrame({"A": np.full(n, 100.0), "B": np.full(n, 100.0)}, index=idx)
    openp = panel.shift(1).ffill().copy()
    amt = pd.DataFrame({"A": np.full(n, 1e8), "B": np.zeros(n)}, index=idx)
    # 成交额均值窗口取调仓日前 20 日（不含当日）：B 需在窗口内胜出才能在 idx270 选入
    amt.loc[idx[266]:, "A"] = 0.0
    amt.loc[idx[266]:, "B"] = 1e9
    # 第二次调仓（idx270 卖 A）的次日开盘 A 跌停
    openp.loc[idx[271], "A"] = 90.0
    panel.loc[idx[271], "A"] = 90.0
    cfg = replace(DEFAULT_CONFIG, exec_t1_open=True, limit_gate=True,
                  pool_size=1, min_bars=5, max_vol20=999, commission=0.0,
                  enable_stops=False, enable_take_profit=False,
                  enable_ma10_exit=False, lot_size=0, max_position_pct=1.0,
                  enable_entry_filter=False)
    _, info = engine(panel, amt,
                     [str(idx[260].date()), str(idx[270].date())],
                     cfg, None, open_panel=openp)
    assert info["limit_down_blocked"] >= 1


@pytest.mark.parametrize("engine", ENGINES, ids=ENGINE_IDS)
def test_t1_open_open_inside_band_allows_buy_even_if_close_locks(engine):
    """开盘在带内、收盘涨停：执行价是开盘，买单应成交（不以收盘价前视）。"""
    n = 300
    idx = pd.bdate_range("2024-01-02", periods=n)
    panel = pd.DataFrame({"000001": np.full(n, 100.0)}, index=idx)
    openp = panel.shift(1).ffill().copy()
    openp.loc[idx[261], "000001"] = 100.5
    panel.loc[idx[261], "000001"] = 110.0
    amt = pd.DataFrame({"000001": np.full(n, 1e8)}, index=idx)
    cfg = replace(DEFAULT_CONFIG, exec_t1_open=True, limit_gate=True,
                  pool_size=1, min_bars=5, max_vol20=999, commission=0.0,
                  enable_stops=False, enable_take_profit=False,
                  enable_ma10_exit=False, lot_size=0, max_position_pct=1.0)
    _, info = engine(panel, amt, [str(idx[260].date())], cfg, None,
                     open_panel=openp)
    assert info["trades"] == 1
    assert info["limit_up_blocked"] == 0


@pytest.mark.parametrize("engine", ENGINES, ids=ENGINE_IDS)
def test_t1_open_open_locked_blocks_buy_even_if_close_unlocks(engine):
    """开盘封涨停、盘中开板收在带内：开盘价买入仍不可成交。"""
    n = 300
    idx = pd.bdate_range("2024-01-02", periods=n)
    panel = pd.DataFrame({"000001": np.full(n, 100.0)}, index=idx)
    openp = panel.shift(1).ffill().copy()
    openp.loc[idx[261], "000001"] = 110.0
    panel.loc[idx[261], "000001"] = 101.0
    amt = pd.DataFrame({"000001": np.full(n, 1e8)}, index=idx)
    cfg = replace(DEFAULT_CONFIG, exec_t1_open=True, limit_gate=True,
                  pool_size=1, min_bars=5, max_vol20=999, commission=0.0,
                  enable_stops=False, enable_take_profit=False,
                  enable_ma10_exit=False, lot_size=0, max_position_pct=1.0)
    _, info = engine(panel, amt, [str(idx[260].date())], cfg, None,
                     open_panel=openp)
    assert info["trades"] == 0
    assert info["limit_up_blocked"] >= 1


def _sell_switch_case(open_at_271, close_at_271):
    n = 300
    idx = pd.bdate_range("2024-01-02", periods=n)
    panel = pd.DataFrame({"A": np.full(n, 100.0), "B": np.full(n, 100.0)}, index=idx)
    openp = panel.shift(1).ffill().copy()
    amt = pd.DataFrame({"A": np.full(n, 1e8), "B": np.zeros(n)}, index=idx)
    amt.loc[idx[266]:, "A"] = 0.0
    amt.loc[idx[266]:, "B"] = 1e9
    openp.loc[idx[271], "A"] = open_at_271
    panel.loc[idx[271], "A"] = close_at_271
    cfg = replace(DEFAULT_CONFIG, exec_t1_open=True, limit_gate=True,
                  pool_size=1, min_bars=5, max_vol20=999, commission=0.0,
                  enable_stops=False, enable_take_profit=False,
                  enable_ma10_exit=False, lot_size=0, max_position_pct=1.0,
                  enable_entry_filter=False)
    return panel, openp, amt, cfg, idx


@pytest.mark.parametrize("engine", ENGINES, ids=ENGINE_IDS)
def test_t1_open_open_inside_band_allows_sell_even_if_close_locks_down(engine):
    """卖单开盘在带内、收盘跌停：按执行价开盘成交，不因收盘价被挡。"""
    panel, openp, amt, cfg, idx = _sell_switch_case(99.0, 90.0)
    _, info = engine(panel, amt,
                     [str(idx[260].date()), str(idx[270].date())],
                     cfg, None, open_panel=openp)
    assert info["limit_down_blocked"] == 0


@pytest.mark.parametrize("engine", ENGINES, ids=ENGINE_IDS)
def test_t1_open_open_locked_down_blocks_sell_even_if_close_recovers(engine):
    """卖单开盘跌停、收盘回到带内：开盘价封跌停仍不可卖。"""
    panel, openp, amt, cfg, idx = _sell_switch_case(90.0, 100.0)
    _, info = engine(panel, amt,
                     [str(idx[260].date()), str(idx[270].date())],
                     cfg, None, open_panel=openp)
    assert info["limit_down_blocked"] >= 1


def _causal_panel(n=160):
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2024-01-02", periods=n)
    data = {}
    for j, code in enumerate(["A", "B", "C"]):
        rets = rng.normal(0.0005 * (j + 1), 0.01, n)
        data[code] = 100.0 * np.exp(np.cumsum(rets))
    return pd.DataFrame(data, index=idx)


def test_engine_decisions_do_not_use_future_rows():
    """Vibe factors/test_lookahead 对照：污染未来行不得改变历史决策与净值。"""
    panel = _causal_panel()
    openp = panel.shift(1).ffill()
    amt = pd.DataFrame(1e8, index=panel.index, columns=panel.columns)
    rebal = [str(panel.index[100].date()), str(panel.index[120].date())]
    cfg = replace(DEFAULT_CONFIG, pool_size=2, min_bars=20, max_vol20=999,
                  commission=0.001, enable_stops=False,
                  enable_take_profit=False, enable_ma10_exit=False,
                  lot_size=0, limit_gate=False)
    nav_full, _ = run_backtest(panel, amt, rebal, cfg, None)

    cutoff = 100
    panel2 = panel.copy()
    openp2 = openp.copy()
    amt2 = amt.copy()
    panel2.iloc[cutoff + 1:] *= 50.0
    openp2.iloc[cutoff + 1:] *= 50.0
    amt2.iloc[cutoff + 1:] *= 50.0
    nav_cut, _ = run_backtest(panel2, amt2, rebal, cfg, None)

    pd.testing.assert_series_equal(nav_full.iloc[:cutoff + 1],
                                   nav_cut.iloc[:cutoff + 1])
    sel_full = apply_filters(["A", "B", "C"], panel, cutoff, cfg)
    sel_cut = apply_filters(["A", "B", "C"], panel2, cutoff, cfg)
    assert sel_full == sel_cut


def test_t1_open_decisions_do_not_use_rows_after_execution_day():
    """exec_t1_open：信号日收盘/次日开盘成交，污染再下一日不得改变已实现收益。"""
    panel = _causal_panel()
    openp = panel.shift(1).ffill()
    amt = pd.DataFrame(1e8, index=panel.index, columns=panel.columns)
    rebal = [str(panel.index[100].date()), str(panel.index[120].date())]
    cfg = replace(DEFAULT_CONFIG, exec_t1_open=True, pool_size=2,
                  min_bars=20, max_vol20=999, commission=0.001,
                  enable_stops=False, enable_take_profit=False,
                  enable_ma10_exit=False, lot_size=0, limit_gate=False)
    nav_full, _ = run_backtest(panel, amt, rebal, cfg, None,
                               open_panel=openp)

    exec_day = 101
    panel2 = panel.copy()
    openp2 = openp.copy()
    amt2 = amt.copy()
    panel2.iloc[exec_day + 1:] *= 50.0
    openp2.iloc[exec_day + 1:] *= 50.0
    amt2.iloc[exec_day + 1:] *= 50.0
    nav_cut, _ = run_backtest(panel2, amt2, rebal, cfg, None,
                              open_panel=openp2)

    pd.testing.assert_series_equal(nav_full.iloc[:exec_day + 1],
                                   nav_cut.iloc[:exec_day + 1])
