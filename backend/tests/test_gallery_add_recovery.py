"""A lost add response must recover the same copy, including after restart."""
import asyncio
import importlib
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from test_request_limits import invoke

import pytest
from fastapi import FastAPI

from farm import config, gallery
from farm.api.gallery import router
from farm.recorder import save as saver


@pytest.fixture(params=['code', 'recipe'])
def setup_gallery(tmp_path, monkeypatch, request):
    source, target = tmp_path / 'gallery', tmp_path / 'scenarios'
    source.mkdir()
    target.mkdir()
    monkeypatch.setattr(config, 'GALLERY_DIR', source)
    monkeypatch.setattr(config, 'SCENARIOS_DIR', target)
    if request.param == 'code':
        (source / 'example.py').write_text('NAME = "Example"\ndef run(ctx): pass\n')
    else:
        (source / 'example.recipe.json').write_text(json.dumps({
            'meta': {'name': 'Example'}, 'params': {},
            'steps': [{'kind': 'sleep', 'args': {'seconds': 1}}]}))
    app = FastAPI()
    app.include_router(router)
    return app, source, target, request.param


def post(client, command='command-one', key='example'):
    status, _, body = asyncio.run(invoke(client, path=f'/api/gallery/{key}/add',
        headers=[(b'content-type', b'application/json')],
        chunks=[json.dumps({'command_id': command}).encode()]))
    return SimpleNamespace(status_code=status, json=lambda: json.loads(body))


def test_lost_response_replay_after_restart_returns_original_copy(setup_gallery):
    client, source, target, kind = setup_gallery
    assert post(client).json() == {'key': 'example'}
    for file in source.iterdir():
        file.unlink()
    importlib.reload(gallery)
    replay = post(client)
    assert replay.status_code == 200
    assert replay.json() == {'key': 'example'}
    assert [p.name for p in target.glob('*.py')] == ['example.py']
    if kind == 'recipe':
        assert saver.load_recipe('example')['steps'][0]['kind'] == 'sleep'


def test_new_command_still_creates_deliberate_second_copy(setup_gallery):
    client, _, target, _ = setup_gallery
    assert post(client).json() == {'key': 'example'}
    assert post(client, 'command-two').json() == {'key': 'example_2'}
    assert post(client).json() == {'key': 'example'}
    assert len(list(target.glob('*.py'))) == 2


def test_command_is_bound_to_original_gallery_key(setup_gallery):
    client, _, target, _ = setup_gallery
    assert post(client).status_code == 200
    response = post(client, key='other')
    assert response.status_code == 409
    assert len(list(target.glob('*.py'))) == 1


def test_concurrent_replays_create_one_copy(setup_gallery):
    client, _, target, _ = setup_gallery
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: post(client), range(4)))
    assert [r.json() for r in responses] == [{'key': 'example'}] * 4
    assert len(list(target.glob('*.py'))) == 1


def test_receipt_write_failure_after_publication_recovers_without_copying(setup_gallery, monkeypatch):
    from farm import gallery_add_store as store
    client, source, target, _ = setup_gallery
    original = store._receipt
    def fail_completion(path, value):
        if value['done']:
            raise OSError('disk interrupted after copy publication')
        return original(path, value)
    monkeypatch.setattr(store, '_receipt', fail_completion)
    assert post(client).status_code == 500
    assert [p.name for p in target.glob('*.py')] == ['example.py']
    for path in source.iterdir():
        path.unlink()
    importlib.reload(store)
    assert post(client).json() == {'key': 'example'}
    assert len(list(target.glob('*.py'))) == 1


def test_prepared_command_reserves_target_and_rejects_unrelated_identical_file(setup_gallery, monkeypatch):
    from farm import gallery_add_store as store
    client, _, target, _ = setup_gallery
    original = store._publish
    monkeypatch.setattr(store, '_publish', lambda *args: (_ for _ in ()).throw(OSError('before publish')))
    assert post(client).status_code == 500
    monkeypatch.setattr(store, '_publish', original)
    assert post(client, 'another-command').json() == {'key': 'example_2'}
    # Even identical data must not be mistaken for this command's publication.
    data = (target / '.gallery-add/command-one/code').read_bytes()
    (target / 'example.py').write_bytes(data)
    assert post(client).status_code == 409
    assert (target / 'example.py').read_bytes() == data
    assert not (target / 'example_3.py').exists()


def test_unknown_command_source_is_404(setup_gallery):
    client, _, _, _ = setup_gallery
    assert post(client, key='absent').status_code == 404


@pytest.mark.parametrize('bad', ['', '../x', 'with space', None, 123, 'x' * 129])
def test_invalid_command_is_rejected_before_copying(setup_gallery, bad):
    client, _, target, _ = setup_gallery
    assert post(client, bad).status_code == 422
    assert not list(target.glob('*.py'))


def test_completed_command_does_not_recreate_deleted_copy(setup_gallery):
    client, _, target, _ = setup_gallery
    assert post(client).json() == {'key': 'example'}
    (target / 'example.py').unlink()
    replay = post(client)
    assert replay.status_code == 200
    assert replay.json() == {'key': 'example', 'missing': True}
    assert not list(target.glob('*.py'))


def test_legacy_add_does_not_take_a_prepared_commands_name(setup_gallery, monkeypatch):
    from farm import gallery_add_store as store
    _, _, target, _ = setup_gallery
    original = store._publish
    monkeypatch.setattr(store, '_publish', lambda *args: (_ for _ in ()).throw(OSError('before publish')))
    with pytest.raises(saver.SaveIOError):
        gallery.add('example', command_id='pending-command')
    monkeypatch.setattr(store, '_publish', original)
    assert gallery.add('example') == 'example_2'
    assert gallery.add('example', command_id='pending-command') == 'example'


def test_recipe_partial_publication_rejects_replaced_companion(setup_gallery, monkeypatch):
    from farm import gallery_add_store as store
    client, _, target, kind = setup_gallery
    if kind != 'recipe':
        pytest.skip('recipe companion only')
    original = store._publish
    def fail_code(source, destination, digest):
        if source.name == 'code':
            raise OSError('interrupted between recipe and code')
        return original(source, destination, digest)
    monkeypatch.setattr(store, '_publish', fail_code)
    assert post(client).status_code == 500
    recipe = target / 'example_assets/recipe.json'
    assert recipe.exists() and not (target / 'example.py').exists()
    replacement = target / 'replacement.json'
    replacement.write_bytes(recipe.read_bytes())
    replacement.replace(recipe)
    monkeypatch.setattr(store, '_publish', original)
    assert post(client).status_code == 409
    assert not list(target.glob('*.py'))


def test_no_recipe_is_published_beside_an_unrelated_reserved_code_file(setup_gallery, monkeypatch):
    from farm import gallery_add_store as store
    client, _, target, kind = setup_gallery
    if kind != 'recipe':
        pytest.skip('recipe companion only')
    original = store._publish
    monkeypatch.setattr(store, '_publish', lambda *args: (_ for _ in ()).throw(OSError('before publish')))
    assert post(client).status_code == 500
    (target / 'example.py').write_bytes((target / '.gallery-add/command-one/code').read_bytes())
    monkeypatch.setattr(store, '_publish', original)
    assert post(client).status_code == 409
    assert not (target / 'example_assets/recipe.json').exists()
