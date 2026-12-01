import threading
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from farm.devices import runner as R
from farm.api import jobs as api
from farm.vlm import advise


@pytest.mark.parametrize('last, expected', [('drop', R.FAILED), ('skip', R.PASSED), ('cancel', R.CANCELLED)])
def test_two_waits_reject_old_answer_and_release_device_once(monkeypatch, tmp_path, last, expected):
    runner = R.Runner()
    job = R.Job(id='journey', scenario_key='k', scenario_name='K', serial='s', device_name='D', params={})
    runner.jobs[job.id] = job
    sc = SimpleNamespace(key='k', name='K', recorded=False, path=str(tmp_path/'k.py'),
                         module=SimpleNamespace(run=lambda ctx: ctx.click(text='Missing', timeout=0, scroll=False)))
    monkeypatch.setattr(R, 'runner', runner)
    monkeypatch.setattr(api, 'runner', runner)
    monkeypatch.setattr(R.scenarios, 'get', lambda key: sc)
    monkeypatch.setattr(R.registry, 'get', lambda serial: SimpleNamespace(rest=''))
    monkeypatch.setattr(R.registry, 'acquire', lambda *args: True)
    released = []
    monkeypatch.setattr(R.registry, 'release', lambda *args: released.append(args))
    monkeypatch.setattr(R.control, 'clear_logcat', lambda *args: None)
    monkeypatch.setattr(R.config, 'ARTIFACTS_DIR', tmp_path)
    monkeypatch.setattr(R.config, 'HOLD', True)
    monkeypatch.setattr(R.config, 'HOLD_MAX', 8)
    monkeypatch.setattr(R.config, 'HOLD_MAX_PER_JOB', 3)
    monkeypatch.setattr(R.config, 'HOLD_TIMEOUT', 0)
    monkeypatch.setattr(R.compatibility_environment, 'capture_run_environment', lambda *args: None)
    monkeypatch.setattr(R.compatibility_environment, 'seal_run_environment', lambda *args: None)
    for fn in ('_record_hold', '_collect_failure_artifacts', '_mark_failed_step', '_record_failure', '_finish_timeline'):
        monkeypatch.setattr(R, fn, lambda *args, **kwargs: None)
    monkeypatch.setattr(advise, 'start', lambda *args: None)
    monkeypatch.setattr(R.DeviceContext, '_settle', lambda *args, **kwargs: None)
    monkeypatch.setattr(R.DeviceContext, '_rescue', lambda *args: False)
    monkeypatch.setattr(R.DeviceContext, 'find', lambda *args, **kwargs: None)
    stamps = []
    rejected = []

    class Operator(threading.Event):
        def wait(self, timeout=None):
            stamp = job.held_at
            stamps.append(stamp)
            if len(stamps) > 1:
                with pytest.raises(HTTPException) as stale:
                    api.decide_job(job.id, {'decision': 'skip', 'held_at': stamps[0]})
                rejected.append(stale.value.status_code)
            decision = 'retry' if len(stamps) == 1 else last
            if decision == 'cancel':
                assert runner.cancel(job.id)
            else:
                assert api.decide_job(job.id, {'decision': decision, 'held_at': stamp}) == {'ok': True}
                with pytest.raises(HTTPException) as duplicate:
                    api.decide_job(job.id, {'decision': 'skip', 'held_at': stamp})
                rejected.append(duplicate.value.status_code)
            return True

    job._decided = Operator()
    R._execute(job)
    assert job.status == expected, job.error
    assert len(stamps) == 2 and stamps[0] != stamps[1]
    assert rejected == ([409, 409] if last == 'cancel' else [409, 409, 409])
    assert len(job.operator_actions) == (1 if last == 'cancel' else 2)
    assert not R.clean_trial(job)
    assert job.finished_at and job.held_at is None and not job._decided.is_set()
    assert released == [('s', 'journey')]
    with pytest.raises(HTTPException) as late:
        api.decide_job(job.id, {'decision': 'retry', 'held_at': stamps[-1]})
    assert late.value.status_code == 409 and job.status == expected
