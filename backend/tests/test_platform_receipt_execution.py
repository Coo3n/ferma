"""Real loopback HTTP + frozen runner: unknown outcomes never duplicate a draft."""
import json
from farm import config, scenarios, execution, operations
from farm.devices import runner as rn
from test_platform_receipts import service


def test_frozen_execution_reconciles_lost_response_and_retains_report(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path / 'scenarios')
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path / 'artifacts')
    monkeypatch.setattr(operations, 'OPERATIONS_FILE', tmp_path / 'operations.sqlite3')
    config.SCENARIOS_DIR.mkdir()
    monkeypatch.setattr(rn.registry, 'acquire', lambda *a: True)
    monkeypatch.setattr(rn.registry, 'release', lambda *a: None)
    monkeypatch.setattr(rn.control, 'clear_logcat', lambda *a: None)
    monkeypatch.setattr(rn.compatibility_environment, 'capture_run_environment', lambda *a: None)
    monkeypatch.setattr(rn.compatibility_environment, 'seal_run_environment', lambda *a: None)
    for name in ('_collect_failure_artifacts', '_mark_failed_step', '_record_failure'):
        monkeypatch.setattr(rn, name, lambda *a, **k: None)
    monkeypatch.setattr(rn, '_app_version', lambda _: None)
    from farm import block_verification, device_run_evidence
    monkeypatch.setattr(block_verification, 'record_completed', lambda _: None)
    monkeypatch.setattr(device_run_evidence, 'record_completed', lambda _: None)
    key='receipt_transport_execution'
    (config.SCENARIOS_DIR / (key+'.py')).write_text('''import os
from farm.platform_receipts import OwnTestPlatform
NAME = 'Receipt transport execution'
def run(ctx):
    adapter = OwnTestPlatform(os.environ['FARM_RECEIPT_TEST_URL'], 'test-only-token', allow_loopback_http=True, timeout=0.05)
    ctx.operation('draft:stable-test', account_id='account-test', payload={'title':'Test draft'}, submit=adapter.submit, reconcile=adapter.reconcile)
''')
    scenarios.invalidate(key)
    frozen = execution.freeze(scenarios.get(key))
    jobs=[]
    with service(post_delay=.2) as (base, remote):
        monkeypatch.setenv('FARM_RECEIPT_TEST_URL', base)
        for index in range(3):
            job=rn.Job(f"{index+1:012x}", key, frozen.name, 'TEST', 'Test phone', {}, _scenario=frozen)
            rn._execute(job)
            jobs.append(job)
        assert [j.status for j in jobs] == ['failed', 'passed', 'passed']
        assert [j.operations[0]['state'] for j in jobs] == ['uncertain', 'confirmed', 'confirmed']
        assert len(remote['posts']) == 1
        assert len(remote['gets']) == 1
        for job in jobs:
            saved=json.loads((config.ARTIFACTS_DIR / job.id / 'report.json').read_text())
            assert saved['operations'] == job.operations
            from farm.api.jobs import job_report
            assert job_report(job.id).status_code == 200
            assert 'test-only-token' not in json.dumps(saved)
            assert 'Test draft' not in json.dumps(saved['operations'])
    scenarios.invalidate(key)
