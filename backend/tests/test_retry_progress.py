"""Live retry observations on the real context/Job, without phone operations."""
import json
from types import SimpleNamespace

import pytest

from farm import context as C
from farm.devices import runner as R
from test_expected_outcome import accepted


class Clock:
    now = 100.0
    sleeps = None
    hook = None
    def __init__(self):
        self.sleeps = []
    def monotonic(self): return self.now
    def sleep(self, seconds):
        self.sleeps.append(seconds)
        if self.hook:
            self.hook()
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(C.time, 'monotonic', clock.monotonic)
    monkeypatch.setattr(C.time, 'time', clock.monotonic)
    monkeypatch.setattr(C.time, 'sleep', clock.sleep)
    return clock


def ctx():
    c = C.DeviceContext('fake', logger=lambda _: None)
    c.check_cancel = lambda: None
    return c


def job():
    return R.Job('retry-job', 'scenario', 'Scenario', 'fake', 'Phone', {}, status=R.RUNNING)


def bind(c, j):
    c.retry_note = R._retry_observer(j)


def progress(j):
    return j.to_dict().get('retry_progress')


def test_attempt_publishes_actual_attempt_and_clears_after_success(clock):
    c = ctx()
    events = []
    c.retry_note = lambda event, token, state: events.append((event, dict(state or {})))
    calls = []
    def action():
        calls.append(len(calls) + 1)
        if len(calls) == 1:
            raise ValueError('secret payload must not enter progress')
        return 'done'
    assert c.attempt(action, retries=2, delay=1) == 'done'
    phases = [(s.get('attempt'), s.get('phase')) for event, s in events if event != 'end']
    assert (1, 'running') in phases and (1, 'waiting') in phases and (2, 'running') in phases
    assert events[-1][0] == 'end'
    assert 'secret payload' not in repr(events)
    assert calls == [1, 2]


def test_retry_does_not_wait_after_final_failure(clock):
    c = ctx()
    def fail(): raise ValueError('failed')
    with pytest.raises(C.StepFailed):
        c.retry(fail, attempts=3, delay=1)
    assert sum(clock.sleeps) == pytest.approx(2), 'only two gaps exist between three attempts'


@pytest.mark.parametrize('method,speed,expected_wait', [('attempt', .5, 2), ('retry', .5, 1)])
def test_job_countdown_is_known_wait_only_and_preserves_existing_speed(method, speed, expected_wait, clock):
    c, j = ctx(), job()
    c.speed = speed
    bind(c, j)
    running, waiting = [], []
    clock.hook = lambda: waiting.append(progress(j))
    def action():
        running.append(progress(j))
        if len(running) == 1: raise ValueError('retry')
        return 42
    kwargs = {'retries': 1} if method == 'attempt' else {'attempts': 2}
    assert getattr(c, method)(action, delay=1, **kwargs) == 42
    assert [r['attempt'] for r in running] == [1, 2]
    assert all(r == {'step_index': -1, 'attempt': n, 'max_attempts': 2, 'phase': 'running'}
               for n, r in enumerate(running, 1))
    assert waiting[0]['wait_remaining_seconds'] == pytest.approx(expected_wait)
    assert all(w['phase'] == 'waiting' and w['wait_remaining_seconds'] >= 0 for w in waiting)
    assert all(set(w) == {'step_index', 'attempt', 'max_attempts', 'phase', 'wait_remaining_seconds'}
               for w in waiting)
    assert sum(clock.sleeps) == pytest.approx(expected_wait)
    assert progress(j) is None


def test_nested_attempt_restores_parent_scope(clock):
    c, j = ctx(), job()
    bind(c, j)
    def outer():
        assert progress(j)['max_attempts'] == 3
        def inner():
            assert progress(j)['max_attempts'] == 2
        c.retry(inner, attempts=2)
        assert progress(j) == {'step_index': -1, 'attempt': 1, 'max_attempts': 3, 'phase': 'running'}
    c.attempt(outer, retries=2)
    assert progress(j) is None


def test_same_step_new_visit_invalidates_old_scope_without_late_rebinding(clock):
    c, j = ctx(), job()
    bind(c, j)
    R._open_step(j, 0, ['One'])
    def action():
        assert progress(j)['step_index'] == 0
        R._open_step(j, 0, ['One'])
        assert progress(j) is None
        c.retry(lambda: None, attempts=2)
        assert progress(j) is None, 'inner finally must not restore a scope from the old visit'
    c.attempt(action, retries=1)
    assert progress(j) is None


@pytest.mark.parametrize('method', ['attempt', 'retry'])
def test_cancel_during_wait_interrupts_and_clears_progress(method, clock):
    c, j = ctx(), job()
    bind(c, j)
    def check():
        if j._cancel.is_set(): raise C.Cancelled('cancelled')
    c.check_cancel = check
    clock.hook = j._cancel.set
    calls = []
    def action(): calls.append(1); raise ValueError('failed')
    kwargs = {'retries': 2} if method == 'attempt' else {'attempts': 3}
    with pytest.raises(C.Cancelled):
        getattr(c, method)(action, delay=10, **kwargs)
    assert calls == [1] and sum(clock.sleeps) <= .2
    assert progress(j) is None
    assert j._retry_scopes == {}


@pytest.mark.parametrize('status', [R.HELD, R.CANCELLING, R.PASSED, R.FAILED, R.CANCELLED, 'unknown'])
def test_progress_not_exposed_for_nonrunning_status(status, clock):
    c, j = ctx(), job()
    bind(c, j)
    def action():
        assert progress(j)
        j.status = status
        assert progress(j) is None
    c.attempt(action, retries=1)
    assert progress(j) is None


def test_exception_clears_scope_and_runtime_state_never_enters_report(tmp_path, monkeypatch, clock):
    c, j = ctx(), job()
    bind(c, j)
    def fail(): raise ValueError('not telemetry')
    with pytest.raises(ValueError):
        c.attempt(fail)
    assert progress(j) is None and j._retry_scopes == {}
    j.status, j.finished_at = R.FAILED, clock.now
    monkeypatch.setattr(R, '_app_version', lambda _: '')
    R._finish_timeline(j, tmp_path)
    report = json.loads((tmp_path / 'report.json').read_text())
    assert 'retry_progress' not in report


def test_draft_origin_survives_snapshot_release_and_report(tmp_path, monkeypatch):
    frozen = SimpleNamespace(execution_origin='recorder_draft', execution_recipe=None)
    j = R.Job('draft-job', 'draft', 'Draft', 'fake', 'Phone', {}, _scenario=frozen)
    j._scenario = None
    assert j.to_dict()['origin'] == 'recorder_draft'
    assert j.to_dict()['scenario_available'] is False
    ordinary = job().to_dict()
    assert ordinary.get('origin', '') == '' and 'scenario_available' not in ordinary
    monkeypatch.setattr(R, '_app_version', lambda _: '')
    R._finish_timeline(j, tmp_path)
    assert json.loads((tmp_path / 'report.json').read_text())['origin'] == 'recorder_draft'


def test_real_recorded_execute_exposes_same_step_attempts_and_clears_terminal(accepted, monkeypatch, clock):
    j = accepted([{'kind': 'unlock', 'args': {}, 'retries': 2}])
    seen = []
    def action(c):
        seen.append(j.to_dict()['retry_progress'])
        if len(seen) == 1:
            raise C.StepFailed('try again')
    monkeypatch.setattr(C.DeviceContext, 'unlock', action)
    monkeypatch.setattr(R, '_app_version', lambda _: '')
    R._execute(j)
    assert j.status == R.PASSED, j.error
    assert seen == [{'step_index': 0, 'attempt': n, 'max_attempts': 3, 'phase': 'running'} for n in (1, 2)]
    assert j.to_dict()['retry_progress'] is None
    assert j._retry_scopes == {} and j._retry_progress is None


def test_observer_failure_does_not_repeat_completed_action(clock):
    c, calls = ctx(), []
    def broken(*_): raise RuntimeError('observer unavailable')
    c.retry_note = broken
    assert c.attempt(lambda: calls.append(1) or 42, retries=2) == 42
    assert calls == [1] and c._retry_stack == []


def test_deadline_crossed_between_clock_reads_does_not_sleep_negative(monkeypatch):
    import itertools
    ticks = itertools.count(100, .1)
    monkeypatch.setattr(C.time, 'monotonic', lambda: next(ticks))
    def sleep(seconds):
        if seconds < 0: raise ValueError('negative sleep')
    monkeypatch.setattr(C.time, 'sleep', sleep)
    c, calls = ctx(), []
    def action():
        calls.append(1)
        if len(calls) == 1: raise ValueError('retry')
        return 'done'
    assert c.retry(action, attempts=2, delay=.25) == 'done'
