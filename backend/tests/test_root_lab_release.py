"""Release boundary regressions. Real dispatcher and SQLite; simulated devices."""
import subprocess
import sys

import pytest

from farm.root_lab.models import LabError
from farm.root_lab.providers import Recheck
from test_root_lab import S, lab, request, run, write


@pytest.mark.parametrize("prop", ["ro.build.fingerprint", "ro.build.id"])
def test_identity_loss_on_same_transport_preserves_trust_and_quarantines(lab, prop):
    svc, fake = lab
    before = run(lab)
    fake.props[prop] = ""
    result = run(lab)
    assert result["quarantine"]
    assert result["baseline_status"] == "unknown_due_to_missing_evidence"
    assert svc.store.trusted(S)["identity"] == before["identity_summary"]
    assert not fake.writes


def test_failed_fresh_uid_check_quarantines_previously_identified_device(lab):
    svc, fake = lab
    run(lab)
    fake.hook = lambda args: "unknown" if args == ["shell", "id", "-u"] else None
    result = run(lab)
    assert result["reason_code"] == "invalid_uid"
    assert result["quarantine"] and not fake.writes


def test_reconnect_is_independent_of_telemetry_schedule(lab):
    svc, fake = lab
    checker = Recheck(svc, check_initial=True)
    sample = {"settings": {"minutes": 0}, "error": None, "history": []}
    device = svc.registry.get(S)
    checker.sample([device], sample)[0].result(5)
    device._connection_token = "new-transport"
    result = checker.sample([device], sample)[0].result(5)
    assert result["trigger"] == "reconnect" and not fake.writes
    assert checker.sample([device], sample) == []


def test_dispatcher_rejection_finishes_admitted_job(lab, monkeypatch):
    svc, fake = lab
    def rejected(*args):
        raise RuntimeError("executor unavailable")
    monkeypatch.setattr(svc.pool, "submit", rejected)
    body = request()
    with pytest.raises(LabError) as error:
        svc.submit(S, "verify", body)
    assert error.value.status == 503
    result = svc.status(S, request_id=body.request_id)
    assert result["terminal"] and result["reason_code"] == "dispatcher_unavailable"
    with svc.store.tx() as db:
        assert db.execute("SELECT count(*) FROM root_jobs WHERE active=1").fetchone()[0] == 0
    assert not fake.calls


def test_timeout_receipt_keeps_partial_output_without_replaying_write(lab):
    svc, fake = lab
    def timeout(args):
        if args == ["root"]:
            raise subprocess.TimeoutExpired("adb", 15, output=b"restarting",
                                            stderr=b"x" * 20000)
    fake.hook = timeout
    result = write(lab, "auto-root")
    assert result["quarantine"] and fake.writes == ["save", "root"]
    with svc.store.tx() as db:
        row = db.execute("SELECT * FROM root_commands WHERE ambiguity_flag=1").fetchone()
    assert row["stdout_bounded"] == "restarting"
    assert row["stderr_bounded"] == "x" * 16384 and row["stderr_truncated"] == 1
    assert row["exit_code_if_known"] is None


def test_real_executor_retains_timeout_output():
    from farm.root_lab.transport import execute
    with pytest.raises(subprocess.TimeoutExpired) as error:
        execute([sys.executable, "-c",
                 "import time; print('started', flush=True); time.sleep(10)"], 0.3)
    assert "started" in error.value.output


def test_restore_owned_recovery_can_clear_quarantine(lab):
    svc, fake = lab
    point = write(lab, "snapshot")["snapshot_ids"]["baseline"]
    fake.hook = lambda args: "KO\n" if "load" in args else None
    assert write(lab, "restore", snapshot_id=point)["quarantine"]
    fake.hook = lambda args: None
    result = write(lab, "restore", snapshot_id=point)
    assert result["state"] == "restored_adb_unrooted"
    assert not result["quarantine"] and not svc.status(S)["quarantine"]
    assert fake.writes[-2:] == ["save", "load"]
    with svc.store.tx() as db:
        assert db.execute("SELECT count(*) FROM root_events WHERE event_type='fence_released'").fetchone()[0]


def test_disabled_root_reason_is_provider_specific(lab):
    lab[0].enable_root = False
    with pytest.raises(LabError, match="device_root_provider_disabled"):
        run(lab, "auto-root")
    assert not lab[1].calls


def test_incomplete_identity_recovery_keeps_canonical_status(lab):
    svc, fake = lab
    result, _ = svc.store.admit(S, "verify", request(), svc.settings, lambda: "token")
    result.update(root_status="verified_adb_root", adb_root_status="verified_adb_scope")
    svc.store.publish(result, "token")
    svc.store.recover(svc.owner)
    persisted, _ = svc.store.latest(S)
    assert persisted["adb_root_status"] == "unverified"


@pytest.mark.parametrize("reply", ["OK\nOK\n", "OK\nunexpected\nOK\n"])
def test_console_rejects_embedded_terminal_markers(reply):
    from fastapi import HTTPException
    from farm.lab_avd import console_lines
    with pytest.raises(HTTPException):
        console_lines(reply)


def test_reconnect_retries_read_only_after_lease_race(lab, monkeypatch):
    from concurrent.futures import Future
    svc, fake = lab
    device = svc.registry.get(S)
    checker = Recheck(svc)
    checker.tick([device], {})
    device._connection_token = "new"
    def raced(*args, **kwargs):
        future = Future()
        future.job_id = "lease-race"
        future.set_result({"reason_code": "device_busy"})
        return future
    with monkeypatch.context() as patch:
        patch.setattr(svc, "submit", raced)
        checker.tick([device], {})
    retry = checker.tick([device], {})
    assert len(retry) == 1
    assert retry[0].result(5)["trigger"] == "reconnect"
    assert not fake.writes


def test_intent_commit_failure_blocks_first_command(lab, monkeypatch):
    import sqlite3
    svc, fake = lab
    original = svc.store.event
    def outage(db, result, kind, payload, snapshot_id=None):
        if kind == "intent":
            raise sqlite3.OperationalError("intent storage unavailable")
        return original(db, result, kind, payload, snapshot_id)
    monkeypatch.setattr(svc.store, "event", outage)
    result = run(lab)
    assert result["reason_code"] == "audit_storage_unavailable"
    assert not fake.calls
