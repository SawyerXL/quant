"""研究登记闸门：缺项、same_bar、MDE/OOS/多重检验硬校验。"""
from scripts.research_gate import validate_registration

GOOD = {
    "hypothesis_id": "C9999",
    "title": "test",
    "mechanism": "institutional reason",
    "institutional_root": "institutional_arbitrage",
    "data_sources": ["local parquet"],
    "universe": "CSI800 PIT",
    "signal_time": "T_close",
    "entry_time": "T+1_open",
    "horizon": "5d",
    "cost_assumption": "20bp",
    "mde": "1.2pp",
    "criteria": ["alpha>=MDE"],
    "oos_plan": "one-shot",
    "multiple_testing_n": 70,
    "kill_criteria": ["fail OOS"],
    "status": "draft",
}


def test_good_passes():
    assert validate_registration(GOOD) == []


def test_missing_field_fails():
    d = dict(GOOD)
    d.pop("mde")
    assert any("mde" in x for x in validate_registration(d))


def test_same_bar_rejected():
    d = {**GOOD, "entry_time": "same_bar"}
    assert any("same_bar" in x for x in validate_registration(d))


def test_other_root_needs_why():
    d = {**GOOD, "institutional_root": "other"}
    assert any("mechanism_why" in x for x in validate_registration(d))


def test_bad_n():
    d = {**GOOD, "multiple_testing_n": 0}
    assert any("multiple_testing_n" in x for x in validate_registration(d))


def test_empty_criteria():
    d = {**GOOD, "criteria": []}
    assert any("criteria" in x for x in validate_registration(d))


def test_optional_statistical_gates_floors():
    ok = {**GOOD, "statistical_gates": {
        "dsr_min": 0.95, "walk_forward_positive_min": 0.70,
        "min_trades": 30, "parameter_plateau": True}}
    assert validate_registration(ok) == []
    bad = {**GOOD, "statistical_gates": {
        "dsr_min": 0.90, "walk_forward_positive_min": 0.50,
        "min_trades": 10, "parameter_plateau": False}}
    errs = validate_registration(bad)
    assert any("dsr_min" in e for e in errs)
    assert any("walk_forward" in e for e in errs)
    assert any("min_trades" in e for e in errs)
    assert any("parameter_plateau" in e for e in errs)
    assert any("statistical_gates" in e for e in validate_registration(
        {**GOOD, "statistical_gates": "bad"}))
