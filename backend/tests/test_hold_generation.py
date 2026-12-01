"""Decisions must belong to the exact waiting episode the operator saw."""
import pytest
from fastapi import HTTPException

from farm import deviations as dv
from farm.api import jobs as api
from farm.devices import runner as R


@pytest.fixture
def held(monkeypatch):
    runner = R.Runner()
    job = R.Job(id='hold-generation', scenario_key='k', scenario_name='K',
                serial='s', device_name='D', params={})
    job.status, job.held_at = R.HELD, 2.0
    runner.jobs[job.id] = job
    monkeypatch.setattr(api, 'runner', runner)
    return runner, job


@pytest.mark.parametrize('stamp', [1.0, None, True])
def test_api_rejects_stale_or_missing_wait_identity(held, stamp):
    _, job = held
    with pytest.raises(HTTPException) as error:
        api.decide_job(job.id, {'decision': 'skip', 'held_at': stamp})
    assert error.value.status_code == 409
    assert job.status == R.HELD and job.decision == ''
    assert not job._decided.is_set() and not job.operator_actions


def test_api_accepts_current_wait_once_then_rejects_previous_episode(held):
    _, job = held
    assert api.decide_job(job.id, {'decision': 'retry', 'held_at': 2.0}) == {'ok': True}
    with pytest.raises(HTTPException):
        api.decide_job(job.id, {'decision': 'skip', 'held_at': 2.0})
    job._decided.clear()
    job.decision, job.held_at = '', 3.0
    with pytest.raises(HTTPException):
        api.decide_job(job.id, {'decision': 'skip', 'held_at': 2.0})
    assert job.decision == '' and len(job.operator_actions) == 1
    assert api.decide_job(job.id, {'decision': 'drop', 'held_at': 3.0}) == {'ok': True}
    assert len(job.operator_actions) == 2


def test_hold_deviation_carries_episode_without_screenshot(held, monkeypatch, tmp_path):
    _, job = held
    journal = dv.DeviationLog()
    monkeypatch.setattr(R.dv, 'deviations', journal)
    monkeypatch.setattr(R.config, 'ARTIFACTS_DIR', tmp_path)
    monkeypatch.setattr(R.control, 'save_screenshot', lambda *args: None)
    R._record_hold(job, 'first')
    first = journal.list()[0]
    assert first['held_at'] == 2.0
    journal.resolve_hold(job.id)
    job.held_at = 3.0
    R._record_hold(job, 'second')
    second, old = journal.list()
    assert second['held_at'] == 3.0 and old['held_at'] == 2.0
