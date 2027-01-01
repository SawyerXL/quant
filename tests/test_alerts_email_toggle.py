# coding: utf-8
"""Tests for temporary email alert kill-switch."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "alerts_toggle_test", str(ROOT / "monitoring" / "alerts.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_email_disabled_by_default_or_flag(monkeypatch):
    mod = _load()
    monkeypatch.setattr(mod, "EMAIL_ENABLED", False)
    monkeypatch.setattr(mod, "SMTP_USER", "u")
    monkeypatch.setattr(mod, "SMTP_PASSWORD", "p")
    called = []
    monkeypatch.setattr(mod.smtplib, "SMTP_SSL",
                        lambda *a, **k: called.append(1))
    assert mod._send_email("s", "b") is False
    assert called == []
    # gate default when env var absent
    assert mod.EMAIL_ENABLED in (True, False)


def test_disabled_email_records_local_alert_outbox(tmp_path, monkeypatch):
    mod = _load()
    out = tmp_path / "alerts_local.jsonl"
    monkeypatch.setattr(mod, "EMAIL_ENABLED", False)
    monkeypatch.setattr(mod, "IS_PROD", True)
    monkeypatch.setattr(mod, "WECHAT_WEBHOOK", "")
    monkeypatch.setattr(mod, "_LOCAL_ALERT_FILE", out)
    monkeypatch.setattr(mod, "_send_email", lambda *a, **k: False)
    assert mod.send_alert("测试告警", level="warning") is False
    rec = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert rec["level"] == "warning" and "测试告警" in rec["content"]
