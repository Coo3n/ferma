"""Known refusal survives receipt recovery; unknown delivery never becomes retry."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from farm import config, show_once
from farm.api import scenarios as api, ai
from farm.devices import runner as R
from test_run_commands import run, command
from test_ai_trial_recovery import trial
from test_resume_flow import flow, fail_original, claimed_group, eligible_group
from test_show_once import draft
from test_schedule import make, Dev, MON, S
from test_task_packages import service as package_service, payload as package_payload


def refuse(*args, **kwargs):
    raise R.QueueCapacityError()


def test_run_capacity_rejection_replays_without_new_attempt(run, monkeypatch):
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_PER_DEVICE', 1)
    run.submit('sample', ['A'], {'text': 'existing'})
    body = command(serials=['A'], trial_serial=None)
    for action in [lambda: api.run_scenario(body),
                   lambda: api.run_command_status(body['command_id']),
                   lambda: api.run_scenario(body)]:
        with pytest.raises(HTTPException) as error:
            action()
        assert error.value.status_code == 429
        assert error.value.detail['code'] == 'queue_capacity_exceeded'
        assert error.value.detail['submission_state'] == 'not_enqueued'
    assert len(run.jobs) == 1


def test_accepted_retry_ignores_new_capacity_limits(run, monkeypatch):
    body = command(trial_serial=None)
    accepted = api.run_scenario(body)
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 1)
    assert api.run_scenario(body)['batch'] == accepted['batch']
    assert len(run.jobs) == 2


def test_package_api_refusal_is_before_claim_and_preserves_accepted_replay(tmp_path, monkeypatch):
    from farm.api import task_packages as package_api
    svc, runner, _, _ = package_service(tmp_path, monkeypatch)
    monkeypatch.setattr(package_api, 'get_service', lambda: svc)
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_PER_DEVICE', 1)
    existing = runner.submit('sample', ['A'], {'text': 'existing'})[0]
    preview = svc.preview(package_payload('phone;text;count\nA;one;1\nB;two;1'))
    body = {'preview_id': preview['preview_id'], 'preview_revision': preview['preview_revision'],
            'trial_row_id': preview['rows'][0]['row_id'], 'command_id': 'capacity'}
    with pytest.raises(HTTPException) as error:
        package_api.call('accept', body)
    assert error.value.status_code == 429
    assert error.value.detail['submission_state'] == 'not_enqueued'
    assert svc.store.command('capacity', 'unused') is None
    existing.status = R.CANCELLED
    accepted = package_api.call('accept', body)
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 1)
    assert package_api.call('accept', body) == accepted
    assert len(runner.jobs) == 2


def test_ai_known_refusal_is_persisted_and_never_resubmitted(trial, monkeypatch):
    body, submitted = trial
    original = ai.runner.submit
    monkeypatch.setattr(ai.runner, 'submit', refuse)
    with pytest.raises(HTTPException) as error:
        ai.run_route(body)
    assert error.value.status_code == 429
    monkeypatch.setattr(ai.runner, 'submit', original)
    with pytest.raises(HTTPException) as replay:
        ai.run_route(body)
    assert replay.value.status_code == 429
    assert not submitted
    from farm import ai_trial_commands
    rejected = ai_trial_commands.lookup(body['command_id'], {**body, 'confirm_risky': False})
    view = ai.run_detail(rejected['run_id'])
    assert view['status'] == 'rejected' and view['submission_state'] == 'not_enqueued'
    assert 'Очередь' in view['error'] and view['review_required'] is False
    assert ai.run_route({**body, 'command_id': 'new-command'})['state'] == 'accepted'


def test_ai_failed_rejection_write_stays_unknown(trial, monkeypatch):
    from farm import ai_trial_commands
    body, submitted = trial
    monkeypatch.setattr(ai.runner, 'submit', refuse)
    def broken(*args):
        raise OSError('storage unavailable')
    monkeypatch.setattr(ai_trial_commands, 'reject_capacity', broken)
    assert ai.run_route(body)['state'] == 'unknown'
    assert ai.run_route(body)['state'] == 'unknown'
    assert not submitted


def test_show_once_known_refusal_clears_durable_intent(draft, monkeypatch):
    monkeypatch.setattr(show_once.scenarios, 'preflight', lambda *args: {'devices': {'target': {'status': 'ready'}}})
    runner = SimpleNamespace(submit=refuse)
    with pytest.raises(R.QueueCapacityError):
        show_once.run(draft['id'], runner)
    saved = show_once.load(draft['id'])
    assert not saved.get('submission') and not saved.get('job_id')
    # A new explicit action can be attempted; it is not blocked as unknown.
    with pytest.raises(R.QueueCapacityError):
        show_once.run(draft['id'], runner)


def test_scheduler_capacity_is_deferred_but_not_unknown(tmp_path, monkeypatch):
    scheduler, plan, clock, registry, runner = make(tmp_path, [Dev('p1')])
    clock.now = S.plan_times(plan, MON, 'p1')[0] + timedelta(seconds=5)
    original = runner.submit
    monkeypatch.setattr(runner, 'submit', refuse)
    assert scheduler.tick() == 0
    slot = scheduler.plan(plan['id'], MON)['phones'][0]['slots'][0]
    assert slot['status'] == S.WAIT and 'Очередь' in slot['note']
    monkeypatch.setattr(runner, 'submit', original)
    assert scheduler.tick() == 0
    clock.now += timedelta(seconds=S.RETRY_S)
    assert scheduler.tick() == 1
    assert len(runner.calls) == 1


def test_single_resume_capacity_failure_is_terminal_and_replay_safe(flow, monkeypatch):
    service, source, runner, state, env, q = flow
    preview = fail_original(flow)
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 1)
    runner.jobs['occupied'] = R.Job(id='occupied', scenario_key='x', scenario_name='X',
                                  serial='phone', device_name='P', params={})
    payload = {'preview_revision': preview['preview_revision'], 'command_id': 'capacity'}
    with pytest.raises(R.QueueCapacityError):
        service.accept(runner, source.id, payload)
    receipt = service.accept(runner, source.id, payload)
    assert receipt['attempt']['state'] == 'failed'
    assert q.empty() and list(runner.jobs) == ['occupied']


@pytest.mark.parametrize('batch', [False, True])
def test_resume_api_capacity_response_retains_consumed_identity(flow, monkeypatch, batch):
    import json
    from farm import resume
    from farm.api import jobs as jobs_api
    service, source, runner, state, env, q = flow
    monkeypatch.setattr(resume, 'service', service)
    monkeypatch.setattr(jobs_api, 'runner', runner)
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 1)
    if batch:
        _, _, _, items = eligible_group(flow)
        body = {'items': items, 'command_id': 'batch-capacity'}
        call = lambda: jobs_api.resume_batch(body)
    else:
        preview = fail_original(flow)
        runner.jobs['occupied'] = R.Job(id='occupied', scenario_key='x', scenario_name='X',
                                      serial='phone', device_name='P', params={})
        body = {'preview_revision': preview['preview_revision'], 'command_id': 'capacity'}
        call = lambda: jobs_api.resume_job(source.id, body)
    response = call()
    assert response.status_code == 429
    assert json.loads(response.body)['command_consumed'] is True
    receipt = call()
    attempts = [item['attempt'] for item in receipt['items']] if batch else [receipt['attempt']]
    assert all(attempt['state'] == 'failed' for attempt in attempts)
    assert q.empty()


def test_resume_bundle_released_even_when_terminal_cleanup_fails(flow, monkeypatch):
    service, source, runner, state, env, q = flow
    preview = fail_original(flow)
    released = []
    restored = service.bundles.restore(source.id, service.load(source.id)[0]['bundle'])
    release = restored.execution_scenarios.release
    def tracked_release():
        released.append(True)
        release()
    monkeypatch.setattr(restored.execution_scenarios, 'release', tracked_release)
    monkeypatch.setattr(service.bundles, 'restore', lambda *args: restored)
    monkeypatch.setattr(runner, 'submit_resume_rows', refuse)
    def broken(*args):
        raise OSError('cleanup storage unavailable')
    monkeypatch.setattr(service.store, 'fail_claimed', broken)
    with pytest.raises(OSError, match='cleanup storage unavailable'):
        service.accept(runner, source.id, {'preview_revision': preview['preview_revision'], 'command_id': 'capacity'})
    assert released == [True] and q.empty()


def test_resume_preview_reports_power_gate_before_acquiring_phone(flow, monkeypatch):
    from farm.devices.registry import registry
    service, source, runner, state, env, q = flow
    fail_original(flow)
    monkeypatch.setattr(registry, 'get', lambda s: SimpleNamespace(online=True, enabled=True, rest='',
                        start_block_reason='Проверка питания не завершилась'))
    def forbidden(*args):
        raise AssertionError('must explain power block before acquire')
    monkeypatch.setattr(registry, 'acquire', forbidden)
    preview = service.preview(source.id)
    assert preview['eligible'] is False and 'Проверка питания' in preview['reason']


def test_recovery_grandfathers_durable_claims_once_and_counts_them(flow, monkeypatch):
    service, runner, q, receipts = claimed_group(flow)
    monkeypatch.setattr(config, 'QUEUE_ACTIVE_TOTAL', 1)
    assert len(service.recover_delivery(runner)) == 2
    assert len(runner.jobs) == q.qsize() == 2
    service.recover_delivery(runner)
    assert len(runner.jobs) == q.qsize() == 2
    runner.submit_resume_rows(list(runner.jobs.values()), lambda: pytest.fail('already delivered claims must not fail'))
    assert q.qsize() == 2
    new = R.Job(id='new', scenario_key='x', scenario_name='X', serial='other', device_name='O', params={})
    with pytest.raises(R.QueueCapacityError):
        runner.submit_rows([new], lambda: None)
