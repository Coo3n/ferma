"""SIMULATED emulator. Real registry, SQLite and workers, no device access."""
import importlib
import json
import sqlite3
import subprocess
import threading
import time
from uuid import uuid4

import pytest

from farm import accounts, config

S = "emulator-5554"


class Emulator:
    def __init__(self):
        self.calls = []
        self.name = "Test_1"
        self.uid = 2000
        self.props = {"ro.build.fingerprint": "aosp/test:15", "ro.build.id": "A1",
                      "ro.debuggable": "1", "ro.build.type": "userdebug"}
        self.boot = str(uuid4())
        self.points = {}
        self.hook = lambda args: None

    def __call__(self, argv, timeout):
        assert argv[1] == "-s" and 0 < timeout <= 90
        args = argv[3:]
        self.calls.append(args)
        out = self.hook(args)
        if out is None:
            if args == ["shell", "id", "-u"]:
                out = str(self.uid)
            elif args[:2] == ["shell", "getprop"]:
                out = self.props[args[2]]
            elif args == ["shell", "cat", "/proc/sys/kernel/random/boot_id"]:
                out = self.boot
            elif args == ["emu", "avd", "name"]:
                out = self.name + "\nOK\n"
            elif args == ["emu", "avd", "snapshot", "list"]:
                out = "".join("1 " + p + " 1M\n" for p in self.points) + "OK\n"
            elif args[:4] == ["emu", "avd", "snapshot", "save"]:
                assert args[4] not in self.points
                self.points[args[4]] = self.uid
                out = "OK\n"
            elif args[:4] == ["emu", "avd", "snapshot", "load"]:
                self.uid = self.points[args[4]]
                out = "OK\n"
            elif args in (["root"], ["unroot"]):
                self.uid = 0 if args == ["root"] else 2000
                out = "restarting adbd"
            elif args == ["wait-for-device"]:
                out = ""
            else:
                pytest.fail(str(args))
        return subprocess.CompletedProcess(argv, 0, out, "x" * 20000)

    @property
    def writes(self):
        return [a[3] if a[0] == "emu" else a[0] for a in self.calls
                if "save" in a or "load" in a or a[0] in ("root", "unroot", "reboot")]


@pytest.fixture
def lab(tmp_path, monkeypatch):
    from farm.root_lab.service import Service
    mod = importlib.import_module("farm.devices.registry")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(mod, "LAB_FILE", tmp_path / "lab.json")
    monkeypatch.setattr(accounts, "ACCOUNTS_FILE", tmp_path / "accounts.json")
    registry = mod.Registry()
    for serial in (S, "emulator-5556", "phone"):
        registry._devices[serial] = mod.Device(serial=serial, state="device", lab_only=True,
                                               temperature=27, ram_free=73, power_observed_at=time.time())
    fake = Emulator()
    service = Service(registry, execute=fake, enable_root=True)
    try:
        yield service, fake
    finally:
        service.close()


def request(**kwargs):
    from farm.root_lab.models import RootRequest
    return RootRequest(request_id=str(uuid4()), **kwargs)


def run(lab, action="verify", body=None, serial=S):
    return lab[0].submit(serial, action, body or request()).result(timeout=5)


def confirmed(lab, action, **kwargs):
    p = run(lab, action, request(**kwargs))
    assert p["state"] == "preview", p
    return request(confirm=True, dry_run=False, identity_digest=p["identity_digest"],
                   preview_id=p["preview_id"], **kwargs)


def write(lab, action, **kwargs):
    return run(lab, action, confirmed(lab, action, **kwargs))


def test_preview_and_fresh_verify(lab):
    svc, fake = lab
    assert not run(lab, "auto-root")["ready_for_adb_tests"]
    fake.uid = 0
    assert run(lab, body=request(dry_run=False))["root_status"] == "verified_adb_root"
    fake.uid = 2000
    assert run(lab)["root_status"] == "missing"
    assert run(lab, serial="phone")["root_status"] == "missing"
    assert not fake.writes
    svc.registry.get(S).state = "offline"
    assert run(lab)["root_status"] == "disconnected"


@pytest.mark.parametrize("prop,value,reason", [
    ("ro.debuggable", "0", "not_debuggable"),
    ("ro.build.type", "user", "build_type_not_debuggable")])
def test_profile(lab, prop, value, reason):
    lab[1].props[prop] = value
    result = run(lab, "auto-root")
    assert result["reason_code"] == reason and result["root_status"] == "unsupported"
    assert not lab[1].writes


def test_snapshot_restore_and_replay(lab):
    from farm.root_lab.models import LabError
    svc, fake = lab
    body = confirmed(lab, "snapshot")
    result = run(lab, "snapshot", body)
    assert run(lab, "snapshot", body)["job_id"] == result["job_id"]
    with pytest.raises(LabError, match="request_id_conflict"):
        run(lab, "snapshot", body.model_copy(update={"confirm": False}))
    with pytest.raises(LabError, match="preview_stale"):
        run(lab, "snapshot", body.model_copy(update={"request_id": str(uuid4())}))
    fake.uid = 0
    assert run(lab)["baseline_status"] == "mismatch"
    target = result["snapshot_ids"]["baseline"]
    restored = write(lab, "restore", snapshot_id=target)
    assert restored["state"] == "restored_adb_unrooted"
    assert restored["baseline_status"] == "matching"
    assert fake.writes == ["save", "save", "load"]
    assert len(svc.status(S)["points"]) == 2


def test_replacement(lab):
    body = confirmed(lab, "auto-root")
    lab[1].name = "Replacement"
    result = run(lab, "auto-root", body)
    assert result["state"] == "identity_mismatch_quarantine" and result["quarantine"]
    assert not lab[1].writes


def test_experimental_root(lab):
    result = write(lab, "auto-root")
    assert result["state"] == "verified_root_adb_scope"
    assert result["root_status"] == "verified_adb_root"
    assert result["app_root_status"] == "not_checked_provider_absent"
    assert lab[1].writes == ["save", "root"]
    assert ["wait-for-device"] in lab[1].calls
    assert lab[1].calls[-1] == ["shell", "id", "-u"]


def test_ambiguous_write_recovery(lab):
    from farm.devices.registry import DeviceUnavailable
    svc, fake = lab
    def fail(a):
        if a == ["root"]:
            raise subprocess.TimeoutExpired("adb", 15)
    fake.hook = fail
    failed = write(lab, "auto-root")
    assert failed["reason_code"] == "ambiguous_command_result"
    assert fake.writes == ["save", "root"]
    assert run(lab)["quarantine"]
    with pytest.raises(DeviceUnavailable):
        svc.registry.set_lab_only(S, False)
    with pytest.raises(DeviceUnavailable):
        with svc.registry.idle_action(S):
            pytest.fail("ordinary lease allowed")
    page = svc.logs(S, 0)
    receipts = page["commands"]
    while len(page["events"]) == 100:
        page = svc.logs(S, page["event_cursor"])
        receipts.extend(page["commands"])
    receipt = next(c for c in receipts if json.loads(c["argv_json"])[-1] == "root")
    assert receipt["ambiguity_flag"] and receipt["finished_at"] and receipt["timeout_ms"] > 0
    assert json.loads(receipt["argv_json"])[1:] == ["-s", S, "root"]
    assert all(len(c["stderr_bounded"]) <= 16384 for c in svc.logs(S, 0)["commands"])
    fake.hook = lambda a: None
    restored = write(lab, "rollback", snapshot_id=failed["snapshot_ids"]["recovery"])
    assert not restored["quarantine"] and svc.registry.get(S).lab_only


@pytest.mark.parametrize("fault", ["save", "load", "wait-for-device", "uid", "fingerprint", "unroot"])
def test_failed_writes_and_restore(lab, fault):
    svc, fake = lab
    target = write(lab, "snapshot")["snapshot_ids"]["baseline"]
    fake.uid = 0
    def fail(a):
        if fault in a:
            raise subprocess.TimeoutExpired("adb", 15)
        if "load" in a:
            if fault == "fingerprint":
                fake.props["ro.build.fingerprint"] = "other"
            if fault in ("uid", "unroot"):
                return "OK\n"
    fake.hook = fail
    svc.enable_root = fault != "uid"
    if fault == "wait-for-device":
        fake.uid = 2000
        result = write(lab, "auto-root")
    else:
        result = write(lab, "restore", snapshot_id=target)
    assert result["quarantine"] and not result["ready_for_adb_tests"]
    assert not result["state"].startswith("restored")
    if fault == "save":
        assert "load" not in fake.writes
    if fault in ("save", "load", "unroot"):
        assert result["reason_code"] == "ambiguous_command_result"


def test_two_workers_and_serial_exclusion(lab):
    from farm.root_lab.models import LabError
    svc, fake = lab
    gate = threading.Barrier(3)
    release = threading.Event()
    def wait(a):
        if a == ["emu", "avd", "name"]:
            gate.wait(timeout=3)
            release.wait(timeout=3)
    fake.hook = wait
    jobs = [svc.submit(s, "verify", request()) for s in (S, "emulator-5556")]
    gate.wait(timeout=3)
    try:
        with pytest.raises(LabError, match="device_busy"):
            svc.submit(S, "verify", request())
    finally:
        release.set()
    assert all(j.result(4)["root_status"] == "missing" for j in jobs)


def test_storage_failure_prevents_dispatch(lab, monkeypatch):
    from farm.root_lab.models import LabError
    def fail():
        raise sqlite3.OperationalError("disk")
    monkeypatch.setattr(lab[0].store, "connect", fail)
    with pytest.raises(LabError) as err:
        run(lab)
    assert err.value.status == 503 and not lab[1].calls


def test_http_contract(lab, monkeypatch):
    from fastapi import FastAPI
    import asyncio
    from farm.api import root_lab
    app = FastAPI()
    app.include_router(root_lab.router)
    monkeypatch.setattr(root_lab, "get_service", lambda: lab[0])
    base = f"/api/devices/{S}/root/"
    def post(action, data):
        messages = []
        async def receive():
            return {"type": "http.request", "body": json.dumps(data).encode()}
        async def send(message):
            messages.append(message)
        asyncio.run(app({"type": "http", "path": base + action, "method": "POST",
                         "headers": [(b"content-type", b"application/json")], "query_string": b"",
                         "scheme": "http", "http_version": "1.1"}, receive, send))
        return messages[0]["status"], json.loads(messages[-1]["body"])
    body = request().model_dump(mode="json")
    for action in ("mask", "unmask"):
        status, response = post(action, body)
        assert status == 409
        assert response["reason_code"] == "provider_absent_root_hiding"
    assert post("verify", dict(body, action="other"))[0] == 422
    lab[0].enable_root = False
    assert post("auto-root", body)[0] == 409
    assert not lab[1].calls
    assert post("verify", body)[0] in (200, 202)
    assert post("status", {})[1]["job_id"]


def test_replay_drops_stale_readiness(lab):
    lab[1].uid = 0
    body = request(dry_run=False)
    first = run(lab, body=body)
    assert first["ready_for_adb_tests"]
    lab[0].registry.get(S)._connection_token = "another"
    again = run(lab, body=body)
    assert again["job_id"] == first["job_id"] and not again["ready_for_adb_tests"]


def test_quarantine_blocks_queued_actions_and_files(lab, monkeypatch):
    from fastapi import HTTPException
    from farm.api import screen, files
    from farm.root_lab import safety
    svc, fake = lab
    monkeypatch.setattr(screen, "registry", svc.registry)
    safety.guard(dict(serial=S, job_id="job", identity_digest="x", snapshot_ids={}), svc.owner)
    with pytest.raises(HTTPException) as exc:
        screen._without_teaching_lease(lambda *_: pytest.fail("queued action dispatched"), S, {})
    assert exc.value.status_code == 409
    monkeypatch.setattr(files.adb, "shell", lambda *_a, **_kw: pytest.fail("file command dispatched"))
    with pytest.raises(HTTPException) as exc:
        files.mkdir(S, {"path": "/sdcard/test"})
    assert exc.value.status_code == 409


def test_restart_after_lost_audit_result(lab, monkeypatch):
    from farm.root_lab import safety
    from farm.root_lab.service import Service
    from farm.root_lab.models import LabError
    svc, fake = lab
    def fail():
        raise sqlite3.OperationalError("disk")
    def outage(args):
        if args == ["root"]:
            monkeypatch.setattr(svc.store, "connect", fail)
    fake.hook = outage
    with pytest.raises(LabError):
        write(lab, "auto-root")
    assert safety.fenced(S)
    svc.close()
    safety.path(S).unlink()
    restarted = Service(svc.registry, execute=fake)
    try:
        assert safety.fenced(S) and restarted.status(S)["quarantine"]
        assert fake.writes == ["save", "root"]
    finally:
        restarted.close()


def test_restart_after_verified_rollback_before_fence_cleanup(lab, monkeypatch):
    from farm.root_lab import safety
    from farm.root_lab.service import Service
    svc, fake = lab
    point = write(lab, "snapshot")["snapshot_ids"]["baseline"]
    with monkeypatch.context() as patch:
        patch.setattr(safety, "release", lambda *_: None)
        write(lab, "rollback", snapshot_id=point)
    assert safety.fenced(S)
    svc.close()
    restarted = Service(svc.registry, execute=fake)
    try:
        assert not safety.fenced(S)
        assert fake.writes.count("load") == 1
    finally:
        restarted.close()


def test_fresh_identity_after_account_lock(lab, monkeypatch):
    from farm.root_lab.service import Job
    body = confirmed(lab, "snapshot")
    original = Job.update_fence
    def swap(job):
        original(job)
        lab[1].name = "Another"
    monkeypatch.setattr(Job, "update_fence", swap)
    result = run(lab, "snapshot", body)
    assert result["quarantine"] and not lab[1].writes


def test_offline_registry_lag_after_reconnect(lab):
    import time
    svc, fake = lab
    device = svc.registry.get(S)
    def online():
        device.state = "device"
        device._connection_token = "new"
        device.power_observed_at = time.time()
    def hook(args):
        if args == ["wait-for-device"]:
            device.state = "offline"
            threading.Timer(0.1, online).start()
    fake.hook = hook
    assert write(lab, "auto-root")["state"] == "verified_root_adb_scope"


def test_temperature_and_memory_admission(lab):
    device = lab[0].registry.get(S)
    device.temperature = 60
    assert run(lab, "snapshot")["reason_code"] == "temperature_anomaly"
    device.temperature, device.ram_free = 22, 1
    assert run(lab, "snapshot")["reason_code"] == "memory_anomaly"
    assert not lab[1].writes


def test_stale_health_blocks_writes(lab):
    lab[0].registry.get(S).power_observed_at = None
    assert run(lab, "snapshot")["reason_code"] == "telemetry_unavailable"
    assert not lab[1].writes


def test_stale_preview_and_wrong_target(lab):
    from farm.root_lab.models import LabError
    svc, fake = lab
    approved = confirmed(lab, "snapshot")
    with svc.store.tx(True) as db:
        db.execute("UPDATE root_jobs SET updated_at=0 WHERE id_uuid=?", (approved.preview_id,))
    with pytest.raises(LabError, match="preview_stale"):
        run(lab, "snapshot", approved)
    assert not fake.writes
    result = write(lab, "snapshot")
    target = result["snapshot_ids"]["baseline"]
    approved = confirmed(lab, "restore", snapshot_id=target)
    with pytest.raises(LabError, match="preview_stale"):
        run(lab, "restore", approved.model_copy(update={"snapshot_id": str(uuid4())}))
    foreign = run(lab, "restore", request(snapshot_id=target), serial="emulator-5556")
    assert foreign["reason_code"] == "snapshot_unavailable"
    assert fake.writes == ["save"]


def test_different_boot_and_fingerprint_are_not_matching(lab):
    svc, fake = lab
    point = write(lab, "snapshot")["snapshot_ids"]["baseline"]
    fake.boot = str(uuid4())
    assert run(lab)["baseline_status"] == "mismatch"
    fake.props["ro.build.fingerprint"] = "changed"
    changed = run(lab)
    assert changed["baseline_status"] == "unknown_due_to_identity_mismatch"
    assert changed["quarantine"] and changed["reason_code"] == "fingerprint_mismatch"
    refused = run(lab, "restore", request(snapshot_id=point))
    assert refused["reason_code"] == "fingerprint_mismatch" and refused["quarantine"]
    assert fake.writes == ["save"]


def test_known_root_denial_uses_same_job_recovery(lab):
    lab[1].hook = lambda args: "adbd cannot run as root" if args == ["root"] else None
    result = write(lab, "auto-root")
    assert result["state"] == "restored_adb_unrooted"
    assert result["reason_code"] == "adb_root_unavailable_on_profile"
    assert not result["ready_for_adb_tests"] and not result["quarantine"]
    assert lab[1].writes == ["save", "root", "load"]


def test_preview_does_not_authorize_another_build(lab):
    body = confirmed(lab, "auto-root")
    lab[1].props["ro.build.fingerprint"] = "replacement"
    result = run(lab, "auto-root", body)
    assert result["reason_code"] == "fingerprint_mismatch" and result["quarantine"]
    assert not lab[1].writes


def test_power_loss_after_command_does_not_replay(lab):
    svc, fake = lab
    def disconnect(args):
        if args == ["root"]:
            svc.registry.get(S).temperature = 65
    fake.hook = disconnect
    result = write(lab, "auto-root")
    assert result["quarantine"] and result["reason_code"] == "temperature_anomaly"
    assert fake.writes == ["save", "root"]


def test_read_transient_is_retried_and_logged(lab):
    svc, fake = lab
    def once(args):
        if args == ["shell", "id", "-u"] and fake.calls.count(args) == 1:
            raise subprocess.TimeoutExpired("adb", 6)
    fake.hook = once
    assert run(lab)["root_status"] == "missing"
    receipts = [c["result_state"] for c in svc.logs(S, 0)["commands"]
                if json.loads(c["argv_json"])[-2:] == ["id", "-u"]]
    assert receipts == ["failed", "ok"]


def test_device_health_warnings_survive_verify(lab):
    svc, _ = lab
    svc.registry.get(S).temperature = 65
    result = run(lab)
    assert "temperature_anomaly" in result["warnings"]
    assert not result["ready_for_adb_tests"]


def test_guarded_rollbacks_require_incident_target(lab):
    svc, fake = lab
    first = write(lab, "snapshot")["snapshot_ids"]["baseline"]
    second = write(lab, "snapshot")["snapshot_ids"]["baseline"]
    def fail(args):
        if "load" in args:
            raise subprocess.TimeoutExpired("adb", 30)
    fake.hook = fail
    assert write(lab, "restore", snapshot_id=second)["quarantine"]
    before = fake.writes
    assert run(lab, "rollback", request(snapshot_id=first))["reason_code"] == "snapshot_ownership_mismatch"
    assert fake.writes == before
    assert svc.status(S)["quarantine"]


def test_partial_metadata_still_checks_uid(lab):
    lab[1].props["ro.build.id"] = ""
    lab[1].uid = 0
    result = run(lab, "verify", request(dry_run=False))
    assert result["root_status"] == "verified_adb_root"
    assert result["identity_digest"] is None and not result["ready_for_adb_tests"]
