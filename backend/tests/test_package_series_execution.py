"""Full queue/barrier paths use actual persistence and reports, no phone I/O."""
import json
from pathlib import Path
import queue

from farm import config, scenarios
from farm.devices import runner as R
from farm.task_package_store import TaskPackageStore
from test_package_series_service import accepted_series, POLICY
from test_task_packages import service


def test_real_worker_stops_at_three_confirmed_failures_and_preserves_196_rows(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    assets = Path(sc.path).with_name('sample_assets')
    assets.mkdir()
    (assets / 'recipe.json').write_text(json.dumps({'code_sha256': sc.sha256, 'steps': [
        {'kind': 'click', 'selector': {'call': 'click', 'args': 'text="Continue"', 'fallbacks': []}}]}))
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_PER_DEVICE', 250)
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 500)
    accepted, batch = accepted_series(svc, runner, count=200)
    runner.WORKER_IDLE = 0.001
    executed = []
    def execute(value):
        executed.append(value.id)
        if value._package_service is None:
            value.status = R.PASSED
            value.finished_at = 100
            return
        svc.before_scenario(value)
        value.status = R.FAILED
        value.finished_at = 100 + len(executed)
        value.error = 'StepFailed: цель не найдена ни одним слоем'
        value.timeline = [{'i': 0, 'status': 'failed', 'degraded': False}]
        root = config.ARTIFACTS_DIR / value.id
        root.mkdir(parents=True)
        (root / 'report.json').write_text(json.dumps({
            'job': value.id, 'status': value.status, 'serial': value.serial,
            'finished_at': value.finished_at, 'error': value.error,
            'execution_revision': value._scenario.execution_revision,
            'execution_bundle_revision': value._scenario.execution_bundle_revision,
            'operator_actions': [], 'review_flags': [], 'steps': value.timeline,
        }))
    monkeypatch.setattr(R, '_execute', execute)
    other = R.Job(id='another-series', scenario_key='sample', scenario_name='Other',
                  serial='A', device_name='A', params={}, batch='other')
    runner.submit_rows([other], lambda: None)
    runner._worker('A', runner._queues['A'])
    assert executed == [row['id'] for row in batch['jobs'][:3]] + [other.id]
    detail = svc.get(accepted['package_id'])
    assert sum(row['status'] == 'passed' for row in detail['rows']) == 1
    assert sum(row['status'] == 'failed' for row in detail['rows']) == 3
    assert sum(row['status'] == 'parked' for row in detail['rows']) == 196
    guard = next(item for item in detail['series'] if item['parked_count'])
    assert guard['confirmed_failure_count'] == 3 and guard['reason'] == 'repeat_failure'
    assert guard['parked_count'] == 196 and guard['can_continue']
    # Parked work has a known not-started state; it is not an unknown outcome.
    assert detail['execution_summary']['unknown_rows'] == 0
    assert detail['execution_summary']['attention_rows'] == 199
    assert detail['execution_summary']['active_rows'] == 0
    assert [row['job_id'] for row in detail['rows'][4:]] == [row['id'] for row in batch['jobs'][3:]]


def test_accepted_python_side_effect_occurs_only_after_restored_attempt_barrier(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    marker = tmp_path / 'imported.txt'
    path = Path(sc.path)
    path.write_text(path.read_text() + '\nfrom pathlib import Path\nPath(' + repr(str(marker)) + ').write_text("imported")\n')
    loaded = scenarios._load_file(path)
    monkeypatch.setattr(scenarios, 'get', lambda key: loaded if key == 'sample' else None)
    accepted, batch = accepted_series(svc, runner, count=4)
    marker.unlink()
    fresh_runner = R.Runner()
    monkeypatch.setattr(fresh_runner, '_queue_for', lambda serial: fresh_runner._queues.setdefault(serial, queue.Queue()))
    fresh = module.TaskPackages(TaskPackageStore(tmp_path / 'packages.sqlite3'), fresh_runner)
    assert not marker.exists() and not fresh_runner._queues
    detail = fresh.get(accepted['package_id'])
    guard = next(g for g in detail['series'] if g['parked_count'])
    assert guard['reason'] == 'restart' and guard['parked_count'] == 3
    request = {'manifest_revision': detail['manifest_revision'], 'scope': guard['scope'],
               'expected_generation': guard['generation'], 'command_id': 'continue-after-restart'}
    result = fresh.series_continue(detail['package_id'], request)
    assert not marker.exists()
    assert fresh.series_continue(detail['package_id'], request) == result
    assert not marker.exists()
    first = fresh_runner.get(result['job_ids'][0])
    restore = fresh.bundle_store.restore
    def observed_restore(*args):
        saved = next(a for a in fresh.store.get(detail['package_id'])[3] if a['job_id'] == first.id)
        assert saved['phase'] == 'preparing' and saved['status'] == 'running'
        assert not marker.exists()
        return restore(*args)
    monkeypatch.setattr(fresh.bundle_store, 'restore', observed_restore)
    assert fresh.before_job(first) == 'start'
    assert marker.read_text() == 'imported'
    assert len(fresh.store.get(detail['package_id'])[3]) == 4
