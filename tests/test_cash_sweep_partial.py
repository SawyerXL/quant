"""cash_sweep 安全硬化测试：默认拒绝执行、单笔≤10万拆分、超额/清仓数量。"""
import pytest

from scripts import cash_sweep as cs

if not hasattr(cs, "_sell_qty"):
    pytest.skip("cash_sweep partial-sell patch not applied", allow_module_level=True)


def test_capital_cut_sells_only_excess_amount():
    # 目标 28万、持有 695,973（6,100 份 @114）→ 超额约 3,600 份（100 整数倍）
    assert cs._sell_qty(6100, 695973, 280000, 114, 0.3) == 3600


def test_sell_orders_split_under_100k_cap():
    qty = cs._sell_qty(6100, 695973, 280000, 114, 0.3)
    price = cs._ceil_tick(114 * 0.998)
    orders = cs._split_orders(qty, price)
    assert orders == [800, 800, 800, 800, 400]
    assert sum(orders) == qty
    assert all(q % 100 == 0 for q in orders)
    assert all(q * price <= cs.MAX_SINGLE_ORDER_VALUE for q in orders)


def test_high_tier_sells_all_across_orders():
    assert cs._sell_qty(6100, 695973, 0, 114, 0.6) == 6100
    price = cs._ceil_tick(114 * 0.998)
    orders = cs._split_orders(6100, price)
    assert sum(orders) == 6100
    assert all(q * price <= cs.MAX_SINGLE_ORDER_VALUE for q in orders)


def test_buy_orders_split_under_100k_cap():
    price = cs._ceil_tick(114 * 1.002)
    orders = cs._split_orders(1800, price)
    assert sum(orders) == 1800
    assert all(q % 100 == 0 for q in orders)
    assert all(q * price <= cs.MAX_SINGLE_ORDER_VALUE for q in orders)


def test_no_excess_does_nothing():
    assert cs._sell_qty(6100, 695973, 700000, 114, 0.3) == 0
    assert cs._split_orders(0, 114) == []


def test_bad_inputs_return_zero():
    assert cs._sell_qty(0, 0, 0, 0, 0.3) == 0
    assert cs._sell_qty(6100, 695973, 0, 0, 0.3) == 0
    assert cs._split_orders(100, 0) == []
    assert cs._split_orders(100, 114, 0) == []


def test_legacy_exec_disabled_by_default(monkeypatch):
    # 未给 --dry-run / --allow-legacy-exec 时不得导入客户端或下单
    def boom(*args, **kwargs):
        raise AssertionError("client must not be touched when legacy exec disabled")
    import execution.qmt_client as qc
    monkeypatch.setattr(qc, "get_client", boom)
    assert cs.main(False) == 2
