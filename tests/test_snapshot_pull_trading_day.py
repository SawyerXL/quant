import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_snapshot_parser_only_archives_trading_days():
    spec = importlib.util.spec_from_file_location(
        "snap_parser_test", str(ROOT / "scripts" / "qmt_snapshot_from_log.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod._is_trading_day("20261231") is True
    assert mod._is_trading_day("20270102") is False
