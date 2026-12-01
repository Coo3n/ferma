"""A working UI service must survive an unsupported device-info RPC."""
import sys
from types import SimpleNamespace

import pytest

from farm.control import diagnostics
from farm.devices import pool


@pytest.fixture(autouse=True)
def isolated_pool(monkeypatch):
    for name in ("_clients", "_locks", "_failed_until"):
        monkeypatch.setattr(pool, name, {})
    monkeypatch.setattr(diagnostics, "_dead_until", {})


def test_hierarchy_uses_live_service_when_device_info_is_unsupported(monkeypatch):
    xml = '<hierarchy><node text="Settings" package="com.android.settings" /></hierarchy>'

    class LiveService:
        @property
        def info(self):
            raise RuntimeError("ApplicationSharedMemory not initialized")

        def dump_hierarchy(self):
            return xml

    device = LiveService()
    connects = []

    def connect(serial):
        connects.append(serial)
        return device  # u2.connect has already waited for the server's pong.

    monkeypatch.setitem(sys.modules, "uiautomator2", SimpleNamespace(connect=connect))
    monkeypatch.setattr(diagnostics.adb, "shell", lambda *a, **k: pytest.fail("discarded working UI service"))
    assert diagnostics.dump_hierarchy("android17") == xml
    assert diagnostics.dump_hierarchy("android17") == xml
    assert connects == ["android17"]
    assert pool.is_connected("android17")
    assert "android17" not in pool._failed_until


def test_failed_connection_still_backs_off_and_force_can_recover(monkeypatch):
    attempts = []
    live = object()

    def connect(serial):
        attempts.append(serial)
        if len(attempts) == 1:
            raise ConnectionError("server not ready")
        return live

    monkeypatch.setitem(sys.modules, "uiautomator2", SimpleNamespace(connect=connect))
    assert pool.get("offline") is None
    assert pool.get("offline") is None
    assert attempts == ["offline"]
    assert not pool.is_connected("offline")
    assert pool.get("offline", force=True) is live
    assert "offline" not in pool._failed_until
