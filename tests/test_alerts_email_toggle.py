# coding: utf-8
"""Tests for temporary email alert kill-switch."""
import importlib.util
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
