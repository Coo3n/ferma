"""Persistence and observation contracts; no real ADB/device/server calls."""
from concurrent.futures import ThreadPoolExecutor
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from farm import device_capabilities as cap
from test_device_capabilities import sample


def measured(monkeypatch, **overrides):
    monkeypatch.setattr(cap.adb, 'shell', lambda *a, **k: sample(
        verified_boot='green', bootloader_locked='1', adb_enabled='1',
        development_settings_enabled='1', **overrides))
    return cap.collect('synthetic')


def test_new_signals_are_measured_or_explicitly_unknown(monkeypatch):
    result = measured(monkeypatch)
    assert result['boot'] == {'verified_boot': 'green', 'bootloader_locked': True}
    assert result['settings'] == {'adb_enabled': True, 'development_settings_enabled': True}
    signals = {s['id']: s for s in result['signals']}
    assert signals['boot.verified_boot']['method'] == 'getprop ro.boot.verifiedbootstate'
    assert signals['boot.verified_boot']['confidence'] == 'medium'
    assert signals['settings.adb_enabled']['status'] == 'measured'
    assert signals['server_acceptance']['status'] == 'unknown'
    assert signals['server_acceptance']['value'] is None
    assert signals['play_integrity']['status'] == 'unknown'
    assert signals['root_granted']['status'] == 'unknown'
    monkeypatch.setattr(cap.adb, 'shell', lambda *a, **k: sample(verified_boot='Bearer secret',
        bootloader_locked='2', adb_enabled='null', development_settings_enabled='Permission denied'))
    missing = cap.collect('synthetic')
    assert missing['boot'] == {'verified_boot': None, 'bootloader_locked': None}
    assert missing['settings']['adb_enabled'] is None
    assert missing['status'] == 'partial'
    assert 'secret' not in json.dumps(missing)


def test_restart_immutable_snapshot_and_stable_diffs(tmp_path, monkeypatch):
    from farm.capability_history import HistoryStore
    path = tmp_path / 'history.sqlite3'
    store = HistoryStore(path)
    first = measured(monkeypatch, tags='test-keys,release-keys')
    saved = store.append('private-serial', first)
    first['os']['sdk'] = 99
    reopened = HistoryStore(path)
    assert reopened.list('private-serial')[0]['report']['os']['sdk'] == 34
    second = measured(monkeypatch, tags='release-keys,test-keys')
    unchanged = reopened.append('private-serial', second)
    assert unchanged['changes'] == []
    assert unchanged['previous_report_id'] == saved['id']
    reopened.append('private-serial', error_code='offline')
    changed = measured(monkeypatch, patch='', su='0', tags='release-keys,test-keys')
    entry = reopened.append('private-serial', changed)
    assert entry['previous_report_id'] == unchanged['id']
    assert entry['changes'] == [
        {'signal_id': 'os.security_patch', 'before': '2026-10-05', 'after': None,
         'before_status': 'measured', 'after_status': 'unknown'},
        {'signal_id': 'su_present', 'before': False, 'after': True,
         'before_status': 'measured', 'after_status': 'measured'},
    ]
    items = reopened.list('private-serial')
    assert items[1]['status'] == 'error' and items[1]['report'] is None
    assert items[1]['changes'] == [] and items[1]['error_code'] == 'offline'
    assert reopened.list('another-device') == []
    assert b'private-serial' not in path.read_bytes()


def test_bounds_and_concurrent_instances(tmp_path, monkeypatch):
    from farm.capability_history import HistoryStore
    path = tmp_path / 'history.sqlite3'
    report = measured(monkeypatch)
    stores = [HistoryStore(path, per_device=3, total=7) for _ in range(3)]
    def write(i):
        entry = stores[i % 3].append('phone-' + str(i % 4), report)
        assert len(stores[(i + 1) % 3].list('phone-' + str(i % 4))) <= 3
        return entry['id']
    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(write, range(40)))
    assert len(set(ids)) == 40
    items = [item for i in range(4) for item in stores[0].list('phone-' + str(i))]
    assert len(items) == 7
    assert all(len(stores[0].list('phone-' + str(i))) <= 3 for i in range(4))


def test_api_history_offline_errors_and_save_failure(tmp_path, monkeypatch):
    from farm.api import device_capabilities as api
    from farm.capability_history import HistoryStore, HistoryError
    store = HistoryStore(tmp_path / 'history.sqlite3')
    monkeypatch.setattr(api, 'history_store', lambda: store)
    device = SimpleNamespace(online=True)
    monkeypatch.setattr(api.registry, 'get', lambda serial: device)
    measured(monkeypatch)
    result = api.capabilities('phone')
    assert result['history']['saved'] is True
    device.online = False
    with pytest.raises(HTTPException) as exc:
        api.capabilities('phone')
    assert exc.value.status_code == 409
    history = api.capabilities_history('phone', limit=20)
    assert history['items'][0]['error_code'] == 'offline'
    assert history['items'][1]['report']['os']['sdk'] == 34
    device.online = True
    def fail(*a, **k): raise cap.adb.AdbError('secret-token')
    monkeypatch.setattr(cap.adb, 'shell', fail)
    with pytest.raises(HTTPException) as exc:
        api.capabilities('phone')
    assert exc.value.status_code == 503
    assert api.capabilities_history('phone', limit=20)['items'][0]['error_code'] == 'read_error'
    assert 'secret-token' not in json.dumps(api.capabilities_history('phone', limit=20))
    measured(monkeypatch)
    def save_fail(*a, **k): raise HistoryError('История недоступна.')
    monkeypatch.setattr(store, 'append', save_fail)
    assert api.capabilities('phone')['history'] == {'saved': False, 'error_code': 'storage_unavailable'}
    monkeypatch.setattr(store, 'list', save_fail)
    with pytest.raises(HTTPException) as exc:
        api.capabilities_history('phone', limit=20)
    assert exc.value.status_code == 503


def test_storage_corruption_is_not_empty_history(tmp_path):
    from farm.capability_history import HistoryStore, HistoryError
    path = tmp_path / 'bad.sqlite3'
    path.write_text('damaged file')
    with pytest.raises(HistoryError):
        HistoryStore(path).list('phone')


def test_api_history_reads_do_not_probe_device_and_validate_limits(tmp_path, monkeypatch):
    from fastapi import FastAPI
    import asyncio
    from test_request_limits import invoke
    from farm.api import device_capabilities as api
    from farm.capability_history import HistoryStore
    store = HistoryStore(tmp_path / 'history.sqlite3')
    monkeypatch.setattr(api, 'history_store', lambda: store)
    monkeypatch.setattr(api.registry, 'get', lambda serial: SimpleNamespace(online=False) if serial == 'known' else None)
    def forbidden(*args, **kwargs):
        pytest.fail('History browsing must never run an ADB command')
    monkeypatch.setattr(cap.adb, 'shell', forbidden)
    app = FastAPI()
    app.include_router(api.router)
    async def request(serial, query=b''):
        async def with_query(scope, receive, send):
            scope['query_string'] = query
            await app(scope, receive, send)
        return await invoke(with_query, path=f'/api/devices/{serial}/capabilities/history', method='GET')
    status, _, body = asyncio.run(request('known'))
    assert status == 200 and json.loads(body)['items'] == []
    assert asyncio.run(request('missing'))[0] == 404
    assert asyncio.run(request('known', b'limit=0'))[0] == 422
    assert asyncio.run(request('known', b'limit=101'))[0] == 422


def test_untrusted_device_strings_never_reach_persisted_history(tmp_path, monkeypatch):
    from farm.capability_history import HistoryStore
    secret = 'Bearer sensitive-device-content'
    monkeypatch.setattr(cap.adb, 'shell', lambda *a, **k: sample(
        uid=secret, model=secret, manufacturer=secret, hardware=secret,
        tags=secret, patch=secret, verified_boot=secret, adb_enabled=secret))
    path = tmp_path / 'history.sqlite3'
    store = HistoryStore(path)
    store.append('private-device-identifier', cap.collect('private-device-identifier'))
    serialized = json.dumps(store.list('private-device-identifier'))
    assert secret not in serialized and secret.encode() not in path.read_bytes()
    assert 'private-device-identifier' not in serialized
    assert b'private-device-identifier' not in path.read_bytes()
