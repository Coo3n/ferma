"""Root Lab on PHYSICAL phones: providers, masking, evidence, journal.

Simulated ADB transport, real registry/SQLite/workers.  The rule under test:
no root or masking is ever claimed without fresh evidence measured after a
reconnect or a reboot, and a missing provider is an explicit 409 reason with
zero ADB commands.
"""
import importlib
import json
import subprocess
import time
from uuid import uuid4

import pytest

from farm import accounts, config

P = "phone"


class Phone:
    """Simulated physical device: uid/su/magisk/denylist state over adb."""

    def __init__(self):
        self.uid = 2000
        self.su_uid = 0
        self.magisk = "27.0:MAGISK"
        self.denylist = []
        self.boot = str(uuid4())
        self.props = {"ro.build.fingerprint": "acme/phone:15", "ro.build.id": "B1",
                      "ro.debuggable": "1", "ro.build.type": "userdebug"}
        self.calls = []
        self.mutations = []
        self.fastboot = []
        self.hook = lambda args: None
        self.reboots = 0

    def __call__(self, argv, timeout):
        assert argv[1] == "-s" and 0 < timeout <= 120
        args = argv[3:]
        self.calls.append(args)
        out = self.hook(args)
        rc, err = 0, "x" * 20000
        if out is None:
            if args == ["shell", "id", "-u"]:
                out = str(self.uid)
            elif args[:2] == ["shell", "getprop"]:
                out = self.props[args[2]]
            elif args == ["shell", "cat", "/proc/sys/kernel/random/boot_id"]:
                out = self.boot
            elif args == ["shell", "which", "su"]:
                out = "" if self.su_uid is None else "/system/bin/su"
            elif args[:3] == ["shell", "su", "-c"]:
                command = args[3]
                if self.su_uid is None:
                    out, rc, err = "", 127, "/system/bin/sh: su: not found"
                elif command == "id -u":
                    out = str(self.su_uid)
                elif command == "magisk -v":
                    out = self.magisk or ""
                elif command == "magisk --denylist ls":
                    out = "\n".join(self.denylist)
                elif command.startswith("magisk --denylist add "):
                    self.mutations.append(args)
                    self.denylist.append(command.rsplit(" ", 1)[1])
                    out = ""
                elif command.startswith("magisk --denylist rm "):
                    self.mutations.append(args)
                    self.denylist.remove(command.rsplit(" ", 1)[1])
                    out = ""
                else:
                    pytest.fail(str(args))
            elif args in (["root"], ["unroot"], ["reboot"]):
                self.mutations.append(args)
                if args == ["root"]:
                    self.uid = 0
                    out = "restarting adbd as root"
                elif args == ["unroot"]:
                    out = "restarting adbd as non root"
                    self.uid = 2000
                else:
                    self.reboots += 1
                    self.boot = str(uuid4())
                    out = ""
            elif args == ["wait-for-device"]:
                out = ""
            elif args and args[0] == "fastboot":
                self.fastboot.append(args)
                out = "product: acme\n" if args[:2] == ["getvar", "product"] else ""
            else:
                pytest.fail(str(args))
        return subprocess.CompletedProcess(argv, rc, out, err)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    from farm.root_lab.service import Service
    mod = importlib.import_module("farm.devices.registry")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(mod, "LAB_FILE", tmp_path / "lab.json")
    monkeypatch.setattr(accounts, "ACCOUNTS_FILE", tmp_path / "accounts.json")
    service_registry = mod.Registry()
    service_registry._devices[P] = mod.Device(serial=P, state="device", lab_only=True,
                                              temperature=27, ram_free=73,
                                              power_observed_at=time.time())
    fake = Phone()
    service = Service(service_registry, execute=fake, enable_root=True)
    try:
        yield service, fake
    finally:
        service.close()


def request(**kwargs):
    from farm.root_lab.models import RootRequest
    return RootRequest(request_id=str(uuid4()), **kwargs)


def run(lab, action="verify", body=None, serial=P):
    return lab[0].submit(serial, action, body or request()).result(timeout=5)


def confirmed(lab, action, **kwargs):
    p = run(lab, action, request(**kwargs))
    assert p["state"] == "preview", p
    return request(confirm=True, dry_run=False, identity_digest=p["identity_digest"],
                   preview_id=p["preview_id"], **kwargs)


def write(lab, action, **kwargs):
    return run(lab, action, confirmed(lab, action, **kwargs))


def configure(lab, **kinds):
    return lab[0].store.set_provider_config(P, **kinds)


def receipts(lab):
    svc = lab[0]
    rows, after = [], 0
    while True:
        page = svc.logs(P, after)
        rows.extend(page["commands"])
        if len(page["events"]) < 100:
            return rows
        after = page["event_cursor"]


# ---------------------------------------------------------------- registry --

def test_registry_lists_adapters_and_explicit_absence_reasons(lab):
    svc, fake = lab
    registry = svc.root_registry
    assert set(registry.acquisition) == {"adb_root_avd", "adb_debuggable", "magisk_su",
                                        "fastboot", "exploit"}
    assert set(registry.hiding) == {"magisk_denylist", "shamiko"}
    expected = {"physical_root": "physical_device_root_not_supported",
                "exploit": "exploit_provider_absent", "fastboot": "fastboot_provider_absent"}
    for name, code in expected.items():
        assert registry.describe("acquisition", name, {}, None)["reason_code"] == code
    assert registry.describe("hiding", "shamiko", {}, None)["reason_code"] == \
        "provider_absent_root_hiding"
    caps = registry.capabilities(P, None, {})
    assert caps["auto_root"] == dict(status="provider_absent", available=False,
                                     reason_code="physical_device_root_not_supported",
                                     scope=None, provider=None)
    assert caps["masking"]["reason_code"] == "provider_absent_root_hiding"


def test_missing_provider_is_409_with_reason_and_no_adb(lab):
    from farm.root_lab.models import LabError
    svc, fake = lab
    for action, code in (("auto-root", "physical_device_root_not_supported"),
                         ("mask", "provider_absent_root_hiding"),
                         ("unmask", "provider_absent_root_hiding")):
        with pytest.raises(LabError) as err:
            run(lab, action, request(dry_run=False, confirm=True))
        assert err.value.status == 409 and err.value.code == code
    for profile, code in (("exploit", "exploit_provider_absent"),
                          ("fastboot", "fastboot_provider_absent"),
                          ("magisk", "magisk_provider_absent"),
                          ("bootloader", "bootloader_provider_absent")):
        with pytest.raises(LabError) as err:
            run(lab, "auto-root", request(dry_run=False, confirm=True, profile=profile))
        assert err.value.status == 409 and err.value.code == code
    assert not fake.calls


def test_fastboot_adapter_requires_full_configuration(lab):
    svc, fake = lab
    provider = svc.root_registry.acquisition["fastboot"]
    assert provider.capability({}, None)["reason_code"] == "fastboot_provider_absent"
    assert provider.capability({"image": "/img/boot.img"}, None)["reason_code"] == \
        "fastboot_image_missing"
    with pytest.raises(Exception):
        provider.acquire(None, {"image": "/img/boot.img", "allow_flash": False})
    assert not fake.fastboot


# ------------------------------------------------------- acquisition paths --

def test_adb_debuggable_root_needs_fresh_uid(lab):
    svc, fake = lab
    configure(lab, acquisition={"provider": "adb_debuggable"})
    result = write(lab, "auto-root")
    assert result["state"] == "verified_root_adb_scope"
    assert result["method_used"] == "adb_uid" and result["adb_uid"] == 0
    assert result["provider"] == "adb_debuggable"
    assert result["provider_evidence"]["uid"] == 0
    assert "adb_scope_only" in result["reason_codes"]
    assert fake.mutations == [["root"]]
    # Automatic pre-mutation baseline + recovery checkpoints.
    roles = sorted(p["role"] for p in svc.status(P)["points"])
    assert roles[:2] == ["baseline", "recovery"]
    # The claim is measured after the reconnect, not taken from the command.
    idx_root = fake.calls.index(["root"])
    idx_wait = fake.calls.index(["wait-for-device"])
    assert idx_root < idx_wait
    assert fake.calls.index(["shell", "id", "-u"], idx_wait) > idx_wait
    root_receipt = [c for c in receipts(lab) if json.loads(c["argv_json"])[-1] == "root"][0]
    assert root_receipt["result_state"] == "ok" and root_receipt["timeout_ms"] > 0
    assert root_receipt["mutating"] == 1


def test_no_fake_root_success_on_denied_grant(lab):
    svc, fake = lab
    configure(lab, acquisition={"provider": "adb_debuggable"})
    fake.su_uid = None
    fake.hook = lambda args: "adbd cannot run as root" if args == ["root"] else None
    result = write(lab, "auto-root")
    assert result["state"] == "restored_root_absent"
    assert result["reason_code"] == "root_evidence_mismatch"
    assert result["root_status"] != "verified_adb_root"
    assert not result["ready_for_adb_tests"]
    # One mutation attempt was acknowledged by ADB, yet never claimed as root.
    assert fake.calls.count(["root"]) == 1 and not fake.mutations


def test_magisk_su_root_is_verified_after_reboot(lab):
    svc, fake = lab
    configure(lab, acquisition={"provider": "magisk_su", "verify": "reboot"})
    before = fake.boot
    result = write(lab, "auto-root")
    assert result["state"] == "verified_root_via_su"
    assert fake.reboots == 1 and fake.boot != before
    assert result["provider_evidence"]["su_uid"] == 0
    assert result["adb_root_status"] == "verified_su_scope"
    assert "su_scope_only" in result["reason_codes"]


def test_magisk_su_without_su_is_reported_not_faked(lab):
    svc, fake = lab
    configure(lab, acquisition={"provider": "magisk_su"})
    fake.su_uid = None
    result = write(lab, "auto-root")
    assert result["reason_code"] == "su_unavailable"
    assert result["root_status"] != "verified_su_root" != result["state"]
    assert not result["ready_for_adb_tests"]


def test_magisk_su_denied_grant_is_reported(lab):
    svc, fake = lab
    configure(lab, acquisition={"provider": "magisk_su"})
    fake.su_uid = 2000
    result = write(lab, "auto-root")
    assert result["reason_code"] in ("root_grant_denied", "root_evidence_mismatch")
    assert result["state"] != "verified_root_via_su"
    assert not result["ready_for_adb_tests"]


# --------------------------------------------------------------- masking --

def test_mask_and_unmask_verified_after_reboot(lab):
    svc, fake = lab
    configure(lab, hiding={"provider": "magisk_denylist", "packages": ["com.example.app"]})
    masked = write(lab, "mask")
    assert masked["state"] == "mask_verified"
    assert masked["mask_status"] == "masked_verified"
    assert fake.denylist == ["com.example.app"]
    assert ["shell", "su", "-c", "magisk --denylist add com.example.app"] in fake.mutations
    add_receipt = [c for c in receipts(lab)
                   if json.loads(c["argv_json"])[-1].endswith("add com.example.app")][0]
    assert add_receipt["result_state"] == "ok" and not add_receipt["ambiguity_flag"]
    unmasked = write(lab, "unmask")
    assert unmasked["state"] == "unmask_verified"
    assert unmasked["mask_status"] == "unmasked_verified"
    assert fake.denylist == []


def test_mask_needs_packages_or_config(lab):
    svc, fake = lab
    configure(lab, hiding={"provider": "magisk_denylist"})
    denied = write(lab, "mask")
    assert denied["reason_code"] == "packages_required"
    assert not fake.mutations and fake.denylist == []
    masked = write(lab, "mask", packages=["com.demo.app"])
    assert masked["state"] == "mask_verified"
    assert fake.denylist == ["com.demo.app"]


def test_masking_denied_without_su_is_not_claimed(lab):
    svc, fake = lab
    configure(lab, hiding={"provider": "magisk_denylist", "packages": ["com.example.app"]})
    fake.su_uid = None
    result = write(lab, "mask")
    assert result["mask_status"] != "masked_verified"
    assert result["reason_code"] in ("su_unavailable", "root_grant_denied")
    assert fake.denylist == []


def test_mask_lost_after_reboot_rolls_back(lab):
    svc, fake = lab
    configure(lab, hiding={"provider": "magisk_denylist", "packages": ["com.example.app"],
                           "verify": "reboot"})

    def lose_after_reboot(args):
        if args == ["reboot"]:
            fake.denylist.clear()
    fake.hook = lose_after_reboot
    result = write(lab, "mask")
    assert result["reason_code"] == "hiding_evidence_mismatch"
    assert result["state"].startswith("restored_root")
    assert result["mask_status"] != "masked_verified"
    assert fake.denylist == []


def test_restore_reverts_denylist_to_checkpoint(lab):
    svc, fake = lab
    configure(lab, hiding={"provider": "magisk_denylist", "packages": ["com.one", "com.two"]})
    masked = write(lab, "mask")
    recovery = masked["snapshot_ids"]["recovery"]
    assert fake.denylist == ["com.one", "com.two"]
    restored = write(lab, "rollback", snapshot_id=recovery)
    assert restored["state"].startswith("restored_root")
    assert fake.denylist == []


# --------------------------------------------------- journal and recovery --

def test_ambiguous_su_write_quarantines_without_replay(lab):
    svc, fake = lab
    configure(lab, hiding={"provider": "magisk_denylist", "packages": ["com.example.app"]})

    def timeout(args):
        if args[-1].endswith("add com.example.app"):
            raise subprocess.TimeoutExpired("adb", 15)
    fake.hook = timeout
    result = write(lab, "mask")
    assert result["reason_code"] == "ambiguous_command_result"
    assert result["state"] == "mask_failed" and result["quarantine"]
    ambiguous = [c for c in receipts(lab) if c["ambiguity_flag"]]
    assert ambiguous and ambiguous[-1]["finished_at"]
    assert len(ambiguous[-1]["stderr_bounded"]) <= 16384
    argv = json.loads(ambiguous[-1]["argv_json"])
    assert argv[1:] == ["-s", P, "shell", "su", "-c", "magisk --denylist add com.example.app"]
    before = list(fake.mutations)
    with pytest.raises(Exception):
        run(lab, "mask", request(dry_run=False, confirm=True))
    assert fake.mutations == before


def test_idempotent_request_runs_mutation_once(lab):
    svc, fake = lab
    configure(lab, acquisition={"provider": "adb_debuggable"})
    body = confirmed(lab, "auto-root")
    first = run(lab, "auto-root", body)
    again = run(lab, "auto-root", body)
    assert first["job_id"] == again["job_id"]
    assert fake.mutations == [["root"]]
    from farm.root_lab.models import LabError
    with pytest.raises(LabError) as err:
        run(lab, "auto-root", body.model_copy(update={"confirm": False}))
    assert err.value.code == "request_id_conflict"


def test_reconnect_drops_stale_root_claim(lab):
    svc, fake = lab
    configure(lab, acquisition={"provider": "adb_debuggable"})
    result = write(lab, "auto-root")
    assert result["state"] == "verified_root_adb_scope"
    svc.registry.get(P)._connection_token = "replaced"
    status = svc.status(P)
    assert status["state"] == "verification_required"
    assert status["reason_code"] == "reconnect_recheck_required"
    assert status["adb_root_status"] == "unverified"
    assert not status["ready_for_adb_tests"]


def test_replacement_phone_quarantines_instead_of_inheriting_root(lab):
    svc, fake = lab
    configure(lab, acquisition={"provider": "adb_debuggable"})
    write(lab, "auto-root")
    fake.props["ro.build.fingerprint"] = "other/phone:15"
    svc.registry.get(P)._connection_token = "replaced"
    status = svc.status(P)
    assert status["reason_code"] == "reconnect_recheck_required"
    result = run(lab, "verify")
    assert result["reason_code"] == "identity_mismatch" or result["quarantine"]


def test_baseline_differs_when_root_evidence_changes(lab):
    svc, fake = lab
    configure(lab, acquisition={"provider": "adb_debuggable"},
              hiding={"provider": "magisk_denylist"})
    saved = write(lab, "snapshot")
    assert saved["state"] == "snapshot_saved"
    assert run(lab)["baseline_status"] == "matching"
    fake.denylist.append("com.intruder")
    status = run(lab)
    assert status["baseline_status"] == "mismatch"
    assert "root_evidence" in status["baseline_diff"]


def test_physical_jobs_hold_the_device_lease(lab):
    import threading
    from farm.devices.registry import DeviceUnavailable
    svc, fake = lab
    configure(lab, acquisition={"provider": "adb_debuggable"})
    gate = threading.Event()

    def block(args):
        if args == ["root"]:
            gate.wait(timeout=5)
    fake.hook = block
    future = svc.submit(P, "auto-root", confirmed(lab, "auto-root"))
    deadline = time.monotonic() + 5
    while ["root"] not in fake.calls and time.monotonic() < deadline:
        time.sleep(0.01)
    try:
        with pytest.raises(DeviceUnavailable):
            with svc.registry.idle_action(P):
                pytest.fail("concurrent lease granted")
    finally:
        gate.set()
    result = future.result(timeout=5)
    assert result["state"] == "verified_root_adb_scope"
