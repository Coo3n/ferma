"""Lost responses must never enqueue the same accepted run twice."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException

from farm import config
from farm.api import scenarios as api
from farm.devices.runner import Runner
from test_task_packages import service


@pytest.fixture
def run(tmp_path, monkeypatch):
    _, runner, _, _ = service(tmp_path, monkeypatch)
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(api, 'runner', runner)
    return runner


def command(**changes):
    return {'scenario': 'sample', 'serials': ['A', 'B'], 'params': {'text': 'one'},
            'trial_serial': 'A', 'command_id': 'lost-response', **changes}


def test_same_command_recovery_preserves_trial_and_fanout(run):
    first = api.run_scenario(command())
    second = api.run_scenario(command())
    assert first['batch'] == second['batch']
    assert [j['id'] for j in first['jobs']] == [j['id'] for j in second['jobs']]
    assert len(run.jobs) == len(run.trials) == 1
    job = run.get(first['jobs'][0]['id'])
    job.status = 'passed'
    run._trial_settle(job)
    assert sorted(j.serial for j in run.jobs.values()) == ['A', 'B']
    assert api.run_scenario(command())['batch'] == first['batch']
    assert len(run.jobs) == 2


@pytest.mark.parametrize('changes', [{'params': {'text': 'different'}}, {'serials': ['B']}, {'repeat': 2}])
def test_command_collision_rejects_changed_request(run, changes):
    api.run_scenario(command())
    with pytest.raises(HTTPException) as exc:
        api.run_scenario(command(**changes))
    assert exc.value.status_code == 409
    assert len(run.jobs) == 1


def test_concurrent_retry_creates_one_run(run):
    with ThreadPoolExecutor(2) as pool:
        receipts = list(pool.map(lambda _: api.run_scenario(command(trial_serial=None)), range(2)))
    assert receipts[0]['batch'] == receipts[1]['batch']
    assert len(run.jobs) == 2


def test_receipt_survives_server_restart_without_requeue(run, monkeypatch):
    first = api.run_scenario(command())
    fresh = Runner()
    monkeypatch.setattr(api, 'runner', fresh)
    recovered = api.run_scenario(command())
    assert recovered['batch'] == first['batch']
    assert recovered['jobs'][0]['id'] == first['jobs'][0]['id']
    assert not fresh.jobs and not fresh.trials
    assert api.run_command_status('lost-response')['batch'] == first['batch']


def test_interruption_after_enqueue_blocks_replay_and_exposes_batch(run, monkeypatch):
    submit = run.submit_trial

    def interrupted(*args, **kwargs):
        submit(*args, **kwargs)
        raise RuntimeError('simulated crash after enqueue')

    monkeypatch.setattr(run, 'submit_trial', interrupted)
    with pytest.raises(HTTPException) as first:
        api.run_scenario(command())
    assert first.value.status_code == 503
    monkeypatch.setattr(run, 'submit_trial', submit)
    with pytest.raises(HTTPException) as retry:
        api.run_scenario(command())
    assert retry.value.status_code == 409
    assert retry.value.detail['code'] == 'run_command_unknown'
    assert retry.value.detail['batch'] == next(iter(run.trials))
    assert len(run.jobs) == 1
    monkeypatch.setattr(api, 'runner', Runner())
    with pytest.raises(HTTPException) as recovered:
        api.run_command_status('lost-response')
    assert recovered.value.detail['code'] == 'run_command_unknown'


def test_receipt_does_not_store_run_parameters(run):
    api.run_scenario(command(params={'text': 'sensitive-publication-content'}))
    raw = (config.DATA_DIR / 'run-commands.sqlite3').read_bytes()
    assert b'sensitive-publication-content' not in raw


def test_known_validation_failure_can_be_corrected_with_new_command(run):
    with pytest.raises(HTTPException) as failed:
        api.run_scenario(command(params={}))
    assert failed.value.status_code == 400 and not run.jobs
    with pytest.raises(HTTPException) as recovered:
        api.run_command_status('lost-response')
    assert recovered.value.status_code == 400
    accepted = api.run_scenario(command(command_id='corrected'))
    assert accepted['ok'] and len(run.jobs) == 1


def test_partial_enqueue_validation_error_is_unknown_not_rejected(run, monkeypatch):
    submit = run.submit

    def partial(*args, **kwargs):
        submit(*args, **kwargs)
        raise ValueError('failure after registering jobs')

    monkeypatch.setattr(run, 'submit', partial)
    with pytest.raises(HTTPException) as failure:
        api.run_scenario(command(trial_serial=None))
    assert failure.value.status_code == 503
    assert failure.value.detail['code'] == 'run_command_unknown'
    with pytest.raises(HTTPException) as recovered:
        api.run_command_status('lost-response')
    assert recovered.value.status_code == 409
    assert len(run.jobs) == 2


def test_receipt_write_failure_never_requeues(run, monkeypatch):
    from farm.run_commands import RunCommands

    def disk_full(*args):
        raise OSError('disk full')

    monkeypatch.setattr(RunCommands, 'accept', disk_full)
    with pytest.raises(HTTPException) as failure:
        api.run_scenario(command())
    assert failure.value.status_code == 503
    with pytest.raises(HTTPException) as retry:
        api.run_scenario(command())
    assert retry.value.detail['code'] == 'run_command_unknown'
    assert len(run.jobs) == 1


def test_claim_write_failure_does_not_enqueue(run, monkeypatch):
    from farm.run_commands import RunCommands

    def disk_full(*args):
        raise OSError('disk full')

    monkeypatch.setattr(RunCommands, 'claim', disk_full)
    with pytest.raises(HTTPException) as failure:
        api.run_scenario(command())
    assert failure.value.status_code == 503 and not run.jobs
    with pytest.raises(HTTPException) as missing:
        api.run_command_status('lost-response')
    assert missing.value.status_code == 404


@pytest.mark.parametrize('bad', [None, '', '../x', 'a' * 101, 42])
def test_invalid_command_id_never_enqueues(run, bad):
    with pytest.raises(HTTPException) as failure:
        api.run_scenario(command(command_id=bad))
    assert failure.value.status_code == 400 and not run.jobs


def test_rejected_receipt_does_not_store_reflected_input(run):
    request = command(trial_serial=None, start_step='SECRET-invalid-start-step-8e17',
                      params={'text': 'one', 'nested': {'token': 'SECRET-nested-token-f29a'}})
    with pytest.raises(HTTPException) as failed:
        api.run_scenario(request)
    assert failed.value.status_code == 400 and not run.jobs
    # The immediate validation error still explains the malformed input.
    assert 'SECRET-invalid-start-step-8e17' in failed.value.detail
    raw = (config.DATA_DIR / 'run-commands.sqlite3').read_bytes()
    assert b'SECRET-invalid-start-step-8e17' not in raw
    assert b'SECRET-nested-token-f29a' not in raw
    for recover in (lambda: api.run_command_status('lost-response'),
                    lambda: api.run_scenario(request)):
        with pytest.raises(HTTPException) as recovered:
            recover()
        assert recovered.value.status_code == 400
        assert recovered.value.detail['code'] == 'run_command_rejected'
        assert recovered.value.detail['message']
        assert 'SECRET-' not in str(recovered.value.detail)
    assert not run.jobs


def test_ordinary_step_shots_apply_to_repeats_and_are_part_of_the_command(run):
    payload = command(serials=['A'], trial_serial=None, repeat=2, step_shots=True)
    first = api.run_scenario(payload)
    assert len(first['jobs']) == 2
    assert all(run.get(row['id']).step_shots for row in first['jobs'])
    assert api.run_scenario(payload)['batch'] == first['batch']
    with pytest.raises(HTTPException) as exc:
        api.run_scenario({**payload, 'step_shots': False})
    assert exc.value.status_code == 409
    assert exc.value.detail['code'] == 'run_command_conflict'
    assert len(run.jobs) == 2
