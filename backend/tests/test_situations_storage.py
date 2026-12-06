"""The two scopes persist separately and stale edits do not erase rules."""
import pytest
from farm import config, situations
from farm.recorder import save, steps
from test_situations_schema import rule


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path / 'data')
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path / 'scenarios')
    items = steps.normalize_steps([{'kind': 'key', 'args': {'name': 'back'}, 'uid': 'a' * 32}])
    save.save('demo', {'name': 'Demo', 'watch_popups': False}, {}, items)
    save.save('other', {'name': 'Other', 'watch_popups': False}, {}, items)
    return items


def test_local_rule_is_embedded_and_legacy_save_preserves_it(isolated):
    result = situations.save_rule(rule(), scenario='demo', command_id='local-create')
    assert result['saved'] is True
    assert save.load_recipe('demo')['situations'][0]['id'] == 'r1'
    assert situations.list_rules('other', 'com.demo')['rules'] == []
    save.save('demo', {'name': 'Changed', 'watch_popups': False}, {}, isolated, overwrite=True)
    assert save.load_recipe('demo')['situations'][0]['id'] == 'r1'
    save.save('demo', {'name': 'Changed', 'watch_popups': False}, {}, isolated, overwrite=True, situations=[])
    assert save.load_recipe('demo')['situations'] == []


def test_application_rule_shared_stale_update_rejected_and_replay_stable(isolated):
    raw = rule(scope='application', scenario='', step_uid='')
    saved = situations.save_rule(raw, command_id='application-create')
    first_revision = saved['rule']['revision']
    repeated = situations.save_rule(raw, command_id='application-create')
    assert repeated == saved
    for scenario in ['demo', 'other']:
        assert situations.list_rules(scenario, 'com.demo')['rules'][0]['id'] == 'r1'
    assert situations.list_rules('demo', 'com.another')['rules'] == []
    changed = dict(saved['rule'], name='Changed')
    newer = situations.save_rule(changed, expected_revision=first_revision, command_id='application-edit')
    assert newer['rule']['revision'] != first_revision
    with pytest.raises(situations.SituationConflict):
        situations.save_rule(changed, expected_revision=first_revision, command_id='stale-edit')
    assert situations.list_rules('demo', 'com.demo')['rules'][0]['name'] == 'Changed'
    with pytest.raises(situations.SituationConflict):
        situations.delete_rule('r1', 'application', package='com.demo', expected_revision=first_revision)
    situations.delete_rule('r1', 'application', package='com.demo', expected_revision=newer['rule']['revision'])
    assert situations.read_application_rules() == []


def test_legacy_writer_cannot_erase_bound_uid(isolated):
    situations.save_rule(rule(), scenario='demo')
    missing_uid = [{'kind': 'key', 'args': {'name': 'back'}}]
    with pytest.raises(ValueError):
        save.save('demo', {'name': 'Changed'}, {}, missing_uid, overwrite=True)
    assert save.load_recipe('demo')['situations'][0]['step_uid'] == 'a' * 32


def test_scope_move_removes_old_copy_and_rolls_back_on_disk_error(isolated, monkeypatch):
    from farm import situation_store
    saved = situations.save_rule(rule(), scenario='demo')['rule']
    general = dict(saved, scope='application', step_uid='')
    real_write = situation_store._write
    def broken(value):
        raise OSError('disk full')
    monkeypatch.setattr(situation_store, '_write', broken)
    with pytest.raises(OSError):
        situations.save_rule(general, scenario='demo', expected_revision=saved['revision'], command_id='move')
    assert save.load_recipe('demo')['situations'][0]['scope'] == 'scenario'
    monkeypatch.setattr(situation_store, '_write', real_write)
    moved = situations.save_rule(general, scenario='demo', expected_revision=saved['revision'], command_id='move')['rule']
    assert save.load_recipe('demo')['situations'] == []
    assert situations.list_rules('other', 'com.demo')['rules'][0]['scope'] == 'application'
    specific = dict(moved, scope='scenario', scenario='other')
    situations.save_rule(specific, scenario='other', expected_revision=moved['revision'], command_id='move-back')
    assert situations.read_application_rules() == []
    assert save.load_recipe('other')['situations'][0]['scope'] == 'scenario'


def test_legacy_save_preserves_picture_used_by_remembered_solution(isolated):
    import base64
    raw = rule(steps=[{'kind': 'click', 'selector': {'call': 'click', 'args': 'text="Позже"'},
                      'crop': 'window_button.png'}])
    save.save('demo', {'name': 'Demo'}, {}, isolated, overwrite=True,
              assets={'window_button.png': base64.b64encode(b'picture').decode()}, situations=[raw])
    save.save('demo', {'name': 'Changed'}, {}, isolated, overwrite=True)
    assert (save.assets_dir('demo') / 'window_button.png').read_bytes() == b'picture'


def test_local_command_recovers_receipt_after_crash_following_recipe_publish(isolated, monkeypatch):
    from farm import situation_store
    original = situation_store._save_recipe
    def crash(*args):
        original(*args)
        raise SystemExit('process died after recipe publication')
    monkeypatch.setattr(situation_store, '_save_recipe', crash)
    raw = rule()
    raw.pop('id')
    with pytest.raises(SystemExit):
        situations.save_rule(raw, scenario='demo', command_id='durable-create')
    committed = save.load_recipe('demo')['situations'][0]
    monkeypatch.setattr(situation_store, '_save_recipe', original)
    situations.save_rule(dict(committed, name='Changed after recovery'), scenario='demo',
                         expected_revision=committed['revision'], command_id='another-editor')
    recovered = situations.save_rule(raw, scenario='demo', command_id='durable-create')
    assert recovered['rule'] == committed
    assert len(situations.list_rules('demo', 'com.demo')['rules']) == 1
    assert situations.save_rule(raw, scenario='demo', command_id='durable-create') == recovered


def test_scope_move_publishes_destination_before_removing_source(isolated, monkeypatch):
    import json
    from farm import situation_store
    local = situations.save_rule(rule(), scenario='demo')['rule']
    general = dict(local, scope='application', step_uid='')
    original = situation_store._save_recipe
    def crash(*args):
        raise SystemExit('before deleting source')
    monkeypatch.setattr(situation_store, '_save_recipe', crash)
    with pytest.raises(SystemExit):
        situations.save_rule(general, scenario='demo', expected_revision=local['revision'], command_id='durable-move')
    registry = json.loads(situation_store.application_registry_path().read_text())
    assert registry['rules'][0]['scope'] == 'application'
    assert save.load_recipe('demo')['situations'][0]['scope'] == 'scenario'
    monkeypatch.setattr(situation_store, '_save_recipe', original)
    recovered = situations.save_rule(general, scenario='demo', expected_revision=local['revision'], command_id='durable-move')
    assert recovered['rule']['scope'] == 'application'
    assert save.load_recipe('demo')['situations'] == []


def test_existing_local_picture_can_move_to_application_without_losing_fallback(isolated):
    import base64
    raw = rule(steps=[{'kind': 'click', 'selector': {'call': 'click', 'args': 'text="Позже"'},
                      'crop': 'window_button.png'}])
    save.save('demo', {'name': 'Demo'}, {}, isolated, overwrite=True,
              assets={'window_button.png': base64.b64encode(b'picture').decode()}, situations=[raw], screen_width=1080)
    local = situations.list_rules('demo', 'com.demo')['rules'][0]
    general = dict(local, scope='application', step_uid='')
    result = situations.save_rule(general, scenario='demo', expected_revision=local['revision'], command_id='move-picture')
    assert base64.b64decode(result['rule']['assets']['window_button.png']) == b'picture'
    assert result['rule']['steps'][0]['crop'] == 'window_button.png'


def test_unreadable_recipe_is_not_silently_overwritten_by_legacy_writer(isolated):
    path = save.recipe_path('demo')
    path.write_text('{broken', encoding='utf-8')
    with pytest.raises(save.SaveError):
        save.save('demo', {'name': 'Changed'}, {}, isolated, overwrite=True)
    assert path.read_text() == '{broken'
