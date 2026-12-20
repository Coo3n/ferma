"""No physical device or network. A fake probe exercises the real background loop."""
import threading
import time

import pytest
from pydantic import ValidationError

from farm.lab_watch import LabWatch, WatchSettings
from farm.devices.registry import Registry, Device
from farm.api.lab_watch import Update


@pytest.fixture
def lab(tmp_path, monkeypatch):
    import importlib
    module = importlib.import_module("farm.devices.registry")
    monkeypatch.setattr(module, "LAB_FILE", tmp_path/"phones.json")
    reg = Registry()
    reg._devices = {name: Device(name, state="device", lab_only=name!="live",
                                 temperature=44, battery=17) for name in ("live","test","sleep","busy","off")}
    reg.get("sleep").rest = "paused"
    reg.get("busy").busy_job = "active"
    reg.get("off").state = "offline"
    calls = []

    def probe(serial):
        assert reg.get(serial).busy_action
        calls.append(serial)
        return {"adb_shell_root": len(calls)>1, "su_present": False, "status": "complete",
                "os":{"release":"14","security_patch":"2026-01-01"}, "private":"secret"}

    return LabWatch(tmp_path/"watch.json",reg,probe), calls


def test_only_isolated_and_available_phones_are_polled(lab):
    obj,calls = lab
    obj.tick()
    assert not calls and not obj.path.exists()
    obj.configure(WatchSettings(minutes=5),0)
    obj.tick()
    rows = obj.snapshot()["history"][0]["devices"]
    assert calls == ["test"] and "live" not in rows
    assert rows["test"]["issues"] == ["battery","temperature"]
    assert "secret" not in obj.path.read_text()
    assert [rows[s]["status"] for s in ("busy","off","sleep")] == ["busy","offline","paused"]
    obj.tick()
    assert len(calls)==1
    obj.configure(WatchSettings(minutes=15,low_charge=10,high_temp=45),1)
    obj.tick()
    assert obj.history[0]["devices"]["test"]["issues"]==["adb_shell_root"]
    for _ in range(10):
        obj.next_at=0
        obj.tick()
    restored=LabWatch(obj.path,obj.devices,obj.probe)
    assert len(restored.history)==8 and restored.settings.minutes==15
    restored.configure(WatchSettings(),restored.revision)
    restored.tick()
    assert len(calls)==12


@pytest.mark.parametrize("unstable", [True, False])
def test_connection_change_never_keeps_old_measurement(lab, monkeypatch, unstable):
    obj, calls = lab
    monkeypatch.setattr(obj.stopped, "wait", lambda seconds: False)

    def reload(serial):
        calls.append(serial)
        if unstable or len(calls) == 1:
            obj.devices.get(serial)._connection_token = str(len(calls))
            return {"adb_shell_root": True, "su_present": True}
        return {"adb_shell_root": False, "su_present": False}

    obj.probe = reload
    obj.configure(WatchSettings(minutes=60), 0)
    obj.tick()
    row = obj.history[0]["devices"]["test"]
    assert calls == ["test", "test"] and len(obj.history) == 1
    assert row["retry"]["reason"] == "reconnected"
    if unstable:
        assert row["status"] == "reconnected" and "report" not in row
        assert row["retry"]["outcome"] == "failed"
    else:
        assert row["status"] == "measured" and row["retry"]["outcome"] == "recovered"
        assert row["report"]["adb_shell_root"] is False and row["report"]["su_present"] is False
    assert not obj.devices.get("test").busy_action


def test_one_delay_for_fleet_one_result_per_phone_and_no_stale_drift(lab, monkeypatch):
    obj, _ = lab
    obj.configure(WatchSettings(minutes=5), 0)
    obj.tick()
    obj.next_at = 0
    obj.devices.get("busy").busy_job = None
    obj.devices.get("sleep").rest = ""
    calls = {"test": 0, "busy": 0, "sleep": 0}
    delays = []

    def wait(seconds):
        delays.append(seconds)
        assert not any(d.busy_action for d in obj.devices.all())
        return False

    def probe(serial):
        calls[serial] += 1
        if serial == "test" and calls[serial] == 1:
            return {"adb_shell_root": True, "status": "partial"}
        if serial == "busy":
            raise TimeoutError("private output")
        return {"adb_shell_root": False, "su_present": False}

    obj.probe = probe
    monkeypatch.setattr(obj.stopped, "wait", wait)
    obj.tick()
    assert calls == {"test": 2, "busy": 2, "sleep": 1}
    assert len(delays) == 1 and delays[0] > 0
    assert len(obj.history) == 2 and "private output" not in obj.path.read_text()
    rows = LabWatch(obj.path, obj.devices, probe).history[0]["devices"]
    assert rows["test"]["retry"] == {"reason": "partial", "outcome": "recovered"}
    assert "adb_shell_root" not in rows["test"]["issues"]
    assert "confirmed" not in rows["test"]
    assert rows["busy"] == {"status": "error", "retry": {"reason": "error", "outcome": "failed"}}
    assert "retry" not in rows["sleep"]


@pytest.mark.parametrize("change", ["busy", "offline", "paused", "unisolated", "invalid", "stop", "configure"])
def test_retry_rechecks_ownership_mode_and_cancellation(lab, monkeypatch, change):
    obj, calls = lab
    obj.configure(WatchSettings(minutes=5), 0)
    d = obj.devices.get("test")

    def wait(seconds):
        assert not d.busy_action
        if change == "busy":
            d.busy_job = "active"
        elif change == "offline":
            d.state = "offline"
        elif change == "paused":
            d.rest = "paused"
        elif change == "unisolated":
            d.lab_only = False
        elif change == "invalid":
            d.lab_state_error = True
        elif change == "stop":
            obj.stop()
        else:
            obj.configure(WatchSettings(), 1)
        return obj.stopped.is_set()

    def probe(serial):
        calls.append(serial)
        return {"adb_shell_root": True}

    obj.probe = probe
    monkeypatch.setattr(obj.stopped, "wait", wait)
    obj.tick()
    assert calls == ["test"] and not d.busy_action and not obj.running and not obj.error
    if change in {"stop", "configure"}:
        assert not obj.history
    elif change in {"unisolated", "invalid"}:
        assert "test" not in obj.history[0]["devices"]
    else:
        row = obj.history[0]["devices"]["test"]
        assert row["status"] == change and "report" not in row
        assert row["retry"] == {"reason": "partial", "outcome": "skipped"}


def test_cannot_mix_configurations_or_dispatch_twice(lab):
    obj,_=lab
    entered=threading.Event()
    release=threading.Event()
    calls=[]
    def slow(s):
        calls.append(s)
        entered.set()
        release.wait(5)
        return {"adb_shell_root":True}
    obj.probe=slow
    obj.start()
    try:
        obj.configure(WatchSettings(minutes=5),0)
        assert entered.wait(3)
        obj.tick()
        with pytest.raises(ValueError):
            obj.configure(WatchSettings(minutes=15),0)
        obj.configure(WatchSettings(),1)
        release.set()
    finally:
        release.set()
        obj.stop()
    assert not obj.running and not obj.thread.is_alive()
    assert calls==["test"] and obj.history==[]


def test_watch_background_cycle_and_faults(lab):
    obj,calls=lab
    obj.configure(WatchSettings(minutes=5),0)
    obj.start()
    try:
        deadline=time.monotonic()+3
        while not obj.history and time.monotonic()<deadline:
            time.sleep(.02)
        assert calls==["test"] and obj.history
    finally:
        obj.stop()
    obj.path.write_text("invalid")
    restored=LabWatch(obj.path,obj.devices,obj.probe)
    assert restored.error and not restored.settings.minutes
    restored.tick()
    assert calls==["test"]


@pytest.mark.parametrize("opts",[{"minutes":1},{"low_charge":False},{"high_temp":100},{"extra":"value"}])
def test_watch_settings_validation(opts):
    with pytest.raises(ValidationError):
        Update.model_validate({"settings":opts,"revision":0})



def test_monitoring_uses_one_read_only_probe_and_rejects_bad_fields(monkeypatch):
    from farm import device_capabilities as cap
    calls=[]
    def shell(serial, script, timeout):
        calls.append(script)
        return ("__farm_cap_uid__\n0\n__farm_cap_su__\n1\n"
                "__farm_cap_boot_count__\n8\n__farm_cap_uptime__\n210.44\n"
                "__farm_cap_oom_kill__\noom_kill 4\n")
    monkeypatch.setattr(cap.adb, "shell", shell)
    observed=cap.collect_lab("test-device")
    assert len(calls)==1 and "test-device" not in calls[0]
    assert "/proc/vmstat" in calls[0] and "su -" not in calls[0]
    assert observed["runtime"]==dict(boot_count=8, uptime_s=210, oom_kill=4)
    assert observed["root_granted"] is None
    assert "runtime" not in cap.collect("test-device") and "/proc/vmstat" not in calls[-1]
    monkeypatch.setattr(cap.adb, "shell", lambda *a, **k: shell(*a, **k) +
                        "__farm_cap_oom_kill__\noom_kill 45\n"
                        "__farm_cap_boot_count__\nsecret\n__farm_cap_uptime__\n-20\n")
    assert all(v is None for v in cap.collect_lab("test-device")["runtime"].values())


def test_timeline_does_not_count_oom_across_a_boot_or_unknown_reading(lab,monkeypatch):
    monkeypatch.setattr("farm.config.RAM_ALERT_FREE_PCT",8)
    obj,_=lab
    obj.configure(WatchSettings(minutes=5),0)
    d=obj.devices.get("test")
    d.ram_free=8
    def read(boot, uptime, oom):
        obj.next_at=0
        obj.probe=lambda serial: {"adb_shell_root":False,"su_present":False,
            "runtime":dict(boot_count=boot,uptime_s=uptime,oom_kill=oom,secret="private")}
        obj.tick()
        return obj.history[0]["devices"]["test"]
    assert "oom" not in read(4,100,2)["issues"]
    recent=read(4,110,4)
    assert "oom" in recent["issues"] and recent["oom_delta"]==2
    assert recent["confirmed"]==["ram_pressure"]
    restart=read(5,150,30)
    assert "reboot" in restart["issues"] and "oom" not in restart["issues"]
    reset=read(5,4,50)
    assert "boot_reset" in reset["issues"] and "oom" not in reset["issues"]
    assert "oom" not in read(None,5,55)["issues"]
    assert "oom" not in read(5,6,56)["issues"]
    assert "oom" not in read(5,7,0)["issues"]
    assert "private" not in obj.path.read_text()


def test_root_drift_unknown_gap_disconnect_and_confirmation(lab,monkeypatch):
    obj,_=lab
    monkeypatch.setattr(obj.stopped,"wait",lambda seconds:False)
    obj.configure(WatchSettings(minutes=5,low_charge=10,high_temp=45),0)
    def read(root,su):
        obj.next_at=0
        obj.probe=lambda serial: {"adb_shell_root":root,"su_present":su}
        obj.tick()
        return obj.history[0]["devices"]["test"]
    assert not read(False,False)["issues"]
    assert not read(None,None)["issues"]
    assert read(True,True)["issues"]==["adb_shell_root","su_present"]
    obj.devices.get("test").state="offline"
    assert read(True,True)["issues"]==["offline"]
    assert read(True,True)["confirmed"]==["offline"]
    obj.devices.get("test").state="device"
    back=read(True,True)
    assert back["issues"]==["back_online"]
    assert back["confirmed"]==["adb_shell_root","su_present"]
    assert not read(True,True).get("confirmed")


@pytest.mark.parametrize("before,after,expected", [
    (True, True, "unchanged"), (False, False, "unchanged"),
    (True, False, "changed"), (False, True, "changed"), (None, True, None)
])
def test_access_across_boot(lab, before, after, expected):
    obj, _ = lab
    def read(_):
        return {"adb_shell_root": before, "su_present": True, "boot": {"bootloader_locked": True},
                "runtime": {"boot_count": 1}}
    obj.probe = read
    obj.configure(WatchSettings(minutes=5), 0)
    obj.tick()
    before = after
    obj.probe = lambda _: {**read(_), "boot": {"bootloader_locked": False}, "runtime": {"boot_count": 2}}
    obj.next_at = 0
    obj.tick()
    row = obj.history[0]["devices"]["test"]
    assert row.get("adb_after_reboot") == expected
    assert "bootloader_locked" in row["issues"]


@pytest.mark.parametrize("case,expected", [
    ("live", 404), ("pending", "pending"), ("offline", "offline"),
    ("fresh", "adb_unprivileged"), ("expired", "stale"), ("disabled", "stale"),
    ("unknown", "unknown"), ("root", "adb_root")
])
def test_read_only_access_status(lab, monkeypatch, case, expected):
    from farm.api import lab_watch as api
    from fastapi import HTTPException
    obj, calls = lab
    monkeypatch.setattr(api, "watch", obj)
    if case == "live":
        with pytest.raises(HTTPException) as exc:
            api.root_status("live")
        assert exc.value.status_code == expected
        return
    if case != "pending":
        obj.configure(WatchSettings(minutes=5), 0)
        obj.tick()
        row = obj.history[0]["devices"]["test"]
        if case == "expired":
            row["at"] -= 500
        if case == "disabled":
            obj.configure(WatchSettings(), 1)
        if case in ("unknown", "root"):
            row["report"].update(su_present=True, adb_shell_root=True if case == "root" else None)
    count = len(calls)
    result = api.root_status("off" if case == "offline" else "test")
    assert result["status"] == expected
    assert result["application_root"] == "unknown" and len(calls) == count
