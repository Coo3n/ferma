"""Strict UI account gate, using only synthetic account stores and XML."""
import json
from types import SimpleNamespace
from xml.sax.saxutils import quoteattr

import pytest
from farm import accounts, scenarios, block_catalog
from farm.context import DeviceContext, StepFailed
from farm.recorder import steps, codegen

PKG = 'com.example.profile'
RID = PKG + ':id/login'


def recipe(**args):
    return {'kind': 'account_check', 'args': {'platform': 'vk', 'package': PKG,
            'resource_id': RID, 'timeout': 0, **args}}


def xml(text, count=1, package=PKG, **attrs):
    attrs = {'text': text, 'resource-id': RID, 'package': package,
             'bounds': '[0,0][100,50]', **attrs}
    node = '<node ' + ' '.join(k + '=' + quoteattr(v) for k, v in attrs.items()) + '/>'
    return '<hierarchy>' + node * count + '</hierarchy>'


@pytest.fixture
def rig(monkeypatch, tmp_path):
    monkeypatch.setattr(accounts, 'ACCOUNTS_FILE', tmp_path / 'accounts.json')
    monkeypatch.setattr(accounts, '_items', None)
    def make(login='unique-A', serial='A'):
        acc = accounts.create({'platform': 'vk', 'login': login, 'password': 'private-secret',
                               'serial': serial, 'status': 'active'})
        logs, marker = [], []
        ctx = DeviceContext(serial, logger=logs.append,
                            account_bindings=accounts.snapshot_bindings([serial])[serial])
        monkeypatch.setattr(ctx, 'current_app', lambda: PKG)
        monkeypatch.setattr(ctx, 'dump_hierarchy', lambda: xml(login))
        return ctx, acc, logs, marker
    return make


def execute(ctx, marker):
    source = codegen.render({'name': 'Gate', 'watch_popups': False}, {},
             steps.normalize_steps([recipe(), {'kind': 'key', 'args': {'name': 'home'}}]))
    ctx.key = lambda _: marker.append('next')
    ns = {}
    exec(source, ns)
    ns['run'](ctx)
    return source


@pytest.mark.parametrize('login,serial', [('unique-A', 'A'), ('unique-B', 'B')])
def test_match_uses_each_accepted_account_and_allows_next_step(rig, login, serial):
    ctx, acc, logs, marker = rig(login, serial)
    source = execute(ctx, marker)
    assert marker == ['next']
    payload = '\n'.join(logs)
    assert '"result": "match"' in payload and acc['id'] in payload
    assert '"step_id": "1"' in payload and '"identity_revision"' in payload
    for secret in (login, 'private-secret'):
        assert secret not in source + payload


@pytest.mark.parametrize('case', ['mismatch', 'wrong_package', 'node_wrong_package', 'ambiguous',
    'absent', 'read_error', 'malformed', 'blank', 'masked', 'whitespace', 'binding_changed', 'revision_changed'])
def test_uncertain_or_mismatched_account_never_runs_next_step(rig, monkeypatch, case):
    ctx, acc, logs, marker = rig()
    if case == 'wrong_package':
        monkeypatch.setattr(ctx, 'current_app', lambda: 'other.app')
    def read():
        if case == 'read_error': raise RuntimeError('unique-A private-secret')
        if case == 'binding_changed': accounts.update(acc['id'], {'serial': ''})
        if case == 'revision_changed': accounts.update(acc['id'], {'login': 'unique-B'})
        if case == 'malformed': return 'not XML unique-A private-secret'
        return xml('unique-B' if case == 'mismatch' else '' if case == 'blank' else
                   ' unique-A ' if case == 'whitespace' else 'unique-A',
                   count=2 if case == 'ambiguous' else 0 if case == 'absent' else 1,
                   package='other.app' if case == 'node_wrong_package' else PKG,
                   password='true' if case == 'masked' else 'false')
    monkeypatch.setattr(ctx, 'dump_hierarchy', read)
    with pytest.raises(StepFailed) as err:
        execute(ctx, marker)
    assert marker == []
    payload = '\n'.join(logs) + str(err.value)
    assert '"result": "mismatch"' in payload if case in ('mismatch', 'whitespace') else '"result": "unknown"' in payload
    assert 'unique-A' not in payload and 'unique-B' not in payload and 'private-secret' not in payload
    assert err.value.failure_kind == 'account_screen_check'


def test_cannot_skip_even_via_attempt(rig):
    ctx, _, logs, marker = rig()
    ctx.dump_hierarchy = lambda: xml('wrong')
    with pytest.raises(StepFailed):
        ctx.attempt(lambda: execute(ctx, marker), optional=True, retries=2)
    assert marker == [] and 'пропущен' not in '\n'.join(logs)


@pytest.mark.parametrize('extra', [{'optional': True}, {'retries': 1},
    {'args': {'on_fail': 'skip'}}, {'args': {'resource_id': 'text=unique-A'}},
    {'args': {'resource_id': 'other.app:id/login'}}, {'args': {'platform': 'unknown'}},
    {'args': {'timeout': -1}}, {'args': {'login': 'unique-A'}}])
def test_schema_rejects_bypass_or_unsafe_target(extra):
    raw = recipe()
    raw.update({k:v for k,v in extra.items() if k != 'args'})
    raw['args'].update(extra.get('args', {}))
    with pytest.raises(steps.StepError): steps.normalize_step(raw)


def test_preflight_sees_new_method_and_frozen_dependency(tmp_path):
    source = codegen.render({'name': 'Gate'}, {}, steps.normalize_steps([recipe()]))
    assert scenarios.needs_accounts(source) == ['vk']
    child, root = tmp_path / 'child.py', tmp_path / 'root.py'
    child.write_text(source)
    root.write_text('RECORDED = True\ndef run(ctx):\n    ctx.run("child")\n')
    assert block_catalog._accounts('root', {'root': root, 'child': child}) == (['vk'], True)


def test_no_accepted_snapshot_fails_closed(monkeypatch):
    ctx = DeviceContext('A')
    with pytest.raises(StepFailed):
        ctx.check_account_screen('vk', package=PKG, resource_id=RID, timeout=0)


def test_frozen_runner_scope_includes_check_method(tmp_path):
    from farm.devices import runner
    source = codegen.render({'name': 'Gate'}, {}, steps.normalize_steps([recipe()]))
    child, root = tmp_path / 'child.py', tmp_path / 'root.py'
    child.write_text(source)
    root.write_text('def run(ctx):\n    ctx.run("child")\n')
    sc = SimpleNamespace(key='root', execution_scenarios=SimpleNamespace(paths={'root': root, 'child': child}))
    assert runner._account_platforms(sc) == ['vk']


def test_nested_block_keeps_terminal_private_failure(rig, monkeypatch, tmp_path):
    ctx, _, logs, marker = rig()
    ctx.dump_hierarchy = lambda: xml('wrong')
    sc = SimpleNamespace(error='', key='child', path=tmp_path / 'child.py', params={},
                         module=SimpleNamespace(run=lambda ctx: execute(ctx, marker)))
    monkeypatch.setattr(scenarios, 'get', lambda _: sc)
    monkeypatch.setattr(scenarios, 'resolve_params', lambda *_: {})
    with pytest.raises(StepFailed) as err:
        ctx.optional(lambda: ctx.run('child'))
    assert err.value.private_screen is True
    assert marker == []


def test_retry_cannot_repeat_account_gate(rig):
    ctx, _, logs, marker = rig()
    ctx.dump_hierarchy = lambda: xml('wrong')
    with pytest.raises(StepFailed) as err:
        ctx.retry(lambda: execute(ctx, marker), attempts=2, delay=0)
    assert err.value.private_screen is True
    assert len([line for line in logs if line.startswith('ACCOUNT_CHECK ')]) == 1


def test_binding_changes_during_wait_are_terminal(rig, monkeypatch):
    ctx, acc, logs, _ = rig()
    ctx.dump_hierarchy = lambda: xml('', count=0)
    ctx.sleep = lambda _: accounts.update(acc['id'], {'login': 'changed'})
    with pytest.raises(StepFailed) as err:
        ctx.check_account_screen('vk', package=PKG, resource_id=RID, timeout=1)
    assert err.value.private_screen is True
    assert 'binding_changed' in '\n'.join(logs)


def test_private_step_does_not_save_automatic_screenshot(monkeypatch, tmp_path):
    from farm.devices import runner
    monkeypatch.setattr(runner.control, 'screenshot', lambda *a, **k: pytest.fail('private screenshot'))
    job = SimpleNamespace(step_shots=True, _resume_service=None, _resume_source='')
    runner._step_shot(job, {'status': 'ok', 'private_screen': True})


def test_guard_cannot_swallow_account_gate(rig, monkeypatch, tmp_path):
    from farm import guards
    ctx, _, logs, marker = rig()
    ctx.dump_hierarchy = lambda: xml('wrong')
    sc = SimpleNamespace(error='', key='child', path=tmp_path / 'child.py', params={},
                         module=SimpleNamespace(run=lambda ctx: execute(ctx, marker)))
    monkeypatch.setattr(scenarios, 'get', lambda _: sc)
    monkeypatch.setattr(scenarios, 'resolve_params', lambda *_: {})
    guard = guards.Guard('profile', [], {'run': 'child'}, 1, 'fixture')
    ctx._guards.try_all = lambda current: [guards.GuardEngine._apply(current, guard)]
    with pytest.raises(StepFailed) as err: ctx._rescue()
    assert err.value.private_screen is True and not marker


@pytest.mark.parametrize('actual,result', [('unique-A', 'match'), ('wrong', 'mismatch')])
def test_runner_tracing_records_gate_and_never_collects_private_failure(rig, monkeypatch, tmp_path, actual, result):
    from farm import config
    from farm.devices import runner as R
    ctx, acc, _, marker = rig()
    path = tmp_path / 'gate.py'
    source, mapping = codegen.render_mapped({'name': 'Gate', 'watch_popups': False}, {},
             steps.normalize_steps([recipe(), {'kind': 'key', 'args': {'name': 'home'}}]))
    ns = {}
    exec(compile(source, str(path), 'exec'), ns)
    sc = SimpleNamespace(key='gate', path=path, module=SimpleNamespace(run=ns['run']), error='', params={})
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path / 'artifacts')
    monkeypatch.setattr(R.registry, 'acquire', lambda *_: True)
    monkeypatch.setattr(R.registry, 'release', lambda *_: None)
    monkeypatch.setattr(R.control, 'clear_logcat', lambda *_: None)
    monkeypatch.setattr(R.compatibility_environment, 'capture_run_environment', lambda *_: None)
    monkeypatch.setattr(R.compatibility_environment, 'seal_run_environment', lambda *_: None)
    monkeypatch.setattr(R, '_app_version', lambda *_: None)
    monkeypatch.setattr(R, '_record_failure', lambda *_: None)
    monkeypatch.setattr(R, 'verified_line_map', lambda *_: mapping)
    monkeypatch.setattr(R, '_step_labels', lambda *_: ['Проверить аккаунт на экране', 'Next marker'])
    for name in ('_collect_failure_artifacts', '_mark_failed_step'):
        monkeypatch.setattr(R, name, lambda *_: pytest.fail('must not capture account failure'))
    monkeypatch.setattr(DeviceContext, 'current_app', lambda _: PKG)
    monkeypatch.setattr(DeviceContext, 'dump_hierarchy', lambda _: xml(actual))
    monkeypatch.setattr(DeviceContext, 'key', lambda *_: marker.append('next'))
    shots = []
    monkeypatch.setattr(R.control, 'screenshot', lambda *a, **k: shots.append(1) or b'safe')
    job = R.Job('fixture', 'gate', 'Gate', 'A', 'A', {}, _scenario=sc,
                account_bindings=ctx._account_bindings, step_shots=True)
    R._execute(job)
    assert job.status == ('passed' if result == 'match' else 'failed')
    assert marker == (['next'] if result == 'match' else [])
    assert len(shots) == (1 if result == 'match' else 0)  # only next marker may get a screenshot
    check = job.timeline[0]['account_checks'][0]
    assert check['result'] == result and check['account_id'] == acc['id']
    assert 'shot' not in job.timeline[0] and job.timeline[0]['private_screen'] is True
    payload = json.dumps(job.to_dict(with_log=True))
    assert 'unique-A' not in payload and 'private-secret' not in payload
    report = json.loads((tmp_path / 'artifacts' / 'fixture' / 'report.json').read_text())
    assert report['steps'][0]['account_checks'][0]['result'] == result
    if result == 'mismatch': assert report['error_info']['kind'] == 'account_screen_check'


def test_downloadable_report_includes_account_observation_boundary():
    from farm import report
    html = report.render_html({'steps': [{'i': 0, 'label': 'Check', 'status': 'ok',
        'account_checks': [{'result': 'match', 'platform': 'vk', 'account_id': 'id-A'}]}]}, {})
    assert 'Логин на экране совпал' in html and 'серверную сессию' in html


@pytest.mark.parametrize('content', [
    xml('unique-A', bounds='[-200,0][-100,50]'),
    xml('unique-A', bounds='[0,-100][100,-50]'),
    xml('unique-A', **{'visible-to-user': 'false'}),
    '<hierarchy><node visible-to-user="false">' + xml('unique-A').replace('<hierarchy>', '').replace('</hierarchy>', '') + '</node></hierarchy>',
])
def test_known_hidden_nodes_never_pass(rig, content):
    ctx, _, logs, marker = rig()
    ctx.dump_hierarchy = lambda: content
    with pytest.raises(StepFailed): execute(ctx, marker)
    assert marker == []


@pytest.mark.parametrize('depth', [1, 2])
def test_run_preflight_endpoint_requires_transitive_account(rig, monkeypatch, tmp_path, depth):
    """The actual route handler, not catalog/runner helpers (httpx is unavailable)."""
    from farm import config
    from farm.api import scenarios as api
    source_dir = tmp_path / 'scenarios'
    source_dir.mkdir()
    monkeypatch.setattr(config, 'SCENARIOS_DIR', source_dir)
    monkeypatch.setattr(scenarios, '_cache', {})
    monkeypatch.setattr(scenarios, '_stamps', {})
    monkeypatch.setattr(scenarios.registry, 'get', lambda _: SimpleNamespace(online=True, busy_job=None))
    for i in range(depth):
        (source_dir / f'gate{i}.py').write_text(
            f'RECORDED = True\ndef run(ctx):\n    ctx.run("gate{i + 1}")\n')
    (source_dir / f'gate{depth}.py').write_text(codegen.render(
        {'name': 'Gate', 'watch_popups': False}, {}, steps.normalize_steps([recipe()])))
    rig(serial='other-phone')
    root = scenarios.get('gate0')
    assert root.needs_accounts == []
    endpoint = next(route.endpoint for route in api.router.routes if route.path == '/api/run/preflight')
    missing = endpoint(scenario='gate0', serials=['fixture-phone'])
    assert missing == {'counts': {'no_account': 1}, 'devices': {
        'fixture-phone': {'status': 'no_account', 'platform': 'vk'}}}
    accounts.create({'platform': 'vk', 'serial': 'fixture-phone', 'login': 'private-login', 'status': 'active'})
    ready = endpoint(scenario='gate0', serials=['fixture-phone'])
    assert ready == {'counts': {'ready': 1}, 'devices': {'fixture-phone': {'status': 'ready'}}}
    assert 'private-login' not in json.dumps(ready)
