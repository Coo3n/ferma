"""Durable AI command identity; no devices or model requests."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from farm import config, versions
from farm.api import ai


@pytest.fixture
def trial(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    steps = [{'kind': 'key', 'args': {'name': 'home'}}]
    monkeypatch.setattr(ai.saver, 'load_recipe', lambda key: {'steps': steps})
    submitted = []

    def submit(key, serials, **kwargs):
        job = SimpleNamespace(id=f'job{len(submitted) + 1}')
        submitted.append(job)
        return [job]

    monkeypatch.setattr(ai.runner, 'submit', submit)
    body = dict(scenario_key='trial', version=versions.version_of(ai._steps(steps)),
                serial='phone', command_id='command-1')
    return body, submitted


def test_lost_response_replays_same_run_even_after_recipe_changes(trial, monkeypatch):
    body, submitted = trial
    accepted = ai.run_route(body)
    monkeypatch.setattr(ai.saver, 'load_recipe', lambda key: None)
    replay = ai.run_route(body)
    assert replay['run_id'] == accepted['run_id']
    assert replay['job_id'] == accepted['job_id']
    assert len(submitted) == 1


@pytest.mark.parametrize('change', [{'serial': 'other'}, {'version': 'other'}, {'scenario_key': 'other'},
                                  {'confirm_risky': True}])
def test_command_is_bound_to_original_request(trial, change):
    body, submitted = trial
    ai.run_route(body)
    with pytest.raises(HTTPException) as error:
        ai.run_route({**body, **change})
    assert error.value.status_code == 409
    assert len(submitted) == 1


def test_committed_claim_survives_restart_without_reenqueue(trial):
    import importlib
    from farm import ai_trial_commands
    body, submitted = trial
    ai_trial_commands.claim(body['command_id'], {**body, 'confirm_risky': False})
    importlib.reload(ai_trial_commands)
    result = ai.run_route(body)
    assert result['state'] == 'unknown'
    assert not submitted


def test_concurrent_retries_submit_only_one_job(trial):
    from concurrent.futures import ThreadPoolExecutor
    body, submitted = trial
    with ThreadPoolExecutor(max_workers=8) as pool:
        replies = list(pool.map(lambda _: ai.run_route(body), range(8)))
    assert len({r['run_id'] for r in replies}) == 1
    assert len(submitted) == 1
    assert ai.run_route(body)['state'] == 'accepted'


def test_accepted_receipt_write_failure_recovers_live_job(trial, monkeypatch):
    from farm import ai_trial_commands
    body, submitted = trial
    jobs = {}
    monkeypatch.setattr(ai.runner, 'jobs', jobs)

    def submit(key, serials, **kwargs):
        job = SimpleNamespace(id='known-job', scenario_key=key, serial=serials[0], batch=kwargs['batch'])
        jobs[job.id] = job
        submitted.append(job)
        return [job]

    monkeypatch.setattr(ai.runner, 'submit', submit)
    accept = ai_trial_commands.accept
    monkeypatch.setattr(ai_trial_commands, 'accept', lambda *args: (_ for _ in ()).throw(OSError('disk full')))
    first = ai.run_route(body)
    assert first['state'] == 'accepted' and first['job_id'] == 'known-job'
    assert ai.run_route(body) == first
    monkeypatch.setattr(ai_trial_commands, 'accept', accept)
    assert ai.run_route(body) == first
    jobs.clear()  # Queue disappeared after restart; durable acceptance survives.
    assert ai.run_route(body) == first
    assert len(submitted) == 1


def test_claim_failure_cannot_enqueue(trial, monkeypatch):
    from farm import ai_trial_commands
    body, submitted = trial
    monkeypatch.setattr(ai_trial_commands, 'claim', lambda *args: (_ for _ in ()).throw(OSError('disk full')))
    with pytest.raises(OSError):
        ai.run_route(body)
    assert not submitted


def test_journal_limit_preserves_unknown_and_accepted_replay(trial, monkeypatch):
    from farm import ai_trial_commands
    body, submitted = trial
    monkeypatch.setattr(ai_trial_commands, 'MAX_COMMANDS', 1)
    first = ai.run_route(body)
    with pytest.raises(HTTPException) as error:
        ai.run_route({**body, 'command_id': 'another'})
    assert error.value.status_code == 409
    assert ai.run_route(body) == first
    assert len(submitted) == 1


def test_explicit_new_command_starts_another_trial(trial):
    body, submitted = trial
    first = ai.run_route(body)
    second = ai.run_route({**body, 'command_id': 'command-2'})
    assert first['run_id'] != second['run_id']
    assert len(submitted) == 2


def test_legacy_history_failure_does_not_lose_accepted_command(trial, monkeypatch):
    body, submitted = trial
    monkeypatch.setattr(versions, 'add_run', lambda *args: (_ for _ in ()).throw(OSError('disk full')))
    accepted = ai.run_route(body)
    assert ai.run_route(body)['job_id'] == accepted['job_id']
    assert ai._rec(accepted['run_id'])['serial'] == 'phone'
    assert len(submitted) == 1


def test_uncertain_submit_is_never_blindly_reenqueued(trial, monkeypatch):
    body, submitted = trial

    def ambiguous(*args, **kwargs):
        submitted.append('may have enqueued')
        raise RuntimeError('interrupted after enqueue')

    monkeypatch.setattr(ai.runner, 'submit', ambiguous)
    first = ai.run_route(body)
    second = ai.run_route(body)
    assert first['state'] == second['state'] == 'unknown'
    assert first['command_id'] == body['command_id']
    assert len(submitted) == 1


def test_job_registration_without_enqueue_is_not_acceptance(trial, monkeypatch):
    body, submitted = trial
    jobs = {}
    monkeypatch.setattr(ai.runner, 'jobs', jobs)

    def failed_worker_start(key, serials, **kwargs):
        # Runner.submit registers a job BEFORE _queue_for starts its worker.
        job = SimpleNamespace(id='not-enqueued', scenario_key=key, serial=serials[0],
                              batch=kwargs['batch'], status='queued')
        jobs[job.id] = job
        submitted.append(job)
        raise RuntimeError('cannot start worker thread')

    monkeypatch.setattr(ai.runner, 'submit', failed_worker_start)
    assert ai.run_route(body)['state'] == 'unknown'
    assert ai.run_route(body)['state'] == 'unknown'
    assert len(submitted) == 1
