"""Persistence regressions: isolated files, no devices or server lifecycle."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from farm import config, guards
from farm.api import detours as api


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'GUARDS_DIR', tmp_path / 'guards')
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path / 'scenarios')
    guards._cache.clear()
    return config.GUARDS_DIR


def add(name='rule', package=''):
    return api.add_rule({'name': name, 'package': package,
                         'when': [{'text': 'Close'}], 'action': {'key': 'BACK'}})


def read(root, name='global.json'):
    return json.loads((root / name).read_text('utf-8'))


def overlap(monkeypatch, first, second):
    """Hold first read while the other request starts; tolerate serialization.

    Without a mutation lock the second call finishes with the old snapshot.
    With a lock it waits until first is released. No barrier inside the lock.
    """
    ready, release, started = threading.Event(), threading.Event(), threading.Event()
    real_read = Path.read_text
    first_thread = []

    def held_read(path, *args, **kwargs):
        value = real_read(path, *args, **kwargs)
        if threading.get_ident() == first_thread[0] and not ready.is_set():
            ready.set()
            assert release.wait(5)
        return value

    def first_call():
        first_thread.append(threading.get_ident())
        return first()

    def second_call():
        started.set()
        return second()

    monkeypatch.setattr(Path, 'read_text', held_read)
    with ThreadPoolExecutor(max_workers=2) as pool:
        one = pool.submit(first_call)
        if not ready.wait(5):
            one.result(timeout=1)
            pytest.fail('first mutation did not reach persisted read')
        two = pool.submit(second_call)
        assert started.wait(5)
        try:
            # Give an unlocked second writer time to finish, without requiring
            # it to enter a critical section held by the first request.
            from concurrent.futures import TimeoutError
            try:
                two.result(timeout=0.15)
            except TimeoutError:
                pass
        finally:
            release.set()
        return one.result(timeout=5), two.result(timeout=5)


@pytest.mark.parametrize('operation', ['add', 'delete', 'edit', 'move', 'teach'])
def test_concurrent_mutations_keep_both_changes(sandbox, monkeypatch, operation):
    add('original')
    if operation == 'add':
        first = lambda: add('first')
        expected = {'original', 'first', 'second'}
    elif operation == 'delete':
        first = lambda: api.delete_rule('original')
        expected = {'second'}
    elif operation == 'edit':
        first = lambda: api.edit_rule({'name': 'original', 'action': {'key': 'HOME'}})
        expected = {'original', 'second'}
    elif operation == 'move':
        first = lambda: api.edit_rule({'name': 'original', 'to_package': 'app.target'})
        expected = {'second'}
    else:
        first = lambda: api.create_detour({'key': 'teach', 'when': {'text': 'Close'},
                                          'steps': [{'kind': 'click', 'args': {},
                                                     'selector': {'call': 'click', 'args': 'text="Close"'}}]})
        expected = {'original', 'teach', 'second'}
    overlap(monkeypatch, first, lambda: add('second'))
    assert {rule['name'] for rule in read(sandbox)} == expected
    if operation == 'edit':
        assert next(r for r in read(sandbox) if r['name'] == 'original')['action'] == {'key': 'HOME'}
    if operation == 'move':
        assert read(sandbox, 'app.target.json')[0]['name'] == 'original'


def test_concurrent_names_are_unique(sandbox, monkeypatch):
    add('seed')
    overlap(monkeypatch, lambda: add('same'), lambda: add('same'))
    assert {r['name'] for r in read(sandbox)} == {'seed', 'same', 'same (2)'}


@pytest.mark.parametrize('failure', ['destination', 'source', 'rollback'])
def test_move_write_failures_preserve_original(sandbox, monkeypatch, failure):
    add('original')
    add('existing', 'app.target')
    original, destination = read(sandbox), read(sandbox, 'app.target.json')
    real_write = api._write_rules
    writes = 0

    def fail_write(path, rules):
        nonlocal writes
        writes += 1
        if (failure == 'destination' and path.name == 'app.target.json'
                or failure in {'source', 'rollback'} and path.name == 'global.json'
                or failure == 'rollback' and writes == 3):
            raise OSError('injected disk failure')
        return real_write(path, rules)

    monkeypatch.setattr(api, '_write_rules', fail_write)
    with pytest.raises(OSError):
        api.edit_rule({'name': 'original', 'to_package': 'app.target'})
    assert read(sandbox) == original
    if failure != 'rollback':
        assert read(sandbox, 'app.target.json') == destination
    else:
        assert {r['name'] for r in read(sandbox, 'app.target.json')} == {'existing', 'original'}


def test_failed_publish_preserves_file_and_cached_rule(sandbox, monkeypatch):
    add('original')
    before = (sandbox / 'global.json').read_bytes()
    assert [g.name for g in guards.load()] == ['original']
    import os
    def fail_replace(*args):
        raise OSError('injected replace failure')
    monkeypatch.setattr(os, 'replace', fail_replace)
    with pytest.raises(OSError):
        add('second')
    assert (sandbox / 'global.json').read_bytes() == before
    assert [g.name for g in guards.load()] == ['original']
    assert list(sandbox.iterdir()) == [sandbox / 'global.json']


@pytest.mark.parametrize('contents', ['{broken', '{"not": "a list"}'])
def test_unreadable_rules_are_not_overwritten(sandbox, contents):
    sandbox.mkdir()
    path = sandbox / 'global.json'
    path.write_text(contents)
    with pytest.raises((ValueError, OSError)):
        add('new')
    assert path.read_text() == contents


def test_concurrent_scenario_toggles_preserve_both(sandbox, monkeypatch):
    guards.set_scenario_off('seed', True)
    overlap(monkeypatch, lambda: guards.set_scenario_off('first', True),
            lambda: api.scenario_rules_toggle('second', {'off': True}))
    assert guards.scenarios_off() == {'seed', 'first', 'second'}


def test_concurrent_ignored_obstacles_preserve_both(sandbox, monkeypatch):
    monkeypatch.setattr(api, 'scan_obstacles', lambda package: [])
    api.ignore_obstacle({'job': 'seed', 'file': 'obstacle.json'})
    overlap(monkeypatch, lambda: api.ignore_obstacle({'job': 'first', 'file': 'obstacle.json'}),
            lambda: api.ignore_obstacle({'job': 'second', 'file': 'obstacle.json'}))
    assert api._ignored() == {'seed/obstacle.json', 'first/obstacle.json', 'second/obstacle.json'}


@pytest.mark.parametrize('stage', ['write', 'fsync'])
def test_failed_staging_preserves_original(sandbox, monkeypatch, stage):
    add('original')
    before = (sandbox / 'global.json').read_bytes()
    if stage == 'write':
        def fail_dump(data, stream, **kwargs):
            stream.write('[{"partial":')
            raise OSError('injected write failure')
        monkeypatch.setattr(json, 'dump', fail_dump)
    else:
        import os
        def fail_fsync(fd):
            raise OSError('injected fsync failure')
        monkeypatch.setattr(os, 'fsync', fail_fsync)
    with pytest.raises(OSError):
        add('second')
    assert (sandbox / 'global.json').read_bytes() == before
    assert list(sandbox.iterdir()) == [sandbox / 'global.json']


def test_failed_move_removes_new_destination_on_rollback(sandbox, monkeypatch):
    add('original')
    real_write = api._write_rules
    def fail_source(path, rules):
        if path.name == 'global.json':
            raise OSError('injected source failure')
        return real_write(path, rules)
    monkeypatch.setattr(api, '_write_rules', fail_source)
    with pytest.raises(OSError):
        api.edit_rule({'name': 'original', 'to_package': 'app.target'})
    assert [r['name'] for r in read(sandbox)] == ['original']
    assert not (sandbox / 'app.target.json').exists()
    assert [g.name for g in guards.load('app.target')] == ['original']


def test_move_resolves_name_collision_and_refreshes_engine(sandbox):
    add('same')
    add('same', 'app.target')
    assert len(guards.load('app.target')) == 2
    result = api.edit_rule({'name': 'same', 'to_package': 'app.target'})
    assert result == {'ok': True, 'name': 'same (2)'}
    assert read(sandbox) == []
    assert [g.name for g in guards.load('app.target')] == ['same', 'same (2)']


def test_move_and_destination_add_preserve_both(sandbox, monkeypatch):
    add('original')
    add('existing', 'app.target')
    overlap(monkeypatch, lambda: api.edit_rule({'name': 'original', 'to_package': 'app.target'}),
            lambda: add('second', 'app.target'))
    assert read(sandbox) == []
    assert {r['name'] for r in read(sandbox, 'app.target.json')} == {'original', 'existing', 'second'}
