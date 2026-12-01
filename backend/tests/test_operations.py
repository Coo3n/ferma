"""Durable own-platform operation guard; no hardware or external transport."""
import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace

import pytest

from farm import operations as ops


SCOPE = {"account_id": "test-account", "payload": {"title": "draft", "n": 1}, "revision": "rev-1"}


def receipt(op, external_id="receipt-1"):
    return ops.Receipt(op.operation_id, op.account_id, op.payload_hash, op.revision, external_id)


def test_prepared_restart_confirmed_receipt_and_payload_copy(tmp_path):
    path = tmp_path / "operations.sqlite3"
    first = ops.Ledger(path)
    request = first.prepare("draft-1", **SCOPE)
    request.payload["title"] = "changed outside"
    assert request.payload == SCOPE["payload"]
    assert first.get("draft-1").state == "prepared"
    calls = []
    second = ops.Ledger(path)
    result = second.execute("draft-1", **SCOPE, submit=lambda op: calls.append(op.idempotency_key), reconcile=receipt)
    assert result.external_id == "receipt-1"
    assert second.get("draft-1").state == "confirmed"
    assert ops.Ledger(path).execute("draft-1", **SCOPE, submit=lambda op: pytest.fail("duplicate"),
                                    reconcile=lambda op: pytest.fail("cached verified receipt")) == result
    assert calls == [request.idempotency_key]
    assert b'"title":"draft"' not in path.read_bytes(), "raw payload must not be persisted"


@pytest.mark.parametrize("accepted", [False, True])
def test_process_crash_before_or_after_remote_accept_never_resubmits(tmp_path, accepted):
    path, remote = tmp_path / "operations.sqlite3", tmp_path / "remote.json"
    script = r'''
import json, os, sys
from pathlib import Path
from farm.operations import Ledger
def submit(op):
    if sys.argv[3] == "yes":
        Path(sys.argv[2]).write_text(json.dumps({"operation_id":op.operation_id,
            "account_id":op.account_id,"payload_hash":op.payload_hash,"revision":op.revision,
            "external_id":"created-before-crash"}))
    os._exit(71)
Ledger(Path(sys.argv[1])).execute("draft-1",account_id="test-account",payload={"title":"draft","n":1},
    revision="rev-1",submit=submit,reconcile=lambda op:None)
'''
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(Path(__file__).resolve().parents[1]))
    crashed = subprocess.run([sys.executable, "-c", script, str(path), str(remote), "yes" if accepted else "no"],
                             env=env, capture_output=True, text=True, timeout=15)
    assert crashed.returncode == 71, crashed.stderr
    ledger = ops.Ledger(path)
    assert ledger.get("draft-1").state == "submitted", "claim must survive abrupt process termination"

    def reconcile(op):
        return ops.Receipt(**json.loads(remote.read_text())) if remote.exists() else None

    if accepted:
        assert ledger.execute("draft-1", **SCOPE, submit=lambda op: pytest.fail("duplicate"),
                              reconcile=reconcile).external_id == "created-before-crash"
    else:
        for _ in range(2):
            with pytest.raises(ops.OperationUncertain):
                ledger.execute("draft-1", **SCOPE, submit=lambda op: pytest.fail("unknown must not resubmit"),
                               reconcile=reconcile)
        assert ledger.get("draft-1").state == "uncertain"


@pytest.mark.parametrize("changed", [{"account_id": "other"}, {"payload": {"title": "other"}}, {"revision": "rev-2"}])
def test_same_id_different_scope_is_rejected_before_adapter(tmp_path, changed):
    ledger = ops.Ledger(tmp_path / "operations.sqlite3")
    ledger.execute("draft-1", **SCOPE, submit=lambda op: None, reconcile=receipt)
    with pytest.raises(ops.OperationMismatch):
        ledger.execute("draft-1", **(SCOPE | changed), submit=lambda op: pytest.fail("scope mismatch"),
                       reconcile=lambda op: pytest.fail("scope mismatch"))
    assert ledger.get("draft-1").state == "confirmed"


@pytest.mark.parametrize("bad_receipt", [True, {"ok": True}, "wrong_scope"])
def test_only_matching_explicit_receipt_can_confirm(tmp_path, bad_receipt):
    ledger = ops.Ledger(tmp_path / "operations.sqlite3")
    def reconcile(op):
        return ops.Receipt(op.operation_id, "other-account", op.payload_hash, op.revision, "remote") if bad_receipt == "wrong_scope" else bad_receipt
    with pytest.raises(ops.OperationMismatch):
        ledger.execute("draft-1", **SCOPE, submit=receipt, reconcile=reconcile)
    assert ledger.get("draft-1").state == "uncertain"
    assert ledger.execute("draft-1", **SCOPE, submit=lambda op: pytest.fail("duplicate"), reconcile=receipt)


def test_submit_return_is_not_proof_and_two_instances_cannot_submit_twice(tmp_path):
    path = tmp_path / "operations.sqlite3"
    entered, release = Event(), Event()
    calls = []
    def submit(op):
        calls.append(op.operation_id)
        entered.set()
        assert release.wait(5)
        return receipt(op)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(ops.Ledger(path).execute, "draft-1", **SCOPE, submit=submit, reconcile=lambda op: None)
        assert entered.wait(5)
        try:
            with pytest.raises(ops.OperationUncertain):
                ops.Ledger(path).execute("draft-1", **SCOPE, submit=lambda op: pytest.fail("concurrent duplicate"), reconcile=lambda op: None)
        finally:
            release.set()
        with pytest.raises(ops.OperationUncertain):
            pending.result(timeout=5)
    assert calls == ["draft-1"]
    assert ops.Ledger(path).get("draft-1").state == "uncertain"


def test_failed_durable_claim_and_corrupt_ledger_fail_closed(tmp_path):
    path = tmp_path / "operations.sqlite3"
    ledger = ops.Ledger(path)
    ledger.prepare("draft-1", **SCOPE)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TRIGGER fail_claim BEFORE UPDATE ON operations BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END")
    with pytest.raises(ops.LedgerUnavailable):
        ledger.execute("draft-1", **SCOPE, submit=lambda op: pytest.fail("write was not durable"), reconcile=receipt)
    assert ledger.get("draft-1").state == "prepared"
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER fail_claim")
        db.execute("CREATE TRIGGER fail_confirm BEFORE UPDATE ON operations WHEN NEW.state='confirmed' BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END")
    submitted = []
    with pytest.raises(ops.LedgerUnavailable):
        ledger.execute("draft-1", **SCOPE, submit=lambda op: submitted.append(op.operation_id), reconcile=receipt)
    assert ledger.get("draft-1").state == "submitted"
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER fail_confirm")
    assert ops.Ledger(path).execute("draft-1", **SCOPE, submit=lambda op: pytest.fail("failed receipt write must not resubmit"), reconcile=receipt)
    assert submitted == ["draft-1"]
    corrupt = tmp_path / "corrupt.sqlite3"
    corrupt.write_bytes(b"not a database")
    with pytest.raises(ops.LedgerUnavailable):
        ops.Ledger(corrupt).execute("draft-1", **SCOPE, submit=lambda op: pytest.fail("corrupt ledger"), reconcile=receipt)
    assert corrupt.read_bytes() == b"not a database"


@pytest.mark.parametrize("damage", ["truncate", "drop_table", "empty_existing"])
def test_existing_missing_schema_never_becomes_a_fresh_ledger(tmp_path, damage):
    path = tmp_path / "operations.sqlite3"
    ledger = ops.Ledger(path)
    if damage == "empty_existing":
        path.touch()
    else:
        with pytest.raises(ops.OperationUncertain):
            ledger.execute("draft-1", **SCOPE, submit=lambda op: None, reconcile=lambda op: None)
        if damage == "truncate":
            path.write_bytes(b"")
        else:
            with sqlite3.connect(path) as db:
                db.execute("DROP TABLE operations")
    before = path.read_bytes()
    with pytest.raises(ops.LedgerUnavailable):
        ops.Ledger(path).execute("draft-1", **SCOPE, submit=lambda op: pytest.fail("lost history must not permit submit"), reconcile=receipt)
    assert path.read_bytes() == before, "must not repair/reset a damaged existing database"


def test_concurrent_first_use_initializes_once_and_only_submits_once(tmp_path, monkeypatch):
    path = tmp_path / "operations.sqlite3"
    start = Barrier(4)
    initializing = Barrier(4)
    create = ops.Ledger._create
    def simultaneous_create(self):
        initializing.wait(timeout=5)  # Force all workers to observe an absent DB.
        return create(self)
    monkeypatch.setattr(ops.Ledger, "_create", simultaneous_create)
    calls = []
    def execute():
        start.wait(timeout=5)
        return ops.Ledger(path).execute("draft-1", **SCOPE, submit=lambda op: calls.append(op.operation_id), reconcile=receipt)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: execute(), range(4)))
    assert calls == ["draft-1"]
    assert all(r == results[0] for r in results)


@pytest.mark.parametrize("phase", ["submit", "reconcile"])
def test_adapter_exception_preserves_unknown_state_for_later_reconciliation(tmp_path, phase):
    ledger = ops.Ledger(tmp_path / "operations.sqlite3")
    def failed(op):
        raise TimeoutError("fake adapter timeout")
    with pytest.raises(TimeoutError):
        ledger.execute("draft-1", **SCOPE, submit=failed if phase == "submit" else lambda op: None,
                       reconcile=failed if phase == "reconcile" else receipt)
    assert ledger.get("draft-1").state == "uncertain"
    assert ledger.execute("draft-1", **SCOPE, submit=lambda op: pytest.fail("duplicate"), reconcile=receipt)


def test_context_requires_frozen_revision_and_reports_unknown_without_retry(tmp_path, monkeypatch):
    from farm.context import DeviceContext, StepFailed
    monkeypatch.setattr(ops, "OPERATIONS_FILE", tmp_path / "operations.sqlite3")
    logs = []
    ctx = DeviceContext("synthetic-no-hardware", logger=logs.append)
    args = {"account_id": SCOPE["account_id"], "payload": SCOPE["payload"], "submit": lambda op: None, "reconcile": lambda op: None}
    with pytest.raises(StepFailed, match="верси"):
        ctx.operation("draft-1", **args)
    assert not (tmp_path / "operations.sqlite3").exists()
    ctx._execution_scenarios = SimpleNamespace(bundle_revision="accepted-bundle")
    with pytest.raises(StepFailed, match="неизвест"):
        ctx.operation("draft-1", **args)
    result = ctx.operation("draft-1", **(args | {"submit": lambda op: pytest.fail("unknown retry"), "reconcile": receipt}))
    assert result.revision == "accepted-bundle"
    assert logs == ["Операция подтверждена квитанцией собственной платформы."]
