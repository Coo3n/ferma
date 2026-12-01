"""Accepted account identity must not drift while a job/trial is queued."""
import json
from types import SimpleNamespace

import pytest

from farm import accounts, config, scenarios
from farm.context import DeviceContext, StepFailed
from farm.devices import runner as R


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(accounts, 'ACCOUNTS_FILE', tmp_path / 'accounts.json')
    monkeypatch.setattr(accounts, '_items', None)
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path / 'artifacts')
    seen, actions = [], []
    def run(ctx):
        seen.append(ctx.account('vk'))
        ctx.tap(0.5, 0.5)
    scenario = SimpleNamespace(key='flow', name='Flow', error='', params={},
                               path=tmp_path / 'flow.py', module=SimpleNamespace(run=run))
    monkeypatch.setattr(scenarios, 'get', lambda _: scenario)
    monkeypatch.setattr(scenarios, 'resolve_params', lambda _, p: dict(p or {}))
    monkeypatch.setattr(R.registry, 'get', lambda serial: SimpleNamespace(
        name=serial, online=True, rest=''))
    monkeypatch.setattr(R.registry, 'acquire', lambda *_: True)
    monkeypatch.setattr(R.registry, 'release', lambda *_: None)
    monkeypatch.setattr(R.control, 'clear_logcat', lambda _: actions.append('clear_logcat'))
    monkeypatch.setattr(R.control, 'tap', lambda *_: actions.append('tap'))
    monkeypatch.setattr(DeviceContext, '_pre_action', lambda _: None)
    monkeypatch.setattr(R, 'verified_line_map', lambda _: {})
    monkeypatch.setattr(R, '_step_labels', lambda _: [])
    for name in ('_collect_failure_artifacts', '_mark_failed_step', '_record_failure'):
        monkeypatch.setattr(R, name, lambda *a, **k: None)
    runner = R.Runner()
    monkeypatch.setattr(runner, '_queue_for', lambda _: SimpleNamespace(put=lambda _: None))
    return runner, seen, actions


def account(serial='A', login='first'):
    return accounts.create({'platform': 'vk', 'login': login, 'password': 'private-secret',
                            'proxy': 'proxy-secret', 'serial': serial, 'status': 'active'})


@pytest.mark.parametrize('change', ['rebind', 'delete', 'banned', 'disabled', 'login'])
def test_queued_binding_change_stops_before_any_device_action(setup, change):
    runner, seen, actions = setup
    original = account()
    job = runner.submit('flow', ['A'])[0]
    if change == 'rebind':
        accounts.update(original['id'], {'serial': ''})
        account(login='replacement')
    elif change == 'delete':
        accounts.delete(original['id'])
    elif change == 'banned':
        accounts.update(original['id'], {'status': 'banned'})
    elif change == 'login':
        accounts.update(original['id'], {'login': 'different-user'})
    else:
        # A disabled legacy/store record is not a valid active identity.
        with accounts._edit() as items:
            items[0]['status'] = 'disabled'
            accounts._save()
    R._execute(job)
    assert job.status == R.FAILED
    assert seen == [] and actions == []
    payload = json.dumps(job.to_dict(with_log=True))
    assert 'private-secret' not in payload and 'proxy-secret' not in payload


def test_normal_binding_uses_current_credentials_without_serializing_them(setup):
    runner, seen, actions = setup
    original = account()
    job = runner.submit('flow', ['A'])[0]
    expected = [{'id': original['id'], 'platform': 'vk', 'serial': 'A'}]
    assert job.account_bindings == expected
    # Credential rotation and unrelated metadata do not silently select another ID.
    accounts.update(original['id'], {'password': 'rotated-secret', 'note': 'updated'})
    R._execute(job)
    assert job.status == R.PASSED and actions == ['clear_logcat', 'tap']
    assert seen[0]['id'] == original['id'] and seen[0]['password'] == 'rotated-secret'
    payload = json.dumps(job.to_dict(with_log=True))
    assert 'rotated-secret' not in payload and 'private-secret' not in payload
    assert job.to_dict()['account_bindings'] == expected


def test_account_read_and_action_recheck_after_store_changes(setup):
    runner, _, actions = setup
    original = account()
    job = runner.submit('flow', ['A'])[0]
    ctx = DeviceContext('A', account_bindings=job.account_bindings)
    assert ctx.account('vk')['id'] == original['id']
    accounts.update(original['id'], {'serial': ''})
    account(login='replacement')
    with pytest.raises(StepFailed):
        ctx.account('vk')
    with pytest.raises(StepFailed):
        ctx.tap(0.5, 0.5)
    assert actions == []


def test_new_binding_after_empty_snapshot_is_not_adopted(setup):
    runner, seen, actions = setup
    job = runner.submit('flow', ['A'])[0]
    account()
    R._execute(job)
    assert job.status == R.FAILED and seen == [] and actions == []


def test_trial_rest_keeps_acceptance_binding_instead_of_resnapshotting(setup):
    runner, seen, actions = setup
    account('A')
    original = account('B', 'second')
    jobs, trial = runner.submit_trial('flow', ['A', 'B'])
    accounts.update(original['id'], {'serial': ''})
    account('B', 'replacement')
    jobs[0].status = R.PASSED
    runner._trial_settle(jobs[0])
    second = next(j for j in runner.jobs.values() if j.serial == 'B')
    assert second.account_bindings == [{'id': original['id'], 'platform': 'vk', 'serial': 'B'}]
    R._execute(second)
    assert second.status == R.FAILED and seen == [] and actions == []


def test_unchanged_store_has_constant_time_guard_then_revalidates_generation(setup, monkeypatch):
    runner, _, _ = setup
    original = account()
    job = runner.submit('flow', ['A'])[0]
    ctx = DeviceContext('A', account_bindings=job.account_bindings)
    reads = []
    load = accounts._load
    monkeypatch.setattr(accounts, '_load', lambda: reads.append(1) or load())
    for _ in range(100):
        ctx.check_cancel()
    assert len(reads) == 1
    accounts.update(original['id'], {'status': 'banned'})
    with pytest.raises(StepFailed):
        ctx.check_cancel()


@pytest.mark.parametrize('method,args', [
    ('unlock', ()), ('stop_app', ('com.example.app',)),
    ('open_url', ('https://example.invalid',)), ('install', ('example.apk',)),
    ('uninstall', ('com.example.app',)), ('grant', ('com.example.app', 'CAMERA')),
])
def test_direct_mutations_recheck_changed_binding(setup, monkeypatch, method, args):
    runner, _, actions = setup
    original = account()
    job = runner.submit('flow', ['A'])[0]
    ctx = DeviceContext('A', account_bindings=job.account_bindings)
    ctx.check_cancel()
    accounts.update(original['id'], {'status': 'banned'})
    monkeypatch.setattr(R.control, method, lambda *a, **kw: actions.append(method))
    with pytest.raises(StepFailed):
        getattr(ctx, method)(*args)
    assert actions == []


def test_required_platform_scope_keeps_identity_guard_and_checks_dynamic_reads(setup, tmp_path):
    runner, seen, actions = setup
    tg = accounts.create({'platform': 'tg', 'serial': 'A', 'status': 'active'})
    vk = accounts.create({'platform': 'vk', 'serial': 'A', 'status': 'banned'})
    sc = scenarios.get('flow')
    root, child = tmp_path / 'flow.py', tmp_path / 'child.py'
    root.write_text('def run(ctx):\n    ctx.run("child")\n')
    child.write_text('def run(ctx):\n    ctx.account("tg")\n')
    sc.execution_scenarios = SimpleNamespace(paths={'flow': root, 'child': child})
    sc.needs_accounts = []  # Dependency requires TG even though the root does not.
    sc.module.run = lambda ctx: seen.append(ctx.account('tg')['id'])
    job = runner.submit('flow', ['A'])[0]
    assert job.account_platforms == ['tg'], 'frozen child requirements must be included'
    R._execute(job)
    assert job.status == R.PASSED and seen == [tg['id']]
    ctx = DeviceContext('A', account_bindings=job.account_bindings, account_platforms=job.account_platforms)
    with pytest.raises(StepFailed):
        ctx.account('vk')  # Dynamic use must check that accepted ID, not static set only.
    accounts.update(vk['id'], {'status': 'active'})
    assert ctx.account('vk')['id'] == vk['id']
    accounts.update(vk['id'], {'status': 'banned'})
    with pytest.raises(StepFailed):
        ctx.check_cancel()  # Once used dynamically, its status remains guarded.
    accounts.update(tg['id'], {'serial': ''})
    with pytest.raises(StepFailed):
        DeviceContext('A', account_bindings=job.account_bindings, account_platforms=[]).check_cancel()
    child.write_text('def run(ctx):\n    ctx.account(ctx.params["platform"])\n')
    assert R._account_platforms(sc) is None, 'dynamic requirements must remain conservative'


@pytest.mark.parametrize('method', ['click_if_exists', 'click', 'set_text'])
def test_account_status_change_during_element_wait_stops_raw_mutation(setup, monkeypatch, method):
    from farm import context as context_module
    runner, _, _ = setup
    original = account()
    job = runner.submit('flow', ['A'])[0]
    ctx = DeviceContext('A', account_bindings=job.account_bindings)
    actions = []
    class Element:
        def wait(self, timeout):
            accounts.update(original['id'], {'status': 'banned'})
            return True
        def click(self): actions.append('click')
        def set_text(self, value): actions.append('set_text')
    element = Element()
    monkeypatch.setattr(context_module.u2pool, 'get', lambda serial: lambda **selector: element)
    monkeypatch.setattr(ctx, '_settle', lambda *a: None)
    with pytest.raises(StepFailed):
        getattr(ctx, method)(*(['value'] if method == 'set_text' else []), text='synthetic')
    assert not actions
