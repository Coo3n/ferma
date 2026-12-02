"""Admission protects accepted work without touching phones or starting workers."""
import queue
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from farm import config
from farm.devices import runner as R
from test_task_packages import service


@pytest.fixture
def run(tmp_path, monkeypatch):
    _, runner, _, _ = service(tmp_path, monkeypatch)
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_PER_DEVICE', 3, raising=False)
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 5, raising=False)
    return runner


def submit(runner, serials=('A',), repeat=1):
    return runner.submit('sample', list(serials), {'text': 'one'}, repeat)


def test_full_device_rejects_all_devices_before_publication(run):
    existing = submit(run, repeat=3)
    with pytest.raises(ValueError, match='Очередь'):
        submit(run, ('B', 'A'))
    assert set(run.jobs) == {j.id for j in existing}
    assert 'B' not in run._queues


def test_total_ceiling_counts_running_held_and_cancelling(run):
    jobs = submit(run, ('A',), 3) + submit(run, ('B',), 2)
    for job, status in zip(jobs, [R.RUNNING, R.HELD, R.CANCELLING]):
        job.status = status
    with pytest.raises(ValueError, match='Очередь'):
        submit(run, ('B',))
    assert len(run.jobs) == 5


def test_concurrent_submit_cannot_both_take_last_slot(run, monkeypatch):
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 1)
    def attempt(serial):
        try:
            submit(run, (serial,))
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(attempt, ['A', 'B'])) == [False, True]
    assert len(run.jobs) == 1


def test_package_capacity_rejects_before_claim(run):
    submit(run, repeat=3)
    row = R.Job(id='prepared', scenario_key='sample', scenario_name='Sample',
                serial='A', device_name='A', params={})
    claims = []
    with pytest.raises(ValueError, match='Очередь'):
        run.submit_rows([row], lambda: claims.append('claimed'))
    assert not claims and row.id not in run.jobs


def test_resume_capacity_failure_closes_claimed_batch(run):
    existing = submit(run, repeat=3)
    row = R.Job(id='claimed', scenario_key='sample', scenario_name='Sample',
                serial='A', device_name='A', params={})
    closed = []
    with pytest.raises(ValueError, match='Очередь'):
        run.submit_resume_rows([row], lambda: closed.append(row.id))
    assert closed == ['claimed']
    assert set(run.jobs) == {j.id for j in existing}


def test_publication_failure_removes_entire_batch_before_workers_continue(run, monkeypatch):
    q = queue.Queue()
    def broken_put(jid):
        raise OSError('queue unavailable')
    monkeypatch.setattr(run, '_queue_for', lambda serial: q if serial == 'A' else SimpleNamespace(put=broken_put))
    with pytest.raises(OSError, match='queue unavailable'):
        submit(run, ('A', 'B'))
    assert not run.jobs and not run.order
    # A worker may have popped a stale ID already. It must not find an executable job.
    assert all(jid not in run.jobs for jid in q.queue)


def test_preparation_failure_never_publishes_first_device(run, monkeypatch):
    from farm.resume import service as resume_service
    def prepare(job):
        if job.serial == 'B':
            raise ValueError('second device preparation failed')
    monkeypatch.setattr(resume_service, 'prepare', prepare)
    with pytest.raises(ValueError, match='second device'):
        submit(run, ('A', 'B'))
    assert not run.jobs and not run.order and not run._queues


def test_cancel_trial_releases_deferred_reservations(run):
    jobs, trial = run.submit_trial('sample', ['A', 'B'], {'text': 'trial'}, repeat=2)
    assert run.trial_drop(trial.batch)
    assert len(submit(run, ('B',), 3)) == 3


def test_history_pruning_preserves_accepted_waiting_trial_and_its_reservation(run, monkeypatch):
    monkeypatch.setattr(config, 'JOB_HISTORY', 1)
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 4)
    jobs, trial = run.submit_trial('sample', ['A', 'B'], {'text': 'trial'}, repeat=2)
    jobs[0].status = R.FAILED
    run._trial_settle(jobs[0])
    submit(run, ('B',))
    assert run.trial(trial.batch) is trial
    assert run.get(jobs[0].id) is jobs[0]
    with pytest.raises(R.QueueCapacityError):
        submit(run)
    run.trial_drop(trial.batch)
    submit(run, repeat=3)
    assert run.get(jobs[0].id) is None
    assert run.trial(trial.batch) is None


def test_fanout_second_preparation_failure_never_publishes_rest(run, monkeypatch):
    jobs, trial = run.submit_trial('sample', ['A', 'B'], {'text': 'trial'}, repeat=2)
    original = run._prepare_submission
    def prepare(key, serials, *args, **kwargs):
        if serials == ['A']:
            raise ValueError('first phone changed')
        return original(key, serials, *args, **kwargs)
    monkeypatch.setattr(run, '_prepare_submission', prepare)
    jobs[0].status = R.PASSED
    run._trial_settle(jobs[0])
    assert list(run.jobs) == [jobs[0].id]
    assert trial.error == 'first phone changed'


def test_cancel_releases_capacity_and_compacts_queue(run, monkeypatch):
    monkeypatch.setattr(R, '_package_done', lambda _: None)
    for _ in range(10):
        job = submit(run)[0]
        assert run.cancel(job.id)
    current = submit(run, repeat=3)
    assert list(run._queues['A'].queue) == [j.id for j in current]


def test_trial_reserves_entire_fanout_before_first_job(run):
    submit(run, ('B',), 3)
    with pytest.raises(ValueError, match='Очередь'):
        run.submit_trial('sample', ['A', 'B'], {'text': 'trial'})
    assert not run.trials
    assert {j.serial for j in run.jobs.values()} == {'B'}


def test_trial_reservations_release_on_cancel_and_convert_on_success(run, monkeypatch):
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 4)
    jobs, trial = run.submit_trial('sample', ['A', 'B'], {'text': 'trial'}, repeat=2)
    with pytest.raises(ValueError, match='Очередь'):
        submit(run, ('B',))
    jobs[0].status = R.PASSED
    run._trial_settle(jobs[0])
    assert len(run.jobs) == 4
    assert sum(j.status in R.ACTIVE for j in run.jobs.values()) == 3
    submit(run, ('B',))
    assert len(run.jobs) == 5


def test_default_ceiling_preserves_40_devices_times_200(run, monkeypatch):
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_PER_DEVICE', 1000)
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 10000)
    monkeypatch.setattr(R.registry, 'get', lambda s: SimpleNamespace(name=s))
    monkeypatch.setattr(R.accounts, 'snapshot_bindings', lambda serials: {s: {} for s in serials})
    jobs = submit(run, tuple(str(i) for i in range(40)), 200)
    assert len(jobs) == 8000
    assert all(q.qsize() == 200 for q in run._queues.values())
