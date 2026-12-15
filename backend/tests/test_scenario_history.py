import base64

import pytest
from fastapi import HTTPException

from farm import config
from farm.api import recorder
from farm.recorder import save


@pytest.fixture(autouse=True)
def directory(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path)


def write(name, crop=False):
    data = dict(key='sample', meta={'name': name}, steps=[{'kind': 'unlock', 'args': {}}],
                params={}, overwrite=True)
    if crop:
        data.update(screen_width=720, assets={'ok.png': base64.b64encode(b'a').decode()})
        data['steps'] = [dict(kind='click', selector=dict(call='click', args='text="ok"'), crop='ok.png')]
    recorder.save_scenario(data)


def test_preview_restore_and_undo():
    write('A', True)
    before = recorder.recipe('sample')
    assert recorder.scenario_history('sample')['versions'] == []
    write('B')
    current = recorder.recipe('sample')
    version = save.version_list('sample')[0]['id']
    data = recorder.scenario_version('sample', version)
    assert data['revision'] == current['revision']
    with pytest.raises(HTTPException) as stale:
        recorder.scenario_restore('sample', version, {'expected_revision': before['revision']})
    assert stale.value.status_code == 409
    assert recorder.recipe('sample') == current
    recorder.scenario_restore('sample', version, {'expected_revision': current['revision']})
    restored = recorder.recipe('sample')
    for field in ('meta', 'steps', 'assets', 'screen_width'):
        assert restored[field] == before[field]
    assert [v['name'] for v in save.version_list('sample')] == ['B', 'A']
    recorder.scenario_restore('sample', save.version_list('sample')[0]['id'],
                              {'expected_revision': restored['revision']})
    assert recorder.recipe('sample')['meta']['name'] == 'B'
    assert not recorder.recipe('sample')['assets']


def test_retention_and_delete():
    for index in range(13):
        write(str(index))
    assert len(save.version_list('sample')) == 10
    assert save.version_read('sample', '../outside') is None
    save.delete('sample')
    assert save.version_list('sample') == []


def test_no_history_for_unchanged_or_failed_save(monkeypatch):
    write('A')
    current = recorder.recipe('sample')
    recorder.save_scenario(dict(current, overwrite=True))
    assert not save.version_list('sample')
    real = save.os.replace

    def fail(source, target):
        if target.suffix == '.jsonl':
            raise OSError('disk')
        return real(source, target)

    monkeypatch.setattr(save.os, 'replace', fail)
    with pytest.raises(HTTPException):
        write('B')
    assert current == recorder.recipe('sample')
    assert not save.version_list('sample')
