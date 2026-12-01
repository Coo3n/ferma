"""A trial handoff must enqueue the tested frozen code or nothing."""
from pathlib import Path
import pytest
from fastapi import HTTPException
from farm import config, execution
from farm.api import scenarios as api
from test_task_packages import service


@pytest.mark.parametrize('trial', [False, True])
def test_changed_revision_rejected_before_enqueue(tmp_path, monkeypatch, trial):
    _, runner, sc, _ = service(tmp_path, monkeypatch)
    monkeypatch.setattr(api, 'runner', runner)
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    payload = {'scenario':'sample', 'serials':['A','B'], 'params':{'text':'one'},
               'expected_revision':'0' * 64, 'command_id':'changed'}
    if trial:
        payload['trial_serial'] = 'A'
    with pytest.raises(HTTPException) as exc:
        api.run_scenario(payload)
    assert exc.value.status_code == 409
    assert not runner.jobs and not runner.trials


@pytest.mark.parametrize('trial', [False, True])
def test_checked_snapshot_is_the_one_enqueued(tmp_path, monkeypatch, trial):
    _, runner, sc, _ = service(tmp_path, monkeypatch)
    monkeypatch.setattr(api, 'runner', runner)
    frozen = execution.freeze(sc)
    original = execution.freeze
    def freeze_then_edit(current):
        if current is sc:
            Path(sc.path).write_text('NAME="Changed"\ndef run(ctx): pass\n')
            return frozen
        return original(current)
    monkeypatch.setattr(execution, 'freeze', freeze_then_edit)
    payload = {'scenario':'sample','serials':['A','B'],'params':{'text':'one'},
               'expected_revision':frozen.execution_revision}
    if trial:
        payload['trial_serial'] = 'A'
    result = api.run_scenario(payload)
    job = runner.get(result['jobs'][0]['id'])
    assert job._scenario is frozen
    if trial:
        assert runner.trials[job.batch]._scenario is frozen
        job.status = 'passed'
        runner._trial_settle(job)
    assert len(runner.jobs) == 2
    assert all(j._scenario is frozen for j in runner.jobs.values())


@pytest.mark.parametrize('bad', ['', None, 123, 'unknown'])
def test_invalid_expected_revision_never_falls_back_to_unpinned(tmp_path, monkeypatch, bad):
    _, runner, _, _ = service(tmp_path, monkeypatch)
    monkeypatch.setattr(api, 'runner', runner)
    with pytest.raises(HTTPException) as exc:
        api.run_scenario({'scenario':'sample', 'serials':['A'], 'params':{'text':'one'},
                          'expected_revision':bad})
    assert exc.value.status_code == 400
    assert not runner.jobs
