"""No ADB access. Exercise the real idle_action reservation and device routes."""
import pytest
from fastapi import HTTPException

from farm.api import devices
from farm.control import preparation as prep
from farm.devices.registry import Registry, Device

def check(profile='shoot'):
    return devices.preview_preparation('a', profile)


def rejected(action, *args, **kwargs):
    with pytest.raises(HTTPException) as current:
        action(*args, **kwargs)
    assert current.value.status_code == 409



@pytest.fixture
def lab(monkeypatch):
    reg = Registry()
    d = reg._devices['a'] = Device(serial='a', state='device')
    monkeypatch.setattr(devices, 'registry', reg)
    monkeypatch.setattr(prep, '_sessions', {})
    values = {k: '1.0' for _, k, _ in prep.FARM_SETTINGS}
    values.update(screen_off_timeout='30000', stay_on_while_plugged_in='4')
    writes = []

    def read(serial, scope, key):
        assert serial == 'a' and d.busy_action
        assert not reg.acquire(serial, 'other-job')
        return values[key]

    def write(serial, scope, key, value):
        assert serial == 'a' and d.busy_action
        writes.append((key, value))
        values[key] = value

    monkeypatch.setattr(prep, 'read', read)
    monkeypatch.setattr(prep, 'write', write)
    return d, values, writes


def change(token, action='apply', profile='shoot'):
    return devices.change_preparation('a', profile, action, token)


def test_preview_only_and_verified_restore(lab):
    d, values, writes = lab
    before = values.copy()
    preview = check()
    assert not writes and not d.busy_action and len(preview['rows']) == 2
    result = change(preview['token'])
    assert result['restore'] and len(writes) == 2
    assert values['stay_on_while_plugged_in'] == '7'  # preserve wireless power
    assert values['animator_duration_scale'] == '1.0'
    assert all(r['status'] == 'applied' for r in result['rows'])
    preview = check()
    assert all(r['status'] == 'same' for r in preview['rows'])
    change(preview['token'])
    assert len(writes) == 2
    assert change(result['restore'], 'restore')['restore'] is None
    assert values == before
    rejected(change, result['restore'], 'restore')


def test_conflicting_changes_never_overwritten(lab):
    d, values, writes = lab
    preview = check('run')
    rejected(change, preview['token'])
    values['screen_off_timeout'] = '60000'
    rejected(change, preview['token'], profile='run')
    assert not writes
    token = check('run')['token']
    undo = change(token, profile='run')['restore']
    values['window_animation_scale'] = '0.5'
    resp = change(undo, 'restore')
    assert resp['rows'][0]['status'] == 'conflict'
    assert values['window_animation_scale'] == '0.5'
    assert values['screen_off_timeout'] == '60000'


def test_unavailable_stale_and_invalid(lab):
    d, _, writes = lab
    token = check()['token']
    d.busy_job = 'busy'
    rejected(check)
    rejected(change, token)
    d.busy_job = None
    d.enabled = False
    rejected(change, token)
    d.enabled = True
    d._connection_token = 'new'
    rejected(change, token)
    assert not writes and not d.busy_action


def test_read_back_required_even_after_successful_command(lab, monkeypatch):
    d, values, writes = lab
    monkeypatch.setattr(prep, 'write', lambda *_: None)
    token = check()['token']
    result = change(token)
    assert not result['restore'] and {r['status'] for r in result['rows']} == {'failed'}
    rejected(devices.prepare, 'a')
    values.update(screen_off_timeout='not-a-number', stay_on_while_plugged_in='null')
    result = check()
    assert {r['status'] for r in result['rows']} == {'unknown'}
    assert not writes


def test_reconnection_aborts_remaining_writes(lab, monkeypatch):
    d, values, writes = lab
    token = check()['token']
    before = prep.write

    def reconnect(*args):
        before(*args)
        d._connection_token = 'another-device'

    monkeypatch.setattr(prep, 'write', reconnect)
    rejected(change, token)
    assert len(writes) == 1
    assert not d.busy_action and check()['restore'] is None


def test_incomplete_measurement_cannot_be_applied(lab):
    d, values, writes = lab
    values['screen_off_timeout'] = 'null'
    rejected(change, check()['token'])
    assert not writes
