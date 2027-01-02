"""2027-01-02 holiday guards for preopen gap nowcast and built-in QMT health probe."""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import gap_nowcast as gn
import qmt_health_alert as qh


def test_gap_nowcast_trading_day_guard_reads_calendar():
    assert gn._is_trading_day("2027-01-01") is False
    assert gn._is_trading_day("2027-01-04") is True


def test_gap_nowcast_skips_non_trading_day(monkeypatch):
    monkeypatch.setattr(gn, "_is_trading_day", lambda day: False)
    called = []
    monkeypatch.setattr(gn, "build_nowcast", lambda day: called.append(day) or {})
    monkeypatch.setattr(sys, "argv", [
        "gap_nowcast.py", "--date", "2027-01-01", "--apply"])
    assert gn.main() == 0
    assert called == []


def _snap(ts: str) -> str:
    return ('x QMT_SNAPSHOT {"ts":"%s","account":{},"positions":'
            '{"600000":[100,100,10,1000,10]},"orders":[]}\n' % ts)


def test_health_probe_fresh_snapshot_passes(monkeypatch):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    monkeypatch.setattr(qh, "_fetch_log", lambda args: _snap(ts))
    state, detail = qh.probe(max_age_min=5)
    assert state is True
    assert ts in detail and "positions=1" in detail


def test_health_probe_stale_snapshot_fails_and_alerts(monkeypatch):
    ts = (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    monkeypatch.setattr(qh, "_fetch_log", lambda args: _snap(ts))
    state, detail = qh.probe(max_age_min=5)
    assert state is False
    assert "stale" in detail
    alerts = []
    monkeypatch.setattr(qh, "send_alert", lambda msg, **kw: alerts.append(msg))
    monkeypatch.setattr(qh, "probe", lambda: (state, detail))
    qh.main()
    assert len(alerts) == 1 and "内置快照模型无新鲜输出" in alerts[0]


def test_health_probe_ssh_failure_returns_unreachable(monkeypatch):
    def boom(args):
        raise RuntimeError("ssh failed")
    monkeypatch.setattr(qh, "_fetch_log", boom)
    state, detail = qh.probe()
    assert state is None
    assert "ssh" in detail.lower()
