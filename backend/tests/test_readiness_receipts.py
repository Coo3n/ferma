"""Durable diagnostic evidence, synthetic server results and no device actions."""
from datetime import datetime, timezone
import time
import pytest
from farm.environment_requirements import EnvironmentRequirements, evaluate_requirements
from farm.readiness_receipts import ReceiptStore
from test_task_packages import service, payload


def observed(requirements, serials=('A',), *, age=0, sdk=34):
    now = time.time()
    stamp = datetime.fromtimestamp(now-age-.001, timezone.utc).isoformat()
    return {'checked_at': datetime.fromtimestamp(now, timezone.utc).isoformat(), 'devices': {
        serial: {'status':'measured', 'checked_at':stamp, 'age_ms':age*1000,
                 'history':{'report_id':'server-report'}, 'report':{'os':{'sdk':sdk}},
                 'requirements_check':evaluate_requirements(requirements, {'os':{'sdk':sdk}, 'checked_at':stamp}, now=now)}
        for serial in serials}}


def command(svc, p, req, receipt, cid='accept'):
    return {'preview_id':p['preview_id'], 'preview_revision':p['preview_revision'],
            'trial_row_id':p['rows'][0]['row_id'], 'command_id':cid,
            'requirements':req.model_dump(by_alias=True, exclude_none=True), 'readiness_receipt_id':receipt}


def test_receipt_server_scope_staleness_and_bounds(tmp_path, monkeypatch):
    import farm.readiness_receipts as module
    store = ReceiptStore(tmp_path/'receipts.sqlite3')
    req = EnvironmentRequirements(schema=1, min_api=33)
    source = observed(req)
    receipt = store.save(source, req)
    source['devices']['A']['requirements_check']['checks'][0]['observed'] = 999
    current = store.resolve(receipt, ['A'], req.revision)
    assert current['status'] == 'recorded' and current['devices']['A']['requirements_check']['checks'][0]['observed'] == 34
    assert store.resolve(receipt, ['B'], req.revision)['reason'] == 'scope_mismatch'
    assert store.resolve(receipt, ['A'], 'changed')['reason'] == 'requirements_mismatch'
    assert store.resolve('forged', ['A'], req.revision)['reason'] == 'receipt_unavailable'
    old = store.save(observed(req, age=31), req)
    assert store.resolve(old, ['A'], req.revision)['devices']['A']['requirements_check']['status'] == 'unknown'
    monkeypatch.setattr(module, 'MAX_RECEIPTS', 2)
    store.save(observed(req), req)
    assert store.resolve(receipt, ['A'], req.revision)['reason'] == 'receipt_unavailable'
    assert ReceiptStore(store.path).resolve(old, ['A'], req.revision)['status'] == 'recorded'


def test_package_freezes_rules_and_evidence_atomic_idempotent_restart(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    req = EnvironmentRequirements(schema=1, min_api=35)
    receipt = svc.receipts.save(observed(req, ('A','B')), req)
    p = svc.preview(payload('phone;text;count\nA;one;1\nB;two;2'))
    body = command(svc, p, req, receipt)
    body['readiness_evidence'] = {'devices':{'A':{'status':'matched','sdk':999}}}
    accepted = svc.accept(body)
    detail = svc.get(accepted['package_id'])
    evidence = detail['readiness_history'][0]
    assert detail['requirements_revision'] == req.revision
    assert detail['requirements'] == req.model_dump(by_alias=True, exclude_none=True)
    assert evidence['command_id'] == 'accept' and evidence['manifest_revision'] == detail['manifest_revision']
    assert evidence['row_ids'] == [p['rows'][0]['row_id']] and evidence['serials'] == ['A']
    assert evidence['checked_serials'] == ['A','B']
    assert evidence['devices']['A']['requirements_check']['status'] == 'mismatch'
    assert evidence['devices']['A']['requirements_check']['checks'][0]['observed'] == 34
    assert detail['rows'][0]['attempts'][0]['readiness_evidence'] == {'command_id':'accept', 'receipt_id':receipt}
    from farm.task_package_store import TaskPackageStore
    from farm.devices.runner import Runner
    recovered = module.TaskPackages(TaskPackageStore(svc.store.path), Runner())
    monkeypatch.setattr(recovered.receipts, 'resolve', lambda *args: pytest.fail('idempotent replay re-resolved evidence'))
    assert recovered.accept(body) == accepted
    restored = recovered.get(accepted['package_id'])
    assert restored['readiness_history'] == [evidence]
    assert restored['rows'][0]['status'] == 'unknown'
    assert not restored['can_retry']


def test_original_cached_age_future_timestamp_and_stale_replay(tmp_path, monkeypatch):
    import farm.readiness_receipts as module
    req = EnvironmentRequirements(schema=1, min_api=33)
    store = ReceiptStore(tmp_path/'receipts.sqlite3')
    source = observed(req, age=29)
    now = time.time()
    receipt = store.save(source, req)
    monkeypatch.setattr(module.time, 'time', lambda: now+2)
    result = store.resolve(receipt, ['A'], req.revision)['devices']['A']
    assert result['source_requirements_check']['status'] == 'matched'
    assert result['requirements_check']['status'] == 'unknown'
    assert result['requirements_check']['checks'][0]['reason'] == 'stale_observation'
    assert result['age_ms'] >= 30000 and not result['observation_fresh']
    assert result['source_age_ms'] == 29000
    monkeypatch.setattr(module.time, 'time', lambda: now+3700)
    assert store.resolve(receipt, ['A'], req.revision)['reason'] == 'receipt_unavailable'
    monkeypatch.setattr(module.time, 'time', lambda: now-1)
    assert store.resolve(receipt, ['A'], req.revision)['reason'] == 'receipt_unavailable'


def test_start_retry_separate_snapshots_and_original_idempotent_response(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    req = EnvironmentRequirements(schema=1, min_api=33)
    p = svc.preview(payload('phone;text;count\nA;one;1\nB;two;2'))
    receipt = svc.receipts.save(observed(req, ('A','B')), req)
    accepted = svc.accept(command(svc,p,req,receipt))
    pid, revision = accepted['package_id'], accepted['manifest_revision']
    trial = runner.get(accepted['jobs'][0]['id'])
    svc.before_job(trial); svc.before_scenario(trial)
    trial.status='passed'; trial.finished_at=1; svc.job_done(trial)
    # Broad receipt is not allowed to stand in for the exact continuation scope.
    start = svc.command(pid, 'start', {'manifest_revision':revision, 'command_id':'start', 'readiness_receipt_id':receipt})
    detail = svc.get(pid)
    assert detail['readiness_history'][1]['reason'] == 'scope_mismatch'
    second = runner.get(start['jobs'][0]['id'])
    svc.before_job(second); second.status='failed'; svc.job_done(second)
    retry_receipt = svc.receipts.save(observed(req, ('B',), age=31), req)
    body = {'manifest_revision':revision, 'command_id':'retry', 'readiness_receipt_id':retry_receipt}
    retried = svc.command(pid, 'retry-failed', body)
    history = svc.get(pid)['readiness_history']
    assert [h['mode'] for h in history] == ['accept','start','retry-failed']
    assert history[2]['devices']['B']['requirements_check']['status'] == 'unknown'
    assert history[2]['row_ids'] == [p['rows'][1]['row_id']]
    with svc.receipts.connect() as db:
        db.execute('DELETE FROM receipts')
    assert svc.command(pid, 'retry-failed', body) == retried
    assert len(runner.jobs) == 3
    assert svc.get(pid)['readiness_history'] == history
    monkeypatch.setattr(svc.store, 'readiness_history', lambda *_: pytest.fail('list loaded history'))
    assert 'readiness_history' not in svc.list()[0]


def test_claim_failure_rolls_back_evidence_and_does_not_enqueue(tmp_path, monkeypatch):
    import sqlite3
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    req = EnvironmentRequirements(schema=1,min_api=33)
    receipt = svc.receipts.save(observed(req), req)
    p = svc.preview(payload('phone;text;count\nA;one;1'))
    with svc.store.connect() as db:
        db.execute("CREATE TRIGGER reject_command BEFORE INSERT ON commands BEGIN SELECT RAISE(ABORT, 'synthetic disk failure'); END")
    with pytest.raises(sqlite3.IntegrityError):
        svc.accept(command(svc,p,req,receipt))
    assert not runner.jobs and svc.store.package_count() == 0
    with svc.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM attempts').fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM readiness_evidence').fetchone()[0] == 0


def test_limits_corruption_storage_failure_and_legacy_no_gate(tmp_path, monkeypatch):
    import farm.readiness_receipts as module
    import farm.task_package_store as store_module
    svc, runner, sc, package_module = service(tmp_path, monkeypatch)
    req = EnvironmentRequirements(schema=1,min_api=33)
    receipt = svc.receipts.save(observed(req), req)
    with svc.receipts.connect() as db:
        db.execute('UPDATE receipts SET data=? WHERE id=?', ('bad json',receipt))
    assert svc.receipts.resolve(receipt,['A'],req.revision)['reason'] == 'storage_unavailable'
    monkeypatch.setattr(module, 'MAX_RECEIPT_BYTES', 5)
    with pytest.raises(ValueError):
        svc.receipts.save(observed(req),req)
    p = svc.preview(payload('phone;text;count\nA;one;1'))
    body = command(svc,p,req,None)
    monkeypatch.setattr(store_module, 'MAX_PACKAGE_EVIDENCE_BYTES', 1)
    accepted=svc.accept(body)
    history=svc.get(accepted['package_id'])['readiness_history']
    assert history[0]['reason'] == 'history_limit' and history[0]['devices'] == {}
    assert len(runner.jobs) == 1
    p = svc.preview(payload('phone;text;count\nA;two;1'))
    from test_task_packages import accept
    legacy=accept(svc,p,command='legacy')
    assert svc.get(legacy['package_id'])['requirements'] is None


def test_readiness_endpoint_persists_only_server_results(tmp_path, monkeypatch):
    from farm.api import device_capabilities as api
    req = EnvironmentRequirements(schema=1,min_api=33)
    store = ReceiptStore(tmp_path/'receipts.sqlite3')
    monkeypatch.setattr(api, 'receipt_store', lambda:store)
    monkeypatch.setattr(api.readiness_checker,'check',lambda *args,**kwargs:observed(req))
    body=api.ReadinessRequest.model_validate({'serials':['A'], 'requirements':{'schema':1,'min_api':33},
                                             'devices':{'A':{'sdk':999}},'receipt_id':'forged'})
    result=api.device_readiness(body)
    assert result['receipt_saved'] and result['requirements_revision']==req.revision
    assert store.resolve(result['receipt_id'],['A'],req.revision)['devices']['A']['report']['os']['sdk']==34
    monkeypatch.setattr(store,'save',lambda *args:(_ for _ in ()).throw(OSError('private-path')))
    failed=api.device_readiness(body)
    assert failed['receipt_id'] is None and not failed['receipt_saved']
    assert failed['devices']['A']['requirements_check']['status']=='matched'
    assert 'private-path' not in str(failed)
