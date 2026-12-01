"""Per-device proof survives restart without retaining execution input."""
import importlib
import json
from types import SimpleNamespace

import pytest
from farm import compatibility_matrix as matrix, config
from farm.devices import runner as R

REVISION = 'a' * 64
SC = SimpleNamespace(key='demo', name='Demo', recorded=False,
                     execution_bundle_revision=REVISION)
DEVICES = [SimpleNamespace(serial=s, name=s, online=True) for s in ('a', 'b')]


def completed(serial='a', **changes):
    job = R.Job('job-' + serial, 'demo', 'Demo', serial, serial, {'password': 'SECRET'})
    job._scenario = SC
    job.status, job.finished_at = R.PASSED, 100
    job.timeline, job.step_total = [{'i': 0, 'status': 'ok', 'detail': 'SECRET'}], 1
    for key, value in changes.items():
        setattr(job, key, value)
    return job


def store():
    from farm import device_run_evidence
    return device_run_evidence


def result(jobs=()):
    records, status = store().load()
    return matrix.build_matrix(SC, REVISION, DEVICES, jobs, {},
                               durable_records=records, storage_status=status)


def test_finish_survives_reload_and_preserves_device_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    R._finish_timeline(completed(), tmp_path)
    importlib.reload(store())
    data = result()
    assert [r['state'] for r in data['rows']] == ['clean', 'untested']
    assert data['evidence_storage'] == 'available'
    raw = store()._path().read_text()
    assert all(secret not in raw for secret in ('SECRET', 'params', 'timeline', 'password', 'detail'))


def test_new_failure_replaces_clean_and_live_newer_failure_wins(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    assert store().record_completed(completed())
    assert store().record_completed(completed(id='new-failure', status='failed', finished_at=200))
    assert store().record_completed(completed(id='old-pass', finished_at=50))
    assert result()['rows'][0]['state'] == 'failed'
    assert result()['rows'][0]['evidence']['job_id'] == 'new-failure'
    assert store().record_completed(completed(id='new-pass', finished_at=300))
    live = completed(id='live-failure', status='failed', finished_at=400).to_dict(with_log=True)
    assert result([live])['rows'][0]['state'] == 'failed'
    old_bundle = completed(finished_at=500)
    old_bundle._scenario = SimpleNamespace(**{**vars(SC), 'execution_bundle_revision': 'b' * 64})
    assert store().record_completed(old_bundle)
    assert result()['rows'][0]['evidence']['job_id'] == 'new-pass'


@pytest.mark.parametrize('changes,want', [
    ({'status': 'failed'}, 'failed'), ({'status': 'cancelled'}, 'partial'),
    ({'start_step': 1}, 'partial'), ({'stop_step': 1}, 'partial'),
    ({'review_flags': ['SECRET']}, 'partial'),
    ({'operator_actions': [{'secret': 'SECRET'}]}, 'partial'),
    ({'timeline': []}, 'partial'), ({'_scenario': None}, 'unknown'),
])
def test_incomplete_result_is_never_restored_as_clean(tmp_path, monkeypatch, changes, want):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    assert store().record_completed(completed(**changes))
    assert result()['rows'][0]['state'] == want


def test_missing_corrupt_and_write_failure_never_restore_old_success(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(store().time, 'time', lambda: 75)
    assert store().load() == ([], 'missing')
    assert not store()._path().exists()
    store()._path().write_text('{broken')
    assert result()['rows'][0]['state'] == 'untested'
    assert result()['evidence_storage'] == 'unavailable'
    assert store().record_completed(completed())
    def fail(*args):
        raise OSError('SECRET disk error')
    monkeypatch.setattr(store().os, 'replace', fail)
    assert not store().record_completed(completed(status='failed', finished_at=200))
    assert result()['rows'][0]['state'] == 'untested'
    importlib.reload(store())
    assert result()['rows'][0]['state'] == 'untested'


def test_retention_and_malformed_records_cannot_certify(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(store(), 'MAX_RECORDS', 2)
    for i in range(3):
        assert store().record_completed(completed(serial=str(i), finished_at=i + 1))
    records, status = store().load()
    assert {r['serial'] for r in records} == {'1', '2'}
    data = json.loads(store()._path().read_text())
    data['records'][0]['full_clean'] = 'true'
    store()._path().write_text(json.dumps(data))
    assert store().load() == ([], 'unavailable')


def test_queued_cancel_is_saved_before_package_cleanup(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    job = completed(status=R.QUEUED, finished_at=None)
    runner = R.Runner()
    runner.jobs[job.id] = job
    assert runner.cancel(job.id)
    assert result()['rows'][0]['state'] == 'partial'


def test_equal_timestamp_failure_cannot_be_masked_by_success(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    assert store().record_completed(completed())
    failed = completed(id='same-time-failure', status='failed')
    assert store().record_completed(failed)
    assert result()['rows'][0]['state'] == 'failed'
    assert result([completed().to_dict(with_log=True)])['rows'][0]['state'] == 'failed'


@pytest.mark.parametrize('restart_before_duplicate', [False, True])
def test_failed_cancel_write_blocks_old_duplicate_even_after_recovery(
        tmp_path, monkeypatch, restart_before_duplicate):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    old = completed()
    R._finish_timeline(old, tmp_path)
    with monkeypatch.context() as failure:
        def fail(*args):
            raise OSError('transient write failure')
        failure.setattr(store().os, 'replace', fail)
        R._package_done(completed(id='new-cancel', status='cancelled', finished_at=200))
    if restart_before_duplicate:
        importlib.reload(store())
    R._package_done(old)
    assert store().load() == ([], 'unavailable')
    # Another device can start fresh history without reviving this old success.
    assert store().record_completed(completed(serial='b', finished_at=300))
    importlib.reload(store())
    R._package_done(old)
    data = result()
    assert [r['state'] for r in data['rows']] == ['untested', 'clean']
    assert store().record_completed(completed(id='fresh', finished_at=400))
    assert result()['rows'][0]['evidence']['job_id'] == 'fresh'


def test_corrupt_history_rejects_preexisting_completion(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(store().time, 'time', lambda: 200)
    assert store().record_completed(completed())
    store()._path().write_text('{broken')
    assert not store().record_completed(completed())
    importlib.reload(store())
    assert store().load() == ([], 'unavailable')
    assert store().record_completed(completed(id='fresh', finished_at=300))
    assert result()['rows'][0]['evidence']['job_id'] == 'fresh'


def test_completion_after_corruption_was_observed_can_recover(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    now = [200]
    monkeypatch.setattr(store().time, 'time', lambda: now[0])
    store()._path().write_text('{broken')
    assert store().load() == ([], 'unavailable')
    now[0] = 300
    assert store().record_completed(completed(finished_at=250))
    assert result()['rows'][0]['state'] == 'clean'


def test_api_reloads_durable_proof_and_rechecks_changed_bundle(tmp_path, monkeypatch):
    import hashlib
    from farm import execution, scenarios
    from farm.api import compatibility_matrix as api
    from farm.capability_history import HistoryStore
    from farm.devices.registry import Device
    source = tmp_path / 'scenarios' / 'demo.py'
    source.parent.mkdir()
    source.write_text('def run(ctx):\n    pass\n')
    sc = scenarios.Scenario(key='demo', name='Demo', description='', params={},
                            path=str(source), mtime=0,
                            sha256=hashlib.sha256(source.read_bytes()).hexdigest())
    frozen = execution.freeze(sc)
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(api.scenarios, 'get', lambda key: sc)
    monkeypatch.setattr(api.registry, 'all', lambda: [Device(serial='a'), Device(serial='b')])
    monkeypatch.setattr(api, 'runner', R.Runner())
    monkeypatch.setattr(api, 'history_store', lambda: HistoryStore(tmp_path / 'profiles.sqlite3'))
    R._finish_timeline(completed(_scenario=frozen), tmp_path)
    importlib.reload(store())
    assert [row['state'] for row in api.scenario_compatibility('demo')['rows']] == ['clean', 'untested']
    (source.parent / 'helper.py').write_text('VERSION = 2\n')
    assert api.scenario_compatibility('demo')['rows'][0]['state'] == 'needs_recheck'
    store()._path().write_text('broken')
    response = api.scenario_compatibility('demo')
    assert response['evidence_storage'] == 'unavailable'
    assert response['rows'][0]['state'] == 'untested'


def test_recorded_fullness_uses_frozen_recipe(tmp_path, monkeypatch):
    from farm import execution, scenarios
    from farm.recorder import save, steps
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path / 'scenarios')
    config.SCENARIOS_DIR.mkdir()
    scenarios._cache.clear()
    try:
        save.save('demo', {'name': 'Demo', 'watch_popups': False}, {},
                  [steps.normalize_step({'kind': 'sleep', 'args': {'seconds': 0}})])
        frozen = execution.freeze(scenarios.get('demo'))
        # Missing tracking never proves a recorded run was full.
        assert store().record_completed(completed(_scenario=frozen, timeline=[], step_total=0))
        assert store().load()[0][0]['full_clean'] is False
        # A subsequent save must not change the frozen one-step completion proof.
        save.save('demo', {'name': 'Demo', 'watch_popups': False}, {},
                  [steps.normalize_step({'kind': 'sleep', 'args': {'seconds': 0}})] * 2, overwrite=True)
        assert store().record_completed(completed(_scenario=frozen, finished_at=200))
        assert store().load()[0][0]['full_clean'] is True
    finally:
        scenarios._cache.clear()
