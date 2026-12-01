"""Connection diagnostics distinguish an empty scan from ADB failure; no hardware."""
import subprocess

import pytest

from farm import adb
from farm.api import system


def test_connection_scan_reports_confirmed_empty_with_bounded_read_only_command(monkeypatch):
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, b"List of devices attached\n\n", b"")

    monkeypatch.setattr(adb.subprocess, "run", run)
    result = system.connection_status()
    assert result == {"checked_at": result["checked_at"], "scan_ok": True,
                      "error_code": None, "message": "", "devices": []}
    assert result["checked_at"] > 0
    assert calls == [([adb.ADB, "devices", "-l"], {"capture_output": True, "timeout": 5})]


def test_connection_scan_preserves_device_and_authorization_states(monkeypatch):
    output = (b"List of devices attached\n"
              b"phone-a unauthorized usb:123 transport_id:1\n"
              b"phone-b device product:p model:Pixel_8 device:p transport_id:2\n"
              b"10.0.0.8:5555 offline transport_id:3\n")
    monkeypatch.setattr(adb.subprocess, "run", lambda argv, **kw:
                        subprocess.CompletedProcess(argv, 0, output, b""))
    result = system.connection_status()
    assert result["scan_ok"] is True
    assert result["devices"] == [
        {"serial": "phone-a", "state": "unauthorized", "model": "phone-a"},
        {"serial": "phone-b", "state": "device", "model": "Pixel 8"},
        {"serial": "10.0.0.8:5555", "state": "offline", "model": "10.0.0.8:5555"},
    ]


@pytest.mark.parametrize("failure,code", [
    ("missing", "adb_not_found"), ("timeout", "adb_timeout"),
    ("exit", "adb_error"), ("permission", "adb_error"),
])
def test_connection_scan_failure_is_not_empty_success_and_legacy_list_remains_safe(monkeypatch, failure, code):
    def run(argv, **kwargs):
        if failure == "missing":
            raise FileNotFoundError("missing binary")
        if failure == "timeout":
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        if failure == "permission":
            raise PermissionError("not executable")
        return subprocess.CompletedProcess(argv, 1, b"", b"cannot contact adb server")

    monkeypatch.setattr(adb.subprocess, "run", run)
    result = system.connection_status()
    assert result["scan_ok"] is False
    assert result["error_code"] == code
    assert result["message"]
    assert result["devices"] == []
    if failure != "permission":
        assert adb.list_devices() == [], "legacy callers still receive an empty list on AdbError"
