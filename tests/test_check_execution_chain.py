from scripts.check_execution_chain import evaluate


TODAY = "20261027"


def _sig(**kw):
    d = {"signal_date": "2026-10-27", "buy": [], "sell": [], "rebalance": False}
    d.update(kw)
    return d


def test_non_rebalance_day_no_result_required():
    issues, warnings, notes = evaluate(
        TODAY, {"a": _sig(), "cb": _sig()}, {})
    assert issues == []
    assert warnings == []
    assert len(notes) == 2


def test_cb_rebalance_without_result_is_issue():
    issues, _, _ = evaluate(
        TODAY, {"a": _sig(), "cb": _sig(rebalance=True, buy=["123107"])}, {})
    assert any("cb" in x and "execution_result" in x for x in issues)


def test_cb_result_present_is_ok():
    res = {"signal_date": "20261027", "fill_rate_pct": 100,
           "blocked": [], "skipped_rejected": []}
    issues, warnings, _ = evaluate(
        TODAY, {"a": _sig(), "cb": _sig(rebalance=True, buy=["123107"])},
        {"cb": res})
    assert issues == []
    assert warnings == []


def test_stock_buy_without_result_is_issue():
    issues, _, _ = evaluate(
        TODAY, {"a": _sig(buy=["600030"]), "cb": _sig()}, {})
    assert any(x.startswith("a:") and "execution_result" in x for x in issues)


def test_stale_signal_is_issue():
    issues, _, _ = evaluate(
        TODAY, {"a": _sig(signal_date="2026-10-26"), "cb": _sig()}, {})
    assert any("signal_date=20261026" in x for x in issues)


def test_partial_fill_is_warning():
    res = {"signal_date": "20261027", "fill_rate_pct": 80,
           "blocked": [], "skipped_rejected": []}
    issues, warnings, _ = evaluate(
        TODAY, {"a": _sig(), "cb": _sig(rebalance=True, buy=["123107"])},
        {"cb": res})
    assert issues == []
    assert any("fill_rate=80" in x for x in warnings)


def test_stock_date_mismatch_is_issue():
    issues, _, _ = evaluate(
        TODAY, {"a": {"signal_date": "MISMATCH", "buy": ["x"], "sell": []},
                "cb": _sig()}, {})
    assert issues


def test_trading_day_calendar_skip(tmp_path):
    import pandas as pd
    from scripts.check_execution_chain import is_trading_day
    p = tmp_path / "cal.parquet"
    pd.DataFrame({"trade_date": ["2026-12-31", "2027-01-04"]}).to_parquet(p)
    assert is_trading_day("20261231", p) is True
    assert is_trading_day("2027-01-04", p) is True
    assert is_trading_day("20270101", p) is False


def test_non_trading_day_main_writes_clean_skip(tmp_path, monkeypatch):
    import json
    import scripts.check_execution_chain as cec
    monkeypatch.setattr(cec, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(cec, "is_trading_day", lambda day: False)
    assert cec.main(["--date", "20270101"]) == 0
    st = json.loads((tmp_path / "state.json").read_text())
    assert st["skipped"] == "non_trading_day"
    assert st["issues"] == [] and st["warnings"] == []
