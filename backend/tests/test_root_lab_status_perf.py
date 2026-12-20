"""Polling is a bounded journal read, never a new evidence check."""
import json
from uuid import uuid4
import pytest

from farm.root_lab.models import LabError
from test_root_lab import S, confirmed, lab, request, run


def test_status_reads_one_sqlite_snapshot_without_adb(lab, monkeypatch):
    svc, fake = lab
    job = run(lab)
    calls = len(fake.calls)
    connections = []
    connect = svc.store.connect
    def counted():
        connections.append(1)
        return connect()
    monkeypatch.setattr(svc.store, "connect", counted)
    result = svc.status(S, job_id=job["job_id"])
    assert result["job_id"] == job["job_id"] and not result.get("historical")
    assert len(fake.calls) == calls
    assert len(connections) == 1


def test_status_limits_owned_points_and_omits_heavy_evidence(lab):
    svc, _ = lab
    job = run(lab)
    owned = []
    with svc.store.tx(True) as db:
        for i in range(100):
            point = dict(id=str(uuid4()), role="baseline", owner=svc.owner if i % 2 else "foreign",
                         created_at=i, identity={"large": "x" * 20000}, uid=2000)
            svc.store.event(db, job, "snapshot_verified", point, point["id"])
            if i % 2:
                owned.append(point["id"])
    result = svc.status(S)
    assert [p["id"] for p in result["points"]] == owned[::-1][:32]
    assert len(json.dumps(result["points"])) < 10000


def test_status_reflects_config_change_and_marks_historical_job(lab):
    svc, fake = lab
    first = run(lab, serial="phone")
    run(lab, serial="phone", body=request(dry_run=False))
    svc.store.set_provider_config("phone", acquisition={"provider": "adb_debuggable"})
    before = len(fake.calls)
    result = svc.status("phone", first["job_id"])
    assert result["historical"] and not result["ready_for_adb_tests"]
    assert result["capability"]["auto_root"]["provider"] == "adb_debuggable"
    assert len(fake.calls) == before


def test_mask_capability_obeys_same_feature_flag_as_dispatch(lab):
    svc, fake = lab
    svc.store.set_provider_config("phone", hiding={"provider": "magisk_denylist",
                                                 "packages": ["com.example.app"]})
    svc.enable_root = False
    cap = svc.status("phone")["capability"]["masking"]
    assert not cap["available"] and cap["reason_code"] == "device_root_provider_disabled"
    assert not fake.calls


def test_preview_is_bound_to_provider_configuration_and_payload(lab):
    svc, fake = lab
    body = confirmed(lab, "snapshot")
    before = len(fake.calls)
    with pytest.raises(LabError, match="preview_stale"):
        run(lab, "snapshot", body.model_copy(update={"packages": ["com.example.other"]}))
    svc.store.set_provider_config(S, acquisition={"provider": "adb_root_avd", "verify": "reboot"})
    with pytest.raises(LabError, match="preview_stale"):
        run(lab, "snapshot", body)
    assert len(fake.calls) == before


def test_transport_change_invalidates_provider_verdict(lab):
    svc, _ = lab
    result = run(lab)
    _, token = svc.store.latest(S)
    result.update(state="mask_verified", mask_status="masked_verified",
                  provider_evidence={"su_uid": 0}, provider="test")
    svc.store.publish(result, token, True)
    svc.registry.get(S)._connection_token = "new"
    status = svc.status(S)
    assert status["mask_status"] not in ("masked_verified", "unmasked_verified")
    assert not status["provider_evidence"] and status["provider"] is None


def test_changed_configuration_does_not_authorize_confirmation(lab):
    svc, fake = lab
    body = confirmed(lab, "snapshot")
    svc.store.set_provider_config(S, acquisition={"provider": "adb_root_avd"})
    with pytest.raises(LabError, match="preview_stale"):
        run(lab, "snapshot", body)
    assert not fake.writes


def test_status_skips_unrelated_evidence_in_large_history(lab):
    svc, _ = lab
    job = run(lab)
    with svc.store.tx(True) as db:
        for i in range(500):
            svc.store.event(db, job, "evidence", {"measurement": i})
    assert svc.status(S)["points"] == []
