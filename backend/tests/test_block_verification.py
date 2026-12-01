"""Durable evidence is exact, bounded and never contains execution input."""
import importlib
import json
from types import SimpleNamespace

import pytest
from farm import block_catalog, config, execution, scenarios
from farm.devices import runner as R
from farm.recorder import save, steps


@pytest.fixture
def library(tmp_path, monkeypatch):
    source = tmp_path / 'scenarios'
    source.mkdir()
    monkeypatch.setattr(config, 'SCENARIOS_DIR', source)
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path / 'data')
    from farm import block_verification as store
    monkeypatch.setattr(store, '_path', lambda: config.DATA_DIR / 'block_verification.json')
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path / 'artifacts')
    scenarios._cache.clear()
    save.save('demo', {'name': 'Demo', 'watch_popups': False}, {},
              [steps.normalize_step({'kind': 'sleep', 'args': {'seconds': 0}})])
    yield source
    scenarios._cache.clear()


def completed():
    job = R.Job('clean', 'demo', 'Demo', 'synthetic', 'Phone', {'password': 'NEVER-PERSIST'})
    job._scenario = execution.freeze(scenarios.get('demo'))
    job.status, job.finished_at = R.PASSED, 10
    job.step_total, job.timeline = 1, [{'i': 0, 'status': 'ok'}]
    return job


def item():
    return next(b for b in block_catalog.catalog() if b['key'] == 'demo')


def test_terminal_hook_survives_restart_and_bundle_change(library, tmp_path):
    job = completed()
    job.timeline[0]['open'] = 1
    R._finish_timeline(job, tmp_path)
    assert item()['verification']['state'] == 'verified'
    from farm import block_verification as store
    importlib.reload(store)
    assert item()['verification']['job_id'] == 'clean'
    raw = store._path().read_text()
    assert 'NEVER-PERSIST' not in raw and 'timeline' not in raw and 'password' not in raw
    assert set(json.loads(raw)['records'][0]) == {'scenario_key', 'execution_bundle_revision', 'job_id', 'finished_at', 'serial'}
    (library / 'demo_assets' / 'new.txt').write_text('changed dependency')
    assert item()['verification']['state'] == 'unverified'
    (library / 'demo.py').unlink()
    assert not any(b['key'] == 'demo' for b in block_catalog.catalog())


@pytest.mark.parametrize('change', [
    {'status': 'failed'}, {'status': 'held'}, {'finished_at': None}, {'error': 'failure'},
    {'step_total': 0, 'timeline': []}, {'timeline': []}, {'start_step': 1}, {'stop_step': 1},
    {'operator_actions': [{'action': 'retry'}]}, {'review_flags': ['fallback']},
    {'timeline': [{'i': 0, 'status': 'blind'}]}, {'timeline': [{'i': 0, 'status': 'ok', 'degraded': True}]},
])
def test_incomplete_or_assisted_not_saved(library, tmp_path, change):
    job = completed()
    for key, value in change.items(): setattr(job, key, value)
    R._finish_timeline(job, tmp_path)
    assert item()['verification']['state'] == 'unverified'


def test_missing_recorded_tracking_cannot_verify_in_memory(library):
    job = completed()
    job.step_total, job.timeline = 0, []
    result = next(b for b in block_catalog.catalog([job.to_dict(with_log=True)]) if b['key'] == 'demo')
    assert result['verification']['state'] == 'unverified'


def test_disk_error_does_not_fail_execution_or_claim_persistence(library, tmp_path, monkeypatch):
    from farm import block_verification as store
    job = completed()
    def fail(*args): raise OSError('disk full')
    monkeypatch.setattr(store.os, 'replace', fail)
    R._finish_timeline(job, tmp_path)
    assert job.status == 'passed'
    assert item()['verification']['state'] == 'unverified'
    assert not list(config.DATA_DIR.glob('*.tmp'))


def test_bounded_records_keep_latest_and_reject_corrupt_file(library, monkeypatch):
    from farm import block_verification as store
    monkeypatch.setattr(store, 'MAX_RECORDS', 3)
    job = completed()
    for i in range(5):
        job._scenario.execution_bundle_revision = f'{i:064x}'
        job.id, job.finished_at = f'job-{i}', i + 1
        assert store.record_completed(job)
    assert {r['job_id'] for r in store.load()} == {'job-2', 'job-3', 'job-4'}
    job.id, job.finished_at = 'older', 1
    assert store.record_completed(job)
    assert {r['job_id'] for r in store.load()} == {'job-2', 'job-3', 'job-4'}
    store._path().write_text('{bad json')
    assert store.load() == []
    store._path().write_bytes(b'x' * (store.MAX_BYTES + 1))
    assert store.load() == []


def test_actual_runner_completion_records_without_device(library, monkeypatch):
    monkeypatch.setattr(R.registry, 'get', lambda s: SimpleNamespace(rest=''))
    monkeypatch.setattr(R.registry, 'acquire', lambda *a: True)
    monkeypatch.setattr(R.registry, 'release', lambda *a: None)
    monkeypatch.setattr(R.control, 'clear_logcat', lambda *a: None)
    job = completed()
    job.status, job.finished_at, job.timeline, job.step_total = R.QUEUED, None, [], 0
    R._execute(job)
    assert job.status == R.PASSED, job.error
    assert item()['verification']['state'] == 'verified'


def test_frozen_recipe_not_later_saved_recipe_controls_completion(library, tmp_path):
    job = completed()
    original = (library / 'demo.py').read_bytes()
    recipe = library / 'demo_assets' / 'recipe.json'
    original_recipe = recipe.read_bytes()
    save.save('demo', {'name': 'Demo', 'watch_popups': False}, {},
              [steps.normalize_step({'kind': 'sleep', 'args': {'seconds': 0}})] * 2, overwrite=True)
    R._finish_timeline(job, tmp_path)
    assert item()['verification']['state'] == 'unverified'
    (library / 'demo.py').write_bytes(original)
    recipe.write_bytes(original_recipe)
    scenarios.invalidate('demo')
    assert item()['verification']['state'] == 'verified'


def test_missing_verified_line_map_is_not_saved(library, tmp_path):
    job = completed()
    job._scenario.execution_recipe['code_sha256'] = 'incorrect'
    R._finish_timeline(job, tmp_path)
    assert item()['verification']['state'] == 'unverified'


def test_package_snapshot_release_does_not_erase_saved_evidence(library, tmp_path):
    job = completed()
    R._finish_timeline(job, tmp_path)
    job._package_bundle_revision = job._scenario.execution_bundle_revision
    job._scenario = None
    from farm import block_verification as store
    assert not store.record_completed(job)  # No fresh fullness proof after release.
    assert item()['verification']['state'] == 'verified'


@pytest.mark.parametrize('exhausted', [True, False])
def test_nested_budget_stop_is_partial_but_explicit_finish_keeps_success(library, monkeypatch, exhausted):
    from farm import block_verification, budget, compatibility_matrix, task_packages
    meta = {'name': 'Fixture', 'watch_popups': False}
    child = ([{'kind': 'budget', 'args': {'name': 'fixture', 'limit': 1}},
              {'kind': 'sleep', 'args': {'seconds': 0}}] if exhausted else
             [{'kind': 'finish', 'args': {}}])
    save.save('child', meta, {}, [steps.normalize_step(step) for step in child])
    save.save('demo', meta, {}, [steps.normalize_step({'kind': 'call', 'args': {'scenario': 'child'}})],
              overwrite=True)
    monkeypatch.setattr(R.registry, 'get', lambda serial: SimpleNamespace(rest=''))
    monkeypatch.setattr(R.registry, 'acquire', lambda *args: True)
    monkeypatch.setattr(R.registry, 'release', lambda *args: None)
    monkeypatch.setattr(R.control, 'clear_logcat', lambda *args: None)
    monkeypatch.setattr(budget, 'take', lambda *args: (False, 1))
    job = completed()
    job.params, job.account_bindings = {}, []
    job.status, job.finished_at, job.timeline, job.step_total = R.QUEUED, None, [], 0
    R._execute(job)
    assert job.status == R.PASSED, job.error
    # The outer call was visited in both cases; this alone cannot prove fullness.
    assert job.step_total == 1 and job.timeline[0]['status'] == 'ok'
    assert item()['verification']['state'] == ('unverified' if exhausted else 'verified')
    assert bool(block_verification.load()) is not exhausted
    assert task_packages.package_clean_trial(job) is not exhausted
    report = json.loads((config.ARTIFACTS_DIR / job.id / 'report.json').read_text())
    assert ('budget_exhausted' in report['review_flags']) is exhausted
    matrix = compatibility_matrix.build_matrix(
        scenarios.get('demo'), job._scenario.execution_bundle_revision,
        [SimpleNamespace(serial=job.serial, name='Fixture', online=True)],
        [job.to_dict(with_log=True)], {})
    assert matrix['rows'][0]['state'] == ('partial' if exhausted else 'clean')
