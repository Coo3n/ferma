"""Screen outcome proof must come from the accepted assertion, never green status."""
import json
from types import SimpleNamespace

import pytest
from farm import config, execution, scenarios
from farm.devices import runner as R
from farm.recorder import save, steps
from farm.report import render_html

EXPECTED = {'kind': 'wait', 'args': {'timeout': 20, 'on_fail': 'fail'},
            'any': ['text="Done", packageName="com.example.app"']}

@pytest.fixture
def accepted(tmp_path, monkeypatch):
    source = tmp_path / 'scenarios'
    source.mkdir()
    monkeypatch.setattr(config, 'SCENARIOS_DIR', source)
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path / 'artifacts')
    scenarios._cache.clear()
    def make(items=None):
        save.save('demo', {'name': 'Demo', 'watch_popups': False}, {},
                  steps.normalize_steps(items if items is not None else [EXPECTED]), overwrite=True)
        return R.Job('proof', 'demo', 'Demo', 'synthetic', 'Phone', {},
                     _scenario=execution.freeze(scenarios.get('demo')))
    monkeypatch.setattr(R.registry, 'get', lambda s: SimpleNamespace(rest=''))
    monkeypatch.setattr(R.registry, 'acquire', lambda *a: True)
    monkeypatch.setattr(R.registry, 'release', lambda *a: None)
    monkeypatch.setattr(R.control, 'clear_logcat', lambda *a: None)
    monkeypatch.setattr(R.compatibility_environment, 'capture_run_environment', lambda *a: None)
    monkeypatch.setattr(R.compatibility_environment, 'seal_run_environment', lambda *a: None)
    monkeypatch.setattr(R, '_collect_failure_artifacts', lambda *a: None)
    monkeypatch.setattr(R, '_record_failure', lambda *a: None)
    monkeypatch.setattr(R.DeviceContext, '_wait_features', lambda self, features, timeout: True)
    yield make
    scenarios._cache.clear()


def test_real_recorded_assertion_confirms_frozen_screen_only(accepted):
    job = accepted()
    accepted([{'kind': 'sleep', 'args': {'seconds': 0}}])
    R._execute(job)
    result = job.to_dict()['expected_outcome']
    assert result['state'] == 'confirmed'
    assert result['scope'] == 'screen'
    assert result['text'] == 'Done' and result['package'] == 'com.example.app'
    assert result['step_index'] == 0
    report = json.loads((config.ARTIFACTS_DIR / job.id / 'report.json').read_text())
    assert report['expected_outcome'] == result
    assert 'Ожидаемый экран подтверждён' in render_html(report, {})


def test_passed_status_and_timeline_do_not_manufacture_proof(accepted):
    job = accepted()
    job.status, job.finished_at = 'passed', 10
    job.step_total, job.timeline = 1, [{'i': 0, 'status': 'ok'}]
    assert job.to_dict()['expected_outcome']['state'] == 'not_confirmed'


@pytest.mark.parametrize('change', [
    {'start_step': 1}, {'stop_step': 1}, {'operator_actions': [{'action': 'retry'}]},
    {'review_flags': ['fallback']}, {'review_flags': ['budget_exhausted']},
    {'timeline': [{'i': 0, 'status': 'skipped'}]},
    {'timeline': [{'i': 0, 'status': 'blind'}]},
    {'timeline': [{'i': 0, 'status': 'ok', 'degraded': True}]},
])
def test_dirty_or_partial_runs_never_confirm(accepted, change):
    job = accepted()
    R._execute(job)
    for key, value in change.items():
        setattr(job, key, value)
    assert job.to_dict()['expected_outcome']['state'] == 'not_confirmed'


def test_finished_inside_assertion_does_not_confirm(accepted, monkeypatch):
    job = accepted()
    def stop(*args):
        raise R.Finished('early')
    monkeypatch.setattr(R.DeviceContext, '_wait_features', stop)
    R._execute(job)
    assert job.status == 'passed'
    assert job.to_dict()['expected_outcome']['state'] == 'not_confirmed'


def test_absent_expectation_and_legacy_are_distinct(accepted):
    job = accepted([{'kind': 'sleep', 'args': {'seconds': 0}}])
    assert job.to_dict()['expected_outcome']['state'] == 'not_requested'
    legacy = R.Job('old', 'demo', 'Demo', 'synthetic', 'Phone', {}, status='passed')
    assert legacy.to_dict()['expected_outcome']['state'] == 'unknown'
    assert 'Недостаточно данных' in render_html({'status': 'passed'}, {})


def test_failed_assertion_never_confirms(accepted, monkeypatch):
    job = accepted()
    def missing(*args):
        raise R.StepFailed('expected screen absent')
    monkeypatch.setattr(R.DeviceContext, '_wait_features', missing)
    R._execute(job)
    assert job.status == 'failed'
    assert job.to_dict()['expected_outcome']['state'] == 'not_confirmed'


def test_unverified_frozen_recipe_is_unknown(accepted):
    job = accepted()
    job._scenario.execution_recipe['code_sha256'] = 'mismatched'
    other = R.Job('other', 'demo', 'Demo', 'synthetic', 'Phone', {}, _scenario=job._scenario)
    assert other.to_dict()['expected_outcome']['state'] == 'unknown'


def test_full_assertion_is_required_not_just_text(accepted, monkeypatch):
    from farm import expected_outcome
    job = accepted()
    job.step_index = 0
    wait = expected_outcome.observe_wait(job, lambda *args, **kwargs: None)
    wait([{'text': 'Done'}], timeout=20)
    job.status, job.finished_at, job._execution_returned = 'passed', 10, True
    job.timeline = [{'i': 0, 'status': 'ok'}]
    assert job.to_dict()['expected_outcome']['state'] == 'not_confirmed'
    wait([{'text': 'Done', 'packageName': 'com.example.app'}], timeout=20)
    assert job.to_dict()['expected_outcome']['state'] == 'confirmed'


def test_report_escapes_expected_screen_text():
    html = render_html({'expected_outcome': {'state': 'not_confirmed', 'text': '<script>alert(1)</script>',
                                          'package': 'com.example.app'}}, {})
    assert '<script>' not in html and '&lt;script&gt;' in html


@pytest.mark.parametrize('failure', ['wait', 'before_tap', 'during_tap'])
def test_failure_coordinate_belongs_only_to_current_tap(accepted, monkeypatch, failure):
    first = {'kind': 'tap', 'args': {'x': 0.425, 'y': 0.2113}}
    second = {'kind': 'tap', 'args': {'x': 0.6, 'y': 0.7}}
    job = accepted([first, EXPECTED if failure == 'wait' else second])

    def tap(ctx, x, y):
        if x == 0.6 and failure == 'before_tap':
            raise R.StepFailed('failed before a tap')
        ctx.last_tap = (x, y)
        if x == 0.6:
            raise R.StepFailed('failed while tapping')

    def wait(ctx, features, timeout):
        raise R.StepFailed('expected screen absent')

    monkeypatch.setattr(R.DeviceContext, 'tap', tap)
    monkeypatch.setattr(R.DeviceContext, '_wait_features', wait)
    R._execute(job)
    assert job.status == R.FAILED
    report = json.loads((config.ARTIFACTS_DIR / job.id / 'report.json').read_text())
    for entry in (job.timeline[-1], report['steps'][-1]):
        assert entry['i'] == 1 and entry['status'] == 'failed'
        if failure == 'during_tap':
            assert entry['tap'] == [0.6, 0.7]
        else:
            assert 'tap' not in entry
