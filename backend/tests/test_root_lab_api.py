"""Root Lab HTTP acceptance tests: ASGI requests, real SQLite, simulated ADB."""
import asyncio
import json
import sqlite3
import threading
import time
from uuid import uuid4

import pytest
from fastapi import FastAPI

from farm.api import root_lab
from farm.root_lab.models import LabError
from farm.root_lab.providers import Recheck
from test_root_lab import S, lab, request, run, write


@pytest.fixture
def api(lab, monkeypatch):
    app = FastAPI()
    app.include_router(root_lab.router)
    monkeypatch.setattr(root_lab, "get_service", lambda: lab[0])

    def call(action, data=None, serial=S, after=0, method=None):
        messages = []

        async def receive():
            return {"type": "http.request", "body": json.dumps(data or {}).encode()}

        async def send(message):
            messages.append(message)

        asyncio.run(app({"type": "http", "path": f"/api/devices/{serial}/root/{action}",
                          "method": method or ("GET" if action == "logs" else "POST"),
                         "headers": [(b"content-type", b"application/json")],
                         "query_string": f"after={after}".encode(),
                         "scheme": "http", "http_version": "1.1"}, receive, send))
        return messages[0]["status"], json.loads(messages[-1]["body"])
    return call


FIELDS = set("job_id serial identity_digest state adb_root_status app_root_status mask_status "
             "capability method_used reason_code reason_codes snapshot_ids event_cursor warnings "
             "baseline_status device_state quarantine readiness feature_flags telemetry_paused terminal".split())


def test_preview_and_recover_by_request_id(api, lab):
    svc, fake = lab
    fake.uid = 0
    body = request().model_dump()
    code, r = api("preview", body)
    assert code in (200, 202) and FIELDS <= r.keys()
    if code == 202:
        r = terminal(api, r)
    assert not fake.writes
    assert api("preview", dict(body, dry_run=False))[0] == 422
    assert api("preview", dict(body, confirm=True))[0] == 422
    assert api("status", {"job_id": r["job_id"], "request_id": body["request_id"]})[0] == 422
    code, status = api("status", {"request_id": body["request_id"]})
    assert code == 200 and status["job_id"] == r["job_id"]
    assert status["adb_root_status"] == "verified_adb_scope"
    assert status["readiness"] == "not_ready"
    assert status["identity_summary"]["build_type"] == "userdebug"
    assert status["capability"]["auto_root"]["status"] == "available"
    assert status["capability"]["masking"]["status"] == "provider_absent"
    before = len(fake.calls)
    for _ in range(3):
        assert api("status", {"job_id": r["job_id"]})[1]["job_id"] == r["job_id"]
    assert len(fake.calls) == before
    assert api("verify", body)[0] == 409


@pytest.mark.parametrize("endpoint,reason", [
    ("auto-root", "physical_device_root_not_supported"),
    ("mask", "provider_absent_root_hiding"), ("unmask", "provider_absent_root_hiding")])
def test_no_provider_contract(api, lab, endpoint, reason):
    code, result = api(endpoint, request(dry_run=False, confirm=True).model_dump(), "phone")
    assert code == 409 and FIELDS <= result.keys()
    assert result["reason_code"] == reason and reason in result["reason_codes"]
    assert result["mask_status"] == "provider_absent" and result["readiness"] != "ready_for_full_root_tests"
    assert not lab[1].calls


def test_reconnected_replacement_is_quarantined(lab):
    svc, fake = lab
    point = write(lab, "snapshot")["snapshot_ids"]["baseline"]
    device = svc.registry.get(S)
    watcher = Recheck(svc)
    watcher.tick([device], {})
    device._connection_token = "new"
    fake.name = "OtherAVD"
    result = watcher.tick([device], {})[0].result(5)
    assert result["quarantine"] and result["readiness"] == "blocked_identity_mismatch"
    assert result["baseline_status"] == "unknown_due_to_identity_mismatch"
    assert result["reason_code"] == "avd_metadata_mismatch"
    with svc.store.tx() as db:
        e = json.loads(db.execute("SELECT json_payload FROM root_events WHERE event_type='reconnect_recheck'").fetchone()[0])
    assert e["old_identity"]["avd_name"] == "Test_1" and e["new_identity"]["avd_name"] == "OtherAVD"
    assert e["adb_uid"] == 2000 and e["reason_code"] == result["reason_code"]
    assert fake.writes == ["save"]
    fake.name = "Test_1"
    assert run(lab)["quarantine"]
    assert not write(lab, "rollback", snapshot_id=point)["quarantine"]


def test_incomplete_identity_is_not_ready(lab):
    lab[1].props["ro.build.fingerprint"] = ""
    r = run(lab, "preview")
    assert r["baseline_status"] == "unknown_due_to_missing_evidence"
    assert r["readiness"] == "blocked_missing_evidence"
    assert not r["capability"]["auto_root"]["available"]
    assert not lab[1].writes


def test_queue_full_no_orphan(lab):
    svc, fake = lab
    for i in range(34):
        svc.store.admit(f"serial-{i}", "verify", request(), svc.settings, lambda: "token")
    with pytest.raises(LabError, match="queue_full"):
        run(lab)
    assert svc.status(S)["job_id"] is None and not fake.calls


def test_async_and_intent_persist_before_dispatch(api, lab):
    svc, fake = lab
    release = threading.Event()
    def blocked(args):
        with svc.store.tx() as db:
            row = db.execute("SELECT argv_json FROM root_commands WHERE result_state='intent'").fetchone()
            assert row and json.loads(row[0])[1:] == ["-s", S, *args]
        assert release.wait(5)
    fake.hook = blocked
    try:
        code, result = api("verify", request().model_dump())
        assert code == 202 and not result["terminal"]
    finally:
        release.set()


def test_api_storage_failure_and_cursor(api, lab, monkeypatch):
    svc, fake = lab
    run(lab)
    code, page = api("logs")
    assert code == 200 and 0 < len(page["events"]) <= 100
    assert page["commands"][0]["stderr_truncated"] == 1
    assert api("logs", after=page["event_cursor"])[1]["events"] == []
    fake.calls.clear()
    def down():
        raise sqlite3.OperationalError()
    monkeypatch.setattr(svc.store, "connect", down)
    code, r = api("verify", request().model_dump())
    assert code == 503 and r["reason_code"] == "audit_storage_unavailable" and not fake.calls


def test_non_debuggable_status_without_write(api, lab):
    lab[1].props["ro.build.type"] = "user"
    run(lab)
    cap = api("status")[1]["capability"]["auto_root"]
    assert cap["status"] == "unavailable" and cap["reason_code"] == "build_type_not_debuggable"
    assert not lab[1].writes


def terminal(api, result):
    end = time.monotonic() + 5
    while not result["terminal"]:
        assert time.monotonic() < end
        time.sleep(0.02)
        code, result = api("status", {"job_id": result["job_id"]})
        assert code == 200
    assert FIELDS <= result.keys()
    return result


def test_http_owned_snapshot_roundtrip_and_paging(api, lab):
    def apply(action, **target):
        code, result = api(action, request(**target).model_dump())
        assert code in (200, 202)
        p = terminal(api, result)
        body = request(confirm=True, dry_run=False, identity_digest=p["identity_digest"],
                       preview_id=p["preview_id"], **target).model_dump()
        code, result = api(action, body)
        assert code in (200, 202)
        done = terminal(api, result)
        assert not done["reason_code"]
        assert api(action, body)[1]["job_id"] == done["job_id"]
        return done

    point = apply("snapshot")["snapshot_ids"]["baseline"]
    apply("restore", snapshot_id=point)
    apply("rollback", snapshot_id=point)
    assert lab[1].writes == ["save", "save", "load", "save", "load"]
    cursor = 0
    ids = []
    while True:
        code, page = api("logs", after=cursor)
        assert code == 200 and len(page["events"]) <= 100
        if not page["events"]:
            break
        ids.extend(e["id_sequence"] for e in page["events"])
        assert page["event_cursor"] > cursor
        cursor = page["event_cursor"]
    assert len(ids) > 100 and ids == sorted(set(ids))


def test_manual_verify_cannot_replace_trust_on_new_transport(lab):
    svc, fake = lab
    point = write(lab, "snapshot")["snapshot_ids"]["baseline"]
    device = svc.registry.get(S)
    device._connection_token = "replacement"
    fake.name = "OtherAVD"
    result = run(lab)
    assert result["quarantine"] and result["reason_code"] == "avd_metadata_mismatch"
    assert result["snapshot_ids"]["baseline"] == point
    assert not svc.status(S)["capability"]["auto_root"]["available"]


def test_storage_migration_and_owned_snapshot_restart(lab):
    from farm.root_lab.service import Service
    svc, fake = lab
    point = write(lab, "snapshot")["snapshot_ids"]["baseline"]
    svc.close()
    with sqlite3.connect(svc.store.path) as db:
        db.executescript("""ALTER TABLE root_commands DROP COLUMN stdout_truncated;
          ALTER TABLE root_commands DROP COLUMN stderr_truncated;
          DROP INDEX root_event_kind; PRAGMA user_version=1;""")
    restarted = Service(svc.registry, execute=fake)
    try:
        assert restarted.status(S)["points"][0]["id"] == point
        assert restarted.logs(S, 0)["commands"][0]["stderr_truncated"] is None
        assert write((restarted, fake), "restore", snapshot_id=point)["state"] == "restored_adb_unrooted"
    finally:
        restarted.close()


def test_missing_recovery_after_preview_stops_load(lab):
    from test_root_lab import confirmed
    point = write(lab, "snapshot")["snapshot_ids"]["baseline"]
    body = confirmed(lab, "rollback", snapshot_id=point)
    lab[1].points.clear()
    failed = run(lab, "rollback", body)
    assert failed["quarantine"] and failed["reason_code"] == "snapshot_unavailable"
    assert lab[1].writes == ["save"]


def test_only_readiness_gate_can_claim_ready(lab):
    svc, fake = lab
    fake.uid = 0
    r = run(lab, body=request(dry_run=False))
    assert r["readiness"] == "ready_for_adb_scope_tests"
    svc.registry.get(S).temperature = 65
    assert svc.status(S)["readiness"] == "not_ready"
    assert not svc.status(S)["capability"]["auto_root"]["available"]


def test_unknown_action_and_profile_never_dispatch(api, lab):
    assert api("unknown", request().model_dump())[0] == 422
    assert api("verify", request(profile="unknown").model_dump())[0] == 422
    assert not lab[1].calls


def test_unavailable_provider_still_validates_profile_enum(api, lab):
    for action in ("mask", "unmask"):
        assert api(action, request(profile="unknown").model_dump())[0] == 422
    assert not lab[1].calls


def test_same_transport_replacement_cannot_become_trusted(lab):
    svc, fake = lab
    fake.uid = 0
    old = run(lab, body=request(dry_run=False))
    fake.name = "Replacement"
    result = run(lab, "preview")
    assert result["quarantine"] and result["reason_code"] == "avd_metadata_mismatch"
    assert svc.store.trusted(S)["identity"] == old["identity_summary"]
    assert not fake.writes


def test_previous_job_cannot_claim_current_readiness(lab):
    svc, fake = lab
    fake.uid = 0
    old = run(lab, body=request(dry_run=False))
    fake.uid = 2000
    run(lab)
    assert not svc.status(S, old["job_id"])["ready_for_adb_tests"]


def test_rollback_accepts_recovery_id_alias(api, lab):
    point = write(lab, "snapshot")["snapshot_ids"]["baseline"]
    body = {"request_id": str(uuid4()), "recovery_id": point, "dry_run": True}
    code, result = api("rollback", body)
    assert code in (200, 202)
    preview = terminal(api, result)
    assert preview["state"] == "preview"
    code, result = api("rollback", dict(
        body, request_id=str(uuid4()), dry_run=False, confirm=True,
        preview_id=preview["preview_id"], identity_digest=preview["identity_digest"]))
    assert code in (200, 202)
    assert terminal(api, result)["state"] == "restored_adb_unrooted"
    assert api("rollback", dict(body, snapshot_id=point))[0] == 422


def test_provider_report_respects_runtime_gates_without_adb(api, lab):
    svc, fake = lab
    run(lab)
    svc.enable_root = False
    before = len(fake.calls)
    code, report = api("providers", method="GET")
    assert code == 200
    assert report["status"]["auto_root"]["reason_code"] == "device_root_provider_disabled"
    assert not report["status"]["auto_root"]["available"]
    svc.enable_root = True
    svc.registry.get(S)._connection_token = "changed"
    code, report = api("providers", method="GET")
    assert code == 200 and not report["status"]["auto_root"]["available"]
    assert len(fake.calls) == before
