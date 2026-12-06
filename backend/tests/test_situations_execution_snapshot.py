"""Accepted recovery code and its dependencies cannot change under a run."""
from pathlib import Path
import pytest
from farm import config, execution, scenarios, situations
from farm.recorder import save, steps, trial, codegen
from test_situations_schema import rule


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path / 'data')
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path / 'scenarios')
    items = steps.normalize_steps([{'kind': 'key', 'args': {'name': 'back'}, 'uid': 'a' * 32}])
    meta = {'name': 'Demo', 'watch_popups': False, 'human': False}
    root = save.save('demo', meta, {}, items)
    child = save.save('child', meta, {}, steps.normalize_steps([{'kind': 'sleep', 'args': {'seconds': 1}}]))
    return root, child, meta, items


def test_frozen_local_rule_captures_call_and_accepted_child_revision(project):
    root, child, meta, items = project
    raw = rule(steps=[{'kind': 'call', 'args': {'scenario': 'child'}}])
    situations.save_rule(raw, scenario='demo')
    original = execution.freeze(scenarios._load_file(root))
    catalog = original.execution_scenarios
    assert catalog.situation_rules['demo'][0]['id'] == 'r1'
    assert 'child' in original.execution_dependencies
    old_revision = catalog.get('child').execution_revision
    save.save('child', dict(meta, name='Changed'), {}, items, overwrite=True)
    newer = execution.freeze(scenarios._load_file(root))
    assert catalog.get('child').execution_revision == old_revision
    assert newer.execution_dependencies['child'] != old_revision
    assert execution.bundle_info(scenarios._load_file(root))['revision'] == newer.execution_bundle_revision


def test_application_registry_changes_only_future_bundle(project):
    root, child, meta, items = project
    raw = rule(scope='application', scenario='', step_uid='',
               steps=[{'kind': 'call', 'args': {'scenario': 'child'}}])
    result = situations.save_rule(raw, command_id='create')
    accepted = execution.freeze(scenarios._load_file(root))
    situations.save_rule(dict(result['rule'], name='New version'),
                         expected_revision=result['rule']['revision'], command_id='edit')
    newer = execution.freeze(scenarios._load_file(root))
    assert accepted.execution_scenarios.situation_rules['demo'][0]['name'] == 'Прокрутить каталог'
    assert newer.execution_scenarios.situation_rules['demo'][0]['name'] == 'New version'
    assert newer.execution_bundle_revision != accepted.execution_bundle_revision
    assert 'child' in accepted.execution_dependencies
    assert execution.bundle_info(scenarios._load_file(root))['revision'] == newer.execution_bundle_revision


def test_command_receipt_does_not_change_accepted_behavior_identity(project):
    root, child, meta, items = project
    saved = situations.save_rule(rule(scope='application', scenario='', step_uid=''), command_id='create')
    initial = execution.bundle_info(scenarios._load_file(root))['revision']
    situations.save_rule(saved['rule'], expected_revision=saved['rule']['revision'], command_id='no-op-edit')
    assert execution.bundle_info(scenarios._load_file(root))['revision'] == initial


def test_application_picture_is_portable_and_part_of_frozen_bundle(project):
    import base64
    root, child, meta, items = project
    raw = rule(scope='application', scenario='', step_uid='',
               steps=[{'kind': 'click', 'selector': {'call': 'click', 'args': 'text="Позже"'}, 'crop': 'close.png'}],
               assets={'close.png': base64.b64encode(b'portable-image').decode()}, screen_width=1080)
    saved = situations.save_rule(raw, command_id='portable')['rule']
    accepted = execution.freeze(scenarios._load_file(root))
    directory = accepted.execution_scenarios.situation_assets[saved['revision']]
    assert (directory / 'close.png').read_bytes() == b'portable-image'
    assert execution.bundle_info(scenarios._load_file(root))['revision'] == accepted.execution_bundle_revision


def test_disabled_rule_can_be_disabled_after_its_child_was_deleted(project):
    root, child, meta, items = project
    raw = rule(scope='application', scenario='', step_uid='',
               steps=[{'kind': 'call', 'args': {'scenario': 'child'}}])
    saved = situations.save_rule(raw, command_id='create')['rule']
    save.delete('child')
    situations.save_rule(dict(saved, enabled=False), expected_revision=saved['revision'], command_id='disable')
    accepted = execution.freeze(scenarios._load_file(root))
    assert accepted.execution_scenarios.situation_rules['demo'][0]['enabled'] is False
    assert 'child' not in accepted.execution_dependencies


def test_call_cannot_use_stale_recipe_to_hide_manually_changed_python(project):
    root, child, meta, items = project
    child.write_text(child.read_text() + '\n# changed outside recorder\n', encoding='utf-8')
    with pytest.raises(ValueError):
        situations.save_rule(rule(steps=[{'kind': 'call', 'args': {'scenario': 'child'}}]), scenario='demo')


def test_trial_draft_keeps_rule_and_step_uid(project):
    root, child, meta, items = project
    draft = {'meta': meta, 'params': {}, 'steps': items, 'situations': [rule()]}
    frozen = trial.freeze_draft(draft)
    assert frozen.execution_recipe['steps'][0]['uid'] == 'a' * 32
    assert frozen.execution_scenarios.situation_rules[frozen.key][0]['step_uid'] == 'a' * 32


def test_new_branch_explicit_unknown_policy_roundtrips_and_reaches_context():
    branch = steps.normalize_steps([{'kind': 'branch', 'args': {'name': 'Choice', 'on_unknown': 'ask'},
                                     'arms': [{'name': 'Known', 'any': ['text="Known"'], 'run': ''}]}])
    source = codegen.render({'name': 'Demo', 'watch_popups': False}, {}, branch)
    captured = {}
    class Context:
        def which_screen(self, variants, **kwargs):
            captured.update(kwargs)
            return ''
    module = {}
    exec(source, module)
    module['run'](Context())
    assert captured['on_unknown'] == 'ask'
    assert captured['strict'] is True
    strict = steps.normalize_step({'kind': 'branch', 'args': {'name': 'Choice', 'strict': True},
                                   'arms': [{'name': 'Known', 'any': ['text="Known"'], 'run': ''}]})
    assert strict['args']['strict'] is True
    with pytest.raises(ValueError):
        steps.normalize_step({'kind': 'branch', 'args': {'name': 'Bad', 'on_unknown': 'guess'},
                              'arms': [{'name': 'Known', 'any': ['text="Known"'], 'run': ''}]})
