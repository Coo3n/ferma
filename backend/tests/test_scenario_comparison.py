import pytest
from fastapi import HTTPException
from farm import config, versions
from farm.scenario_comparison import compare_steps
from farm.api.scenario_comparison import catalog, compare


def test_insert_does_not_mark_following_steps_changed():
    old = [{'kind': 'click', 'args': {'text': 'A'}}, {'kind': 'back'}]
    diff = compare_steps(old, [old[0], {'kind': 'sleep'}, old[1]])
    assert diff['counts'] == {'added': 1, 'removed': 0, 'changed': 0, 'unchanged': 2}
    assert diff['changes'][0]['after_index'] == 1


def test_nested_change_and_removed_field_are_explicit():
    old = [{'kind': 'type', 'args': {'text': '<script>', 'value': None}, 'optional': True}]
    new = [{'kind': 'type', 'args': {'text': 'next'}}]
    fields = {tuple(item['path']): item for item in compare_steps(old, new)['changes'][0]['fields']}
    assert fields[('args', 'text')]['before'] == '<script>'
    assert fields[('args', 'value')]['before_present'] is True
    assert fields[('args', 'value')]['after_present'] is False
    assert fields[('optional',)]['before'] is True
    assert old[0]['args']['text'] == '<script>'


def test_read_only_api_old_kinds_missing_and_corrupt(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    assert catalog('demo')['versions'] == []
    before, _ = versions.snapshot('demo', [{'kind': 'legacy_unknown', 'args': {'old': 1}}])
    after, _ = versions.snapshot('demo', [])
    raw = (tmp_path / 'ai_versions/demo.json').read_bytes()
    assert catalog('demo')['scope'] == 'ai_saved_steps'
    assert compare('demo', before, after)['counts']['removed'] == 1
    assert (tmp_path / 'ai_versions/demo.json').read_bytes() == raw
    for bad, status in [('0'*12, 404), ('../x', 400)]:
        with pytest.raises(HTTPException) as error:
            compare('demo', before, bad)
        assert error.value.status_code == status
    (tmp_path / 'ai_versions/demo.json').write_text('{broken')
    with pytest.raises(HTTPException) as error:
        catalog('demo')
    assert error.value.status_code == 422


def test_empty_identical_and_reorder():
    assert compare_steps([], [])['counts']['unchanged'] == 0
    a, b = {'kind': 'back'}, {'kind': 'home'}
    assert compare_steps([a, b], [a, b])['changes'] == []
    diff = compare_steps([a, b], [b, a])
    assert diff['counts']['added'] == diff['counts']['removed'] == 1


def test_corruption_is_not_an_empty_history(tmp_path, monkeypatch):
    import json
    from farm.scenario_comparison import read_snapshots, SnapshotError
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    path = tmp_path / 'ai_versions/demo.json'
    path.parent.mkdir()
    for data in [[], {'a': None}, {'a': {'steps': [None]}}, {'a': {'steps': [{'kind': {}}]}}, {'0'*12: {'steps': []}}]:
        path.write_text(json.dumps(data))
        with pytest.raises(SnapshotError):
            read_snapshots('demo')


def test_duplicate_steps_and_old_fields_are_preserved():
    a, b = {'kind': 'sleep'}, {'kind': 'legacy', 'pos': [1, 2], 'note': 'old'}
    result = compare_steps([a, a, b], [a, a, a, {**b, 'note': 'new'}])
    assert result['counts'] == {'added': 1, 'removed': 0, 'changed': 1, 'unchanged': 2}
    changed = next(item for item in result['changes'] if item['kind'] == 'changed')
    assert changed['before']['kind'] == changed['after']['kind'] == 'legacy'
    assert changed['after']['note'] == 'new'
