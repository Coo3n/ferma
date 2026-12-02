"""Paused, never-started package rows reserve capacity without blocking a lane."""
from collections import Counter
import queue
from types import SimpleNamespace

import pytest

from farm import config
from farm.devices import runner as R


def job(identifier, status='parked', package=None):
    value = R.Job(id=identifier, scenario_key='sample', scenario_name='Sample',
                  serial='A', device_name='A', params={}, _package_service=package)
    value.status = status
    return value


def register(run, *values):
    for value in values:
        run.jobs[value.id] = value
        run.order.append(value.id)


def test_parked_is_reserved_and_never_pruned_or_cleared(monkeypatch):
    run = R.Runner()
    monkeypatch.setattr(R, 'sweep_artifacts', lambda: None)
    monkeypatch.setattr(config, 'JOB_HISTORY', 1)
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_PER_DEVICE', 1)
    register(run, job('done', 'passed'), job('parked'))
    with pytest.raises(R.QueueCapacityError):
        run._check_admission(Counter({'A': 1}))
    run._prune()
    assert list(run.order) == ['parked']
    assert run.clear_finished() == 0
    assert not run.delete('parked')


def test_cancel_parked_finishes_without_worker(monkeypatch):
    run = R.Runner()
    terminal = []
    monkeypatch.setattr(R, '_package_done', lambda item: terminal.append(item.id))
    value = job('paused')
    register(run, value)
    assert run.cancel_all() == 1
    assert value.status == R.CANCELLED and value.finished_at is not None
    assert value.started_at is None and terminal == ['paused']
    assert run.cancel_all() == 0


def test_cancel_unknown_preserves_uncertain_outcome_without_worker(monkeypatch):
    run = R.Runner()
    value = job('uncertain', 'unknown')
    value.error = 'execution outcome unavailable'
    register(run, value)
    monkeypatch.setattr(R, '_package_done', lambda _: pytest.fail('must not rewrite outcome'))
    assert run.cancel(value.id) is False
    assert run.cancel_all() == 0
    assert value.status == 'unknown'
    assert value.error == 'execution outcome unavailable'
    assert not value._cancel.is_set()


def test_cancel_storage_error_preserves_accepted_reservation(monkeypatch):
    run = R.Runner()
    def reject(item):
        assert item.status == 'parked' and not item._cancel.is_set()
        raise OSError('durable cancellation failed')
    value = job('paused', package=SimpleNamespace(cancel_unstarted=reject))
    register(run, value)
    monkeypatch.setattr(R, '_package_done', lambda _: pytest.fail('must not claim completion'))
    with pytest.raises(OSError, match='durable cancellation'):
        run.cancel(value.id)
    assert value.status == 'parked' and not value._cancel.is_set()
    assert not run.delete(value.id)


def test_worker_parks_without_execution_or_terminal_callback_and_runs_other_batch(monkeypatch):
    run = R.Runner()
    run.WORKER_IDLE = 0.001
    executed, completed = [], []
    package = SimpleNamespace(before_job=lambda item: 'parked')
    held, other = job('pause-this', 'queued', package), job('other', 'queued')
    register(run, held, other)
    q = queue.Queue()
    q.put(held.id)
    q.put(other.id)
    monkeypatch.setattr(R, '_execute', lambda item: executed.append(item.id))
    monkeypatch.setattr(R, '_package_done', lambda item: completed.append(item.id))
    run._worker('A', q)
    assert held.status == 'parked' and held.started_at is None
    assert executed == ['other'] and completed == ['other']


def test_worker_skips_closed_attempt_without_fabricating_failure(monkeypatch):
    run = R.Runner()
    run.WORKER_IDLE = 0.001
    package = SimpleNamespace(before_job=lambda item: 'closed')
    value = job('closed', 'queued', package)
    register(run, value)
    q = queue.Queue()
    q.put(value.id)
    calls = []
    monkeypatch.setattr(R, '_execute', lambda item: calls.append('execute'))
    monkeypatch.setattr(R, '_package_done', lambda item: calls.append('terminal'))
    run._worker('A', q)
    assert calls == []


def owned(identifier):
    value = job(identifier)
    value.task_package_id = 'package'
    value.task_row_id = identifier
    value.task_attempt = 1
    value.batch = 'batch'
    value._package_bundle_revision = 'a' * 64
    return value


def test_restore_reserves_without_queue_or_capacity_gate(monkeypatch):
    run = R.Runner()
    monkeypatch.setattr(run, '_queue_for', lambda _: pytest.fail('restore started a worker'))
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 1)
    values = [owned('a'), owned('b')]
    run.restore_parked(values)
    run.restore_parked([owned('a'), owned('b')])
    assert list(run.order) == ['a', 'b']
    assert all(value.status == 'parked' for value in run.jobs.values())
    with pytest.raises(R.QueueCapacityError):
        run._check_admission(Counter({'B': 1}))


def test_restore_collision_does_not_publish_partial_inventory():
    run = R.Runner()
    register(run, owned('existing'))
    conflict = owned('existing')
    conflict.serial = 'wrong-phone'
    with pytest.raises(ValueError):
        run.restore_parked([owned('new'), conflict])
    assert list(run.jobs) == ['existing']


def test_continue_exact_parked_ids_no_double_capacity_and_receipt_replay(monkeypatch):
    run = R.Runner()
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 1)
    q = queue.Queue()
    monkeypatch.setattr(run, '_queue_for', lambda _: q)
    register(run, owned('a'), owned('b'))
    claims = []
    assert not run.continue_parked([owned('a'), owned('b')], lambda: False, lambda: None)
    assert q.empty() and all(value.status == 'parked' for value in run.jobs.values())
    assert run.continue_parked([owned('a'), owned('b')], lambda: claims.append('claim') or True, lambda: None)
    assert list(q.queue) == ['a', 'b'] and claims == ['claim']
    assert all(value.status == 'queued' for value in run.jobs.values())


def test_continue_publication_failure_parks_all_before_worker_can_observe(monkeypatch):
    run = R.Runner()
    register(run, owned('a'), owned('b'))
    q = queue.Queue()
    original_put = q.put
    def put(identifier):
        if identifier == 'b':
            raise OSError('queue broke')
        original_put(identifier)
    monkeypatch.setattr(q, 'put', put)
    monkeypatch.setattr(run, '_queue_for', lambda _: q)
    cleanup = []
    def restore():
        assert all(value.status == 'parked' for value in run.jobs.values())
        cleanup.append(True)
    with pytest.raises(OSError, match='queue broke'):
        run.continue_parked([owned('a'), owned('b')], lambda: True, restore)
    assert cleanup == [True] and list(run.order) == ['a', 'b']
    assert all(run.jobs[identifier].status == 'parked' for identifier in q.queue)


def test_continue_cannot_change_owner_or_resurrect_cancelled_job(monkeypatch):
    run = R.Runner()
    register(run, owned('a'))
    monkeypatch.setattr(run, '_queue_for', lambda _: queue.Queue())
    callbacks = []
    different = owned('a')
    different.task_package_id = 'other'
    with pytest.raises(ValueError):
        run.continue_parked([different], lambda: callbacks.append(True), lambda: None)
    run.jobs['a'].status = 'cancelled'
    with pytest.raises(ValueError):
        run.continue_parked([owned('a')], lambda: callbacks.append(True), lambda: None)
    assert callbacks == []
