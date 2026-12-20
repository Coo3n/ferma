"""Simulated ADB. Exercise the production dispatcher, journal and watch triggers."""
import json

from test_root_lab import S, lab, run, write


def test_capabilities_are_not_claimed_by_configuration(lab, monkeypatch):
    svc, fake = lab
    monkeypatch.setenv("ROOT_LAB_ENABLE_AUTO_ROOT", "true")
    monkeypatch.setenv("ROOT_LAB_ENABLE_MASKING", "true")
    result = svc.status("phone")
    assert result["providers"]["adb_uid"]["available"]
    assert not result["providers"]["avd_baseline"]["available"]
    assert not result["providers"]["app_root"]["available"]
    assert result["providers"]["masking"]["reason_code"] == "provider_absent_root_hiding"
    assert not fake.calls


def test_reconnect_verifies_once_and_never_mutates(lab):
    svc, fake = lab
    from farm.root_lab.providers import Recheck
    watch = Recheck(svc)
    device = svc.registry.get(S)
    assert watch.tick([device], {}) == []
    device._connection_token = "new"
    fake.uid = 0
    future, = watch.tick([device], {})
    result = future.result(5)
    assert result["trigger"] == "reconnect" and result["root_status"] == "verified_adb_root"
    assert not result["ready_for_adb_tests"] and not fake.writes
    assert watch.tick([device], {}) == []
    events = svc.logs(S, 0)["events"]
    assert any(e["event_type"] == "evidence" and
               json.loads(e["json_payload"])["trigger"] == "reconnect" for e in events)


def test_boot_change_compares_baseline_and_respects_isolation(lab):
    svc, fake = lab
    from farm.root_lab.providers import Recheck
    watch = Recheck(svc)
    device = svc.registry.get(S)
    write(lab, "snapshot")
    fake.calls.clear()
    watch.tick([device], {S: 10})
    fake.uid = 0
    device.busy_action = True
    assert watch.tick([device], {S: 11}) == []
    device.busy_action = False
    future, = watch.tick([device], {S: 11})
    result = future.result(5)
    assert result["trigger"] == "boot_change" and result["baseline_status"] == "mismatch"
    assert result["baseline_diff"] == ["adb_uid"]
    assert not fake.writes
    device.lab_only = False
    assert watch.tick([device], {S: 12}) == []
    assert watch.tick([device], {S: 13}) == []


def test_recheck_keeps_quarantine_and_does_not_repeat_writes(lab):
    from farm.root_lab.providers import Recheck
    svc, fake = lab
    device = svc.registry.get(S)
    check = Recheck(svc)
    check.tick([device], {})
    fake.hook = lambda args: "KO\n" if "save" in args else None
    assert write(lab, "snapshot")["quarantine"]
    device._connection_token = "reconnected"
    future, = check.tick([device], {})
    assert future.result(5)["quarantine"]
    assert fake.writes == ["save"]


def test_replacement_does_not_show_previous_verified_stage(lab):
    svc, fake = lab
    fake.uid = 0
    run(lab)
    svc.registry.get(S)._connection_token = "changed"
    result = svc.status(S)
    assert result["state"] == "verification_required"
    assert result["root_status"] == "unverified" and result["identity_digest"] is None
