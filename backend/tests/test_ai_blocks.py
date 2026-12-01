"""Fixture-only composition: no device or network model calls."""
import json
import pytest
from farm import ai_blocks, config, execution, scenarios
from farm.recorder import save, steps
from farm.vlm import client

@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path)
    scenarios._cache.clear()
    params = {'package': {'label': 'Private label', 'default': 'com.private.default'}, 'delay': {'label': 'Delay', 'default': 2}}
    recipe = [steps.normalize_step({'kind': 'launch_app', 'args': {'package': 'com.example'}, 'param': 'package'}),
              steps.normalize_step({'kind': 'sleep', 'args': {'seconds': 2}, 'param': 'delay'})]
    save.save('settings', {'name': 'Открыть настройки', 'description': 'private source description'}, params, recipe)
    frozen = execution.freeze(scenarios.get('settings'))
    jobs = [{'id': 'clean', 'scenario_key': 'settings', 'status': 'passed', 'finished_at': 10,
             'execution_bundle_revision': frozen.execution_bundle_revision, 'operator_actions': [],
             'review_flags': [], 'degraded': False, 'start_step': 0, 'stop_step': None,
             'step_total': 2, 'timeline': [{'i': 0, 'status': 'ok'}, {'i': 1, 'status': 'ok'}]}]
    selected = [{'key': 'settings', 'bundle_revision': frozen.execution_bundle_revision}]
    yield tmp_path, jobs, selected
    scenarios._cache.clear()

def reply(monkeypatch, data, callback=None):
    calls = []
    def chat(messages, **kwargs):
        calls.append(messages)
        if callback: callback()
        return json.dumps(data)
    monkeypatch.setattr(client, 'chat', chat)
    return calls

def test_composition_expands_server_recipe_once_and_hides_source_defaults(library, monkeypatch):
    _, jobs, selected = library
    calls = reply(monkeypatch, {'blocks': [{'key': 'settings', 'params': {'package': 'com.android.settings', 'delay': 3}}]})
    result = ai_blocks.draft('Открыть настройки', [], selected, jobs)
    assert len(calls) == 1
    prompt = json.dumps(calls)
    for private in ('com.private.default', 'com.example', 'Private label', 'private source description', 'code_sha256'):
        assert private not in prompt
    assert [s['kind'] for s in result['steps']] == ['launch_app', 'sleep']
    assert result['steps'][0]['args']['package'] == 'com.android.settings'
    assert result['steps'][1]['args']['seconds'] == 3
    assert all(s['param'] is None for s in result['steps'])
    assert result['composition']['verification'] == 'unverified'
    assert result['composition']['blocks'][0]['bundle_revision'] == selected[0]['bundle_revision']

@pytest.mark.parametrize('choice,code', [
    ({'key': 'missing', 'params': {}}, 'unknown_block'),
    ({'key': 'settings', 'params': {'arbitrary': 2}}, 'changed_params'),
    ({'key': 'settings', 'params': {'delay': True}}, 'changed_params'),
    ({'key': 'settings', 'params': {'delay': '3'}}, 'changed_params'),
    ({'key': 'settings', 'params': {}, 'python': 'import os'}, 'invalid_plan'),
])
def test_rejects_untrusted_model_choices(library, monkeypatch, choice, code):
    _, jobs, selected = library
    reply(monkeypatch, {'blocks': [choice]})
    with pytest.raises(ai_blocks.BlockError) as err: ai_blocks.draft('task', [], selected, jobs)
    assert err.value.code == code

def test_changed_bundle_before_model_costs_no_call(library, monkeypatch):
    path, jobs, selected = library
    (path / 'settings_assets' / 'changed.txt').write_text('new asset')
    calls = reply(monkeypatch, {'blocks': []})
    with pytest.raises(ai_blocks.BlockError) as err: ai_blocks.draft('task', [], selected, jobs)
    assert err.value.code == 'stale_bundle'
    assert not calls

def test_changed_bundle_during_model_never_returns_stale_steps(library, monkeypatch):
    path, jobs, selected = library
    reply(monkeypatch, {'blocks': [{'key': 'settings', 'params': {}}]},
          lambda: (path / 'settings_assets' / 'changed.txt').write_text('changed'))
    with pytest.raises(ai_blocks.BlockError) as err: ai_blocks.draft('task', [], selected, jobs)
    assert err.value.code == 'stale_bundle'

def test_missing_and_unverified_are_explicit(library, monkeypatch):
    _, jobs, selected = library
    calls = reply(monkeypatch, {'blocks': []})
    with pytest.raises(ai_blocks.BlockError) as err:
        ai_blocks.draft('task', [], [{'key': 'missing', 'bundle_revision': 'x'}], jobs)
    assert err.value.code == 'missing_block'
    with pytest.raises(ai_blocks.BlockError) as err: ai_blocks.draft('task', [], selected, [])
    assert err.value.code == 'unverified_block'
    assert not calls

def test_account_login_title_is_metadata_not_a_secret_screen(library, monkeypatch):
    _, jobs, selected = library
    original = ai_blocks.block_catalog.catalog
    def titled(evidence):
        rows = original(evidence)
        for row in rows:
            row['name'] = 'Проверка входа в аккаунт'
        return rows
    monkeypatch.setattr(ai_blocks.block_catalog, 'catalog', titled)
    assert ai_blocks.catalog(jobs)[0]['eligible']
    reply(monkeypatch, {'blocks': [{'key': 'settings', 'params': {}}]})
    assert ai_blocks.draft('Проверить экран', [], selected, jobs)['status'] == 'steps'

@pytest.mark.parametrize('kind,args', [('shell', {'cmd': 'id'}), ('call', {'scenario': 'settings'}), ('unlock', {})])
def test_unsafe_saved_blocks_are_not_offered(library, kind, args):
    _, jobs, _ = library
    save.save('unsafe', {'name': 'Unsafe'}, {}, [steps.normalize_step({'kind': kind, 'args': args})])
    frozen = execution.freeze(scenarios.get('unsafe'))
    jobs.append(dict(jobs[0], scenario_key='unsafe', execution_bundle_revision=frozen.execution_bundle_revision,
                     step_total=1, timeline=[{'i': 0, 'status': 'ok'}]))
    row = next(b for b in ai_blocks.catalog(jobs) if b['key'] == 'unsafe')
    assert not row['eligible']
    assert steps.label_of({'kind': kind}) in row['reason']
    assert 'шаг 1' in row['reason']
    assert 'id' not in row['reason']  # Never show shell arguments or other payloads.

def test_model_cannot_add_free_steps(library, monkeypatch):
    _, jobs, selected = library
    reply(monkeypatch, {'blocks': [{'key': 'settings', 'params': {}}], 'steps': [{'kind': 'shell'}]})
    with pytest.raises(ai_blocks.BlockError) as err: ai_blocks.draft('task', [], selected, jobs)
    assert err.value.code == 'invalid_plan'

def test_generated_replay_runs_without_model_and_without_live_calls(library, monkeypatch):
    from types import SimpleNamespace
    from farm.recorder import codegen
    _, jobs, selected = library
    calls = reply(monkeypatch, {'blocks': [{'key': 'settings', 'params': {}}]})
    result = ai_blocks.draft('task', [], selected, jobs)
    namespace = {}
    exec(codegen.render({'name': 'Composed', 'watch_popups': False}, {}, result['steps']), namespace)
    invoked = []
    namespace['run'](SimpleNamespace(launch_app=lambda p: invoked.append(p), sleep=lambda s: invoked.append(s)))
    assert invoked == ['com.private.default', 2]
    assert len(calls) == 1


def test_route_uses_blocks_even_with_vision_phone(library, monkeypatch):
    from types import SimpleNamespace
    from farm.api import ai
    _, jobs, selected = library
    monkeypatch.setattr(ai.settings, 'get', lambda: SimpleNamespace(url='fixture://model', vision='yes', enabled=True))
    monkeypatch.setattr(ai, '_block_jobs', lambda: jobs)
    monkeypatch.setattr(ai.vlm_plan, 'plan', lambda *a: pytest.fail('vision must not receive a phone screenshot'))
    calls = reply(monkeypatch, {'blocks': [{'key': 'settings', 'params': {}}]})
    result = ai.draft({'task': 'Открыть настройки', 'serial': 'fixture-phone', 'use_blocks': True, 'blocks': selected})
    assert result['version']
    assert result['composition']['verification'] == 'unverified'
    assert len(calls) == 1


def test_changed_params_revision_is_rejected_before_model(library, monkeypatch):
    _, jobs, selected = library
    old = save.load_recipe('settings')
    old['params']['delay']['default'] = 'different type'
    save.save('settings', old['meta'], old['params'], old['steps'], overwrite=True)
    calls = reply(monkeypatch, {'blocks': []})
    with pytest.raises(ai_blocks.BlockError) as err: ai_blocks.draft('task', [], selected, jobs)
    assert err.value.code == 'stale_bundle'
    assert not calls


def test_unsupported_unverified_block_explains_real_limitation(library):
    path, _, _ = library
    (path / 'manual.py').write_text("NAME='Manual'\ndef run(ctx):\n    pass\n")
    row = next(b for b in ai_blocks.catalog([]) if b['key'] == 'manual')
    assert 'конструктора' in row['reason']


def test_secret_parameter_name_never_goes_to_model(library, monkeypatch):
    _, jobs, selected = library
    # Existing malformed/private schema is rejected even when bundle evidence is present.
    with pytest.raises(ai_blocks.BlockError):
        ai_blocks._params({'api_token': {'default': 'private-token'}})


def test_literal_type_parameter_does_not_turn_into_random_phrase(library, monkeypatch):
    _, jobs, selected = library
    old = save.load_recipe('settings')
    typed = steps.normalize_step({'kind': 'type', 'args': {'value': ''}, 'param': 'text'})
    save.save('settings', old['meta'], {'text': {'label': 'Text', 'default': 'plain'}}, [typed], overwrite=True)
    frozen = execution.freeze(scenarios.get('settings'))
    jobs[0].update(execution_bundle_revision=frozen.execution_bundle_revision, step_total=1, timeline=[{'i': 0, 'status': 'ok'}])
    selected[0]['bundle_revision'] = frozen.execution_bundle_revision
    reply(monkeypatch, {'blocks': [{'key': 'settings', 'params': {'text': '{one|two}'}}]})
    with pytest.raises(ai_blocks.BlockError) as err: ai_blocks.draft('task', [], selected, jobs)
    assert err.value.code == 'changed_params'

@pytest.mark.parametrize('spec', [
    {'private': True}, {'secret': True}, {'sensitive': True}, {'persist': False},
    {'type': 'password'}, {'label': 'API token'}, {'help': 'Account login'},
])
def test_private_parameter_metadata_blocks_model_schema(spec):
    with pytest.raises(ai_blocks.BlockError): ai_blocks._params({'value': {'default': '', **spec}})

@pytest.mark.parametrize('spec,value', [
    ({'type': 'integer', 'default': 1.0}, 1.5),
    ({'type': 'number', 'default': 2, 'min': 1}, 0),
    ({'type': 'number', 'default': 2, 'max': 3}, 4),
    ({'default': 'one', 'enum': ['one', 'two']}, 'three'),
    ({'default': 'one', 'options': ['one', 'two']}, 'three'),
    ({'required': True, 'default': ''}, ''),
])
def test_declared_constraints_validate_model_parameters(spec, value):
    params = ai_blocks._params({'value': spec})
    block = {'params': params, 'recipe': {'params': {'value': spec}}}
    with pytest.raises(ai_blocks.BlockError): ai_blocks._values(block, {'value': value})

def test_required_empty_default_stays_required_and_rejects_omission():
    spec = {'required': True, 'default': ''}
    params = ai_blocks._params({'value': spec})
    assert params['value']['required'] is True
    with pytest.raises(ai_blocks.BlockError): ai_blocks._values({'params': params, 'recipe': {'params': {'value': spec}}}, {})

def test_number_schema_accepts_integer_without_exposing_options():
    spec = {'type': 'float', 'default': 1, 'min': 0, 'max': 4, 'options': [1, 2]}
    params = ai_blocks._params({'value': spec})
    assert params['value']['type'] == 'number'
    assert 'options' not in params['value']
    assert ai_blocks._values({'params': params, 'recipe': {'params': {'value': spec}}}, {'value': 2}) == {'value': 2}
