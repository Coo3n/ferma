"""Administrative isolation by ADB serial. Fake discovery and storage only."""
from datetime import timedelta
import importlib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from farm import adb, scenarios
from farm.api import devices, device_capabilities
from farm.devices import runner
from test_schedule import make, S, MON

R = importlib.import_module("farm.devices.registry")


@pytest.fixture
def discover(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "LAB_FILE", tmp_path / "lab_phones.json")
    monkeypatch.setattr(R.net, "all", lambda: [SimpleNamespace(address="board:1234", label="test")])
    monkeypatch.setattr(adb, "list_devices", lambda: [adb.AdbDevice(serial="p1", state="device")])
    monkeypatch.setattr(R.Registry, "_read_health", lambda self, device: None)
    monkeypatch.setattr(R.pool, "drop", lambda serial: None)

    def start():
        reg = R.Registry()
        for module in (devices, runner, scenarios, device_capabilities):
            monkeypatch.setattr(module, "registry", reg)
        reg.refresh_once()
        return reg
    return start


def test_isolation_survives_restart_for_usb_and_offline_board(discover, monkeypatch):
    from farm import accounts
    monkeypatch.setattr(accounts, "summary_for", lambda serial: {})
    reg = discover()
    assert reg.get("p1").available
    for serial in ("p1", "board:1234"):
        assert devices.set_lab(serial, True) == {"lab_only": True}
    reg = discover()
    assert reg.online_serials() == []
    data = devices.list_devices()
    assert len(data) == 2 and all(d["lab_only"] and not d["available"] for d in data)
    assert reg.forget("p1")
    reg.refresh_once()
    reg.set_enabled("p1", True)
    assert not reg.acquire("p1", "other")
    assert devices.set_lab("p1", False) == {"lab_only": False}
    reg = discover()
    assert reg.acquire("p1", "other")
    assert reg.get("board:1234").lab_only


def test_job_and_manual_action_ownership(discover):
    reg = discover()
    with pytest.raises(HTTPException) as unknown:
        devices.set_lab("absent", True)
    assert unknown.value.status_code == 404
    assert reg.acquire("p1", "job")
    with pytest.raises(HTTPException) as busy:
        devices.set_lab("p1", True)
    assert busy.value.status_code == 409
    reg.release("p1", "job")
    devices.set_lab("p1", True)
    with reg.idle_action("p1"):
        with pytest.raises(HTTPException) as busy:
            devices.set_lab("p1", False)
        assert busy.value.status_code == 409
    assert reg.get("p1").lab_only


def test_runner_and_preflight_refuse_but_diagnostics_remain(discover, monkeypatch):
    reg = discover()
    devices.set_lab("p1", True)
    result = scenarios.preflight(SimpleNamespace(needs_accounts=[]), ["p1"])
    assert result["devices"]["p1"]["status"] == "disabled"
    assert result["devices"]["p1"]["reason_code"] == "lab_only"
    job = runner.Job("job", "key", "name", "p1", "test", {})
    runner._execute(job)
    assert job.status == runner.FAILED and job.error == reg.get("p1").lab_block_reason
    assert job.started_at is None
    monkeypatch.setattr(device_capabilities.report, "collect", lambda serial: {"checked": True})
    monkeypatch.setattr(device_capabilities, "_save", lambda *args: {})
    assert device_capabilities.capabilities("p1")["checked"]
    monkeypatch.setattr(devices.recording_check, "read", lambda serial: {"success": True})
    assert devices.check_recording("p1")["success"]


@pytest.mark.parametrize("delay", [5, S.LATE_S + 1])
def test_schedule_skips_lab_without_catch_up_after_release(discover, tmp_path, delay):
    reg = discover()
    devices.set_lab("p1", True)
    scheduler, schedule, clock, _, submitter = make(tmp_path, [reg.get("p1")])
    clock.now = S.plan_times(schedule, MON, "p1")[0] + timedelta(seconds=delay)
    assert scheduler.tick() == 0
    slot = scheduler.plan(schedule["id"], MON)["phones"][0]["slots"][0]
    assert slot["status"] == S.SKIPPED
    devices.set_lab("p1", False)
    clock.now += timedelta(seconds=S.RETRY_S + 1)
    assert scheduler.tick() == 0 and not submitter.calls


def test_write_failure_does_not_remove_isolation(discover, monkeypatch):
    reg = discover()
    devices.set_lab("p1", True)
    def failed(*args):
        raise OSError()
    with monkeypatch.context() as m:
        m.setattr(R.os, "replace", failed)
        with pytest.raises(HTTPException) as err:
            devices.set_lab("p1", False)
    assert err.value.status_code == 503
    assert reg.get("p1").lab_only and discover().get("p1").lab_only


@pytest.mark.parametrize("invalid", ["[", "{}", "[null]"])
def test_corrupt_storage_fails_closed(discover, invalid):
    R.LAB_FILE.write_text(invalid, encoding="utf-8")
    reg = discover()
    assert reg.get("p1").lab_state_error
    assert not reg.acquire("p1", "job")
    with pytest.raises(HTTPException) as error:
        devices.set_lab("p1", False)
    assert error.value.status_code == 503
    assert R.LAB_FILE.read_text(encoding="utf-8") == invalid


def test_http_requires_explicit_boolean(discover):
    import asyncio
    import json
    from fastapi import FastAPI

    reg = discover()
    app = FastAPI()
    app.include_router(devices.router)

    async def request(value):
        messages = []
        scope = {"type": "http", "path": "/api/devices/p1/lab", "method": "POST",
                 "scheme": "http", "http_version": "1.1", "query_string": b"",
                 "headers": [(b"content-type", b"application/json")]}

        async def receive():
            return {"type": "http.request", "body": json.dumps({"enabled": value}).encode()}

        async def send(message):
            messages.append(message)

        await app(scope, receive, send)
        return messages[0]["status"], json.loads(messages[-1]["body"])

    assert asyncio.run(request(True)) == (200, {"lab_only": True})
    for invalid in ("false", 0, None):
        assert asyncio.run(request(invalid))[0] == 422
        assert reg.get("p1").lab_only
    assert asyncio.run(request(False)) == (200, {"lab_only": False})

def test_catalog_is_read_only_scoped_and_exclusive(discover, monkeypatch):
    reg = discover()
    calls = []

    def inspect(serial, args, timeout):
        assert serial == "p1" and reg.get(serial).busy_action
        assert args.count("pm list packages") == 1 and timeout <= 5
        assert all("package:" + package in args for package in devices._LAB_TOOLS)
        calls.append(args)
        return ("package:org.mlm.batstats\npackage:org.mlm.batstats.other\n"
                "package:org.fossify.gallery\npackage:com.island.recorder\nDONE\n")

    monkeypatch.setattr(adb, "shell", inspect)
    with pytest.raises(HTTPException) as denied:
        devices.lab_tools("p1")
    assert denied.value.status_code == 409 and not calls
    devices.set_lab("p1", True)
    assert devices.lab_tools("p1") == {"packages": [
        "com.island.recorder", "org.fossify.gallery", "org.mlm.batstats"]}
    assert len(calls) == 1
    monkeypatch.setattr(adb, "shell", lambda *a, **k: "DONE\n")
    assert devices.lab_tools("p1") == {"packages": []}
    for response in ("", "package:org.mlm.batstats\n", "ERROR\nDONE\n"):
        monkeypatch.setattr(adb, "shell", lambda *a, **k: response)
        with pytest.raises(HTTPException) as error:
            devices.lab_tools("p1")
        assert error.value.status_code == 503
        assert not reg.get("p1").busy_action


def test_catalog_filter_keeps_unrelated_ids_on_phone():
    import shutil
    import subprocess
    if not shutil.which("sh"):
        pytest.skip("local shell simulation requires sh")
    stub = "pm(){ echo package:secret; echo package:org.mlm.batstats; echo package:org.mlm.batstats.dup; }\n"
    assert subprocess.check_output(["sh", "-c", stub + devices._LAB_QUERY], text=True) == (
        "package:org.mlm.batstats\nDONE\n")
    failed = "pm(){ return 1; }\n"
    assert not subprocess.check_output(["sh", "-c", failed + devices._LAB_QUERY], text=True)


def test_mixed_batch_and_trial_declined_before_queue_or_claim(discover):
    discover()
    devices.set_lab("p1", True)
    service = runner.Runner()
    jobs = [runner.Job(serial, "key", "name", serial, "test", {}) for serial in ("board:1234", "p1")]
    with pytest.raises(ValueError, match="лаборатории"):
        service.submit_rows(jobs, lambda: pytest.fail("claim must not be reserved"))
    with pytest.raises(ValueError, match="лаборатории"):
        service.submit_trial("test", ["board:1234", "p1"])
    assert not service.jobs and not service.trials and not service._queues
