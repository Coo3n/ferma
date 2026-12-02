"""Read-only mass readiness: real parser/history, synthetic transport only."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import threading
from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from farm import device_capabilities as cap
from farm.api import device_capabilities as api
from farm.capability_history import HistoryStore, HistoryError
from test_device_capabilities import sample
from test_request_limits import invoke


@pytest.fixture
def setup(monkeypatch, tmp_path):
    from farm import device_readiness as readiness
    checker = readiness.ReadinessChecker()
    store = HistoryStore(tmp_path / 'history.sqlite3')
    devices = {name: SimpleNamespace(online=True) for name in ('one', 'two', 'partial', 'bad')}
    devices['offline'] = SimpleNamespace(online=False)
    monkeypatch.setattr(api, 'readiness_checker', checker)
    monkeypatch.setattr(api, 'history_store', lambda: store)
    from farm.readiness_receipts import ReceiptStore
    monkeypatch.setattr(api, 'receipt_store', lambda: ReceiptStore(tmp_path / 'receipts.sqlite3'))
    monkeypatch.setattr(api.registry, 'get', devices.get)
    calls = []
    def shell(serial, script, *, timeout):
        calls.append(serial)
        assert script == cap.SCRIPT and timeout == 6
        if serial == 'bad':
            raise cap.adb.AdbError('private-token device-stderr')
        return sample(verified_boot='green', bootloader_locked='1', adb_enabled='1',
                      development_settings_enabled='1', patch='' if serial == 'partial' else '2026-10-05')
    monkeypatch.setattr(cap.adb, 'shell', shell)
    yield checker, store, devices, calls
    checker._pool.shutdown(wait=True)


def check(serials, *, force=False):
    return api.device_readiness(api.ReadinessRequest(serials=serials, force=force))


def test_selected_only_statuses_history_and_safe_errors(setup):
    _, store, _, calls = setup
    result = check(['one', 'partial', 'offline', 'missing', 'bad', 'one'])
    assert {s: r['status'] for s, r in result['devices'].items()} == {
        'one': 'measured', 'partial': 'partial', 'offline': 'offline', 'missing': 'error', 'bad': 'error'}
    assert sorted(calls) == ['bad', 'one', 'partial']
    assert result['elapsed_ms'] >= 0 and result['checked_at']
    good = result['devices']['one']
    assert good['report']['server_acceptance']['status'] == 'unknown'
    assert good['history']['saved'] is True and good['cached'] is False
    assert store.list('one')[0]['report']['status'] == 'complete'
    assert store.list('offline')[0]['error_code'] == 'offline'
    assert store.list('bad')[0]['error_code'] == 'read_error'
    assert store.list('missing') == []
    assert result['devices']['missing']['error']['code'] == 'not_found'
    assert 'private-token' not in json.dumps(result)


def test_cache_force_expiry_immutable_and_offline_recheck(setup, monkeypatch):
    checker, store, devices, calls = setup
    now = [100.0]
    monkeypatch.setattr(checker, '_clock', lambda: now[0])
    first = check(['one'])['devices']['one']
    first['report']['os']['sdk'] = 999
    now[0] = 129.9
    cached = check(['one'])['devices']['one']
    assert cached['cached'] is True and cached['report']['os']['sdk'] == 34
    assert len(calls) == 1 and len(store.list('one')) == 1
    now[0] = 130.0
    assert check(['one'])['devices']['one']['cached'] is False
    assert len(calls) == 2
    assert check(['one'], force=True)['devices']['one']['cached'] is False
    assert len(calls) == 3
    devices['one'].online = False
    assert check(['one'])['devices']['one']['status'] == 'offline'
    devices['one'].online = True
    assert check(['one'])['devices']['one']['cached'] is False
    assert len(calls) == 4


def test_four_concurrent_probes_across_overlapping_requests(setup, monkeypatch):
    _, _, devices, calls = setup
    devices.update({str(i): SimpleNamespace(online=True) for i in range(9)})
    gate, four_started, second_waiting = threading.Event(), threading.Event(), threading.Event()
    lock = threading.Lock()
    active = peak = 0
    original = cap.adb.shell
    def shell(*args, **kwargs):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
            if active == 4:
                four_started.set()
        try:
            assert gate.wait(3), 'Four workers failed to start concurrently'
            return original(*args, **kwargs)
        finally:
            with lock:
                active -= 1
    monkeypatch.setattr(cap.adb, 'shell', shell)
    from farm import device_readiness as readiness
    real_wait = readiness.wait
    def wait(futures, timeout):
        if threading.current_thread().name.endswith('_1'):
            second_waiting.set()
        return real_wait(futures, timeout=timeout)
    monkeypatch.setattr(readiness, 'wait', wait)
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix='caller') as callers:
        first = callers.submit(check, ['0', '1', '2', '3', '4'])
        assert four_started.wait(2)
        second = callers.submit(check, ['0', '5', '6', '7', '8'], force=True)
        assert second_waiting.wait(2)
        gate.set()
        results = [first.result(5), second.result(5)]
    assert peak == 4 and calls.count('0') == 1
    assert set(calls) == {str(i) for i in range(9)}
    assert all(item['status'] == 'measured' for result in results for item in result['devices'].values())


def test_batch_deadline_cancels_queued_devices_without_unbounded_wait(setup, monkeypatch):
    checker, store, devices, calls = setup
    from farm import device_readiness as readiness
    devices.update({str(i): SimpleNamespace(online=True) for i in range(200)})
    gate, four_started = threading.Event(), threading.Event()
    started = []
    lock = threading.Lock()
    original = cap.adb.shell
    def shell(serial, *args, **kwargs):
        with lock:
            started.append(serial)
            if len(started) == 4:
                four_started.set()
        assert gate.wait(3)
        return original(serial, *args, **kwargs)
    monkeypatch.setattr(cap.adb, 'shell', shell)
    def deadline(futures, timeout):
        assert 0 < timeout <= 20
        assert four_started.wait(2)
        return set(), set(futures)
    monkeypatch.setattr(readiness, 'wait', deadline)
    try:
        result = check([str(i) for i in range(200)])
        assert len(result['devices']) == 200
        assert all(r['error']['code'] == 'timeout' for r in result['devices'].values())
        assert all(r['history']['saved'] is False for r in result['devices'].values())
    finally:
        gate.set()
    checker._pool.shutdown(wait=True)
    assert len(started) == 4
    assert len(calls) == 4
    assert sum(len(store.list(str(i))) for i in range(200)) == 4


def test_transport_timeout_does_not_abort_other_devices(setup, monkeypatch):
    _, store, _, _ = setup
    original = cap.adb.shell
    def shell(serial, script, *, timeout):
        if serial == 'one':
            assert timeout == 6
            raise cap.adb.AdbError('adb timeout: private-token')
        return original(serial, script, timeout=timeout)
    monkeypatch.setattr(cap.adb, 'shell', shell)
    result = check(['one', 'two'])['devices']
    assert result['one']['status'] == 'error'
    assert result['one']['error']['code'] == 'read_error'
    assert result['two']['status'] == 'measured'
    assert store.list('one')[0]['error_code'] == 'read_error'
    assert 'private-token' not in json.dumps(result)


def test_storage_failure_preserves_measurement_and_no_error_cache(setup, monkeypatch):
    _, store, _, calls = setup
    def fail(*args, **kwargs):
        raise HistoryError('private-path')
    monkeypatch.setattr(store, 'append', fail)
    result = check(['one', 'bad'])['devices']
    assert result['one']['status'] == 'measured'
    assert result['one']['history'] == {'saved': False, 'error_code': 'storage_unavailable'}
    check(['bad'])
    assert calls.count('bad') == 2
    assert 'private-path' not in json.dumps(result)


def test_http_requires_bounded_explicit_serials(setup):
    app = FastAPI()
    app.include_router(api.router)
    async def request(body):
        return await invoke(app, path='/api/devices/readiness', headers=[(b'content-type', b'application/json')],
                            chunks=[json.dumps(body).encode()])
    for invalid in ({}, {'serials': []}, {'serials': ['one'] * 201}, {'serials': ['']},
                    {'serials': [' ']}, {'serials': [2]}, {'serials': ['x' * 257]},
                    {'serials': ['one'], 'force': 'yes'}):
        assert asyncio.run(request(invalid))[0] == 422
    status, _, body = asyncio.run(request({'serials': ['one', 'two']}))
    assert status == 200
    assert set(json.loads(body)['devices']) == {'one', 'two'}


def test_failed_forced_refresh_invalidates_previous_success(setup, monkeypatch):
    _, _, _, calls = setup
    assert check(['one'])['devices']['one']['status'] == 'measured'
    def fail(*args, **kwargs):
        calls.append('one')
        raise cap.adb.AdbError('disconnected')
    monkeypatch.setattr(cap.adb, 'shell', fail)
    assert check(['one'], force=True)['devices']['one']['status'] == 'error'
    assert check(['one'])['devices']['one']['status'] == 'error'
    assert len(calls) == 3


def test_queue_deadline_is_checked_before_starting_device_io(setup, monkeypatch):
    checker, _, devices, calls = setup
    from farm import device_readiness as readiness
    devices.update({str(i): SimpleNamespace(online=True) for i in range(8)})
    now = [100.0]
    monkeypatch.setattr(checker, '_clock', lambda: now[0])
    gate, four_started = threading.Event(), threading.Event()
    lock = threading.Lock()
    started = []
    original = cap.adb.shell
    def shell(serial, *args, **kwargs):
        with lock:
            started.append(serial)
            if len(started) == 4:
                four_started.set()
        assert gate.wait(3)
        return original(serial, *args, **kwargs)
    monkeypatch.setattr(cap.adb, 'shell', shell)
    real_wait = readiness.wait
    def deadline(futures, timeout):
        assert four_started.wait(2)
        now[0] = 121.0
        gate.set()
        return real_wait(futures, timeout=2)
    monkeypatch.setattr(readiness, 'wait', deadline)
    result = check([str(i) for i in range(8)])
    assert len(calls) == 4
    assert [result['devices'][str(i)]['status'] for i in range(8)] == ['measured'] * 4 + ['error'] * 4
    assert all(result['devices'][str(i)]['error']['code'] == 'timeout' for i in range(4, 8))


def test_global_queue_rejects_extra_work_while_another_batch_is_pending(setup, monkeypatch):
    checker, _, devices, calls = setup
    from farm import device_readiness as readiness
    devices.update({str(i): SimpleNamespace(online=True) for i in range(200)})
    request_gate, device_gate, queued = threading.Event(), threading.Event(), threading.Event()
    original = cap.adb.shell
    def shell(*args, **kwargs):
        assert device_gate.wait(3)
        return original(*args, **kwargs)
    monkeypatch.setattr(cap.adb, 'shell', shell)
    real_wait = readiness.wait
    def wait(futures, timeout):
        if len(futures) == 200:
            queued.set()
            assert request_gate.wait(3)
            return set(), set(futures)
        return real_wait(futures, timeout=timeout)
    monkeypatch.setattr(readiness, 'wait', wait)
    with ThreadPoolExecutor(max_workers=1) as caller:
        batch = caller.submit(check, [str(i) for i in range(200)])
        try:
            assert queued.wait(2)
            extra = check(['one'], force=True)['devices']['one']
            assert extra['status'] == 'error' and extra['error']['code'] == 'busy'
            assert extra['history']['saved'] is False
        finally:
            request_gate.set()
            batch.result(3)
            device_gate.set()
    checker._pool.shutdown(wait=True)
    assert 'one' not in calls


def test_cache_capacity_evicts_oldest_device(setup):
    _, _, devices, calls = setup
    devices.update({str(i): SimpleNamespace(online=True) for i in range(201)})
    first = check([str(i) for i in range(200)])
    assert all(r['status'] == 'measured' for r in first['devices'].values())
    check(['200'])
    # Completion order can differ, so at least one of the initial 200 must have
    # been evicted. Querying the whole first set produces at least one fresh read.
    second = check([str(i) for i in range(200)])
    assert any(not r['cached'] for r in second['devices'].values())
    assert len(calls) >= 202


def test_observation_age_includes_cached_time_and_wait_for_other_devices(setup, monkeypatch):
    checker, _, _, calls = setup
    now = [100.0]
    monkeypatch.setattr(checker, '_clock', lambda: now[0])
    assert check(['one'])['devices']['one']['age_ms'] == 0
    now[0] = 125.0
    from farm import device_readiness as readiness
    real_wait = readiness.wait
    def wait(futures, timeout):
        result = real_wait(futures, timeout=timeout)
        now[0] += 3
        return result
    monkeypatch.setattr(readiness, 'wait', wait)
    result = check(['one', 'two'])['devices']
    assert result['one']['cached'] is True
    assert result['one']['age_ms'] == 28000
    assert result['two']['age_ms'] == 3000
    assert calls.count('one') == 1


def test_failed_observation_has_no_freshness_age(setup):
    result = check(['offline', 'missing', 'bad'])['devices']
    assert all(item.get('age_ms') is None for item in result.values())


@pytest.mark.parametrize('removed', [False, True])
def test_disconnect_during_probe_cannot_return_or_cache_measured_profile(setup, monkeypatch, removed):
    checker, _, devices, calls = setup
    original = cap.adb.shell
    connected = devices['one']
    def disconnect(serial, *args, **kwargs):
        result = original(serial, *args, **kwargs)
        if removed:
            devices.pop(serial)
        else:
            devices[serial].online = False
        return result
    monkeypatch.setattr(cap.adb, 'shell', disconnect)
    result = check(['one'])['devices']['one']
    assert result['error']['code'] == ('not_found' if removed else 'offline')
    assert result['report'] is None
    assert result.get('age_ms') is None
    connected.online = True
    devices['one'] = connected
    monkeypatch.setattr(cap.adb, 'shell', original)
    fresh = check(['one'])['devices']['one']
    assert fresh['status'] == 'measured' and fresh['cached'] is False
    assert calls.count('one') == 2


def test_observed_disconnect_invalidates_inflight_even_after_reconnect(setup, monkeypatch):
    checker, _, devices, calls = setup
    started, release = threading.Event(), threading.Event()
    original = cap.adb.shell
    def shell(*args, **kwargs):
        started.set()
        assert release.wait(3)
        return original(*args, **kwargs)
    monkeypatch.setattr(cap.adb, 'shell', shell)
    with ThreadPoolExecutor(max_workers=1) as callers:
        first = callers.submit(check, ['one'])
        try:
            assert started.wait(2)
            devices['one'].online = False
            disconnected = checker._future('one', checker._clock() + 20, False,
                lambda *args, **kwargs: {'saved': False, 'error_code': 'not_collected'})
            assert disconnected.done(), 'Offline request must not wait for an old transport call'
            assert disconnected.result()[1]['error']['code'] == 'offline'
            devices['one'].online = True
        finally:
            release.set()
        stale = first.result(3)['devices']['one']
    assert stale['error']['code'] == 'connection_changed'
    assert stale['report'] is None
    fresh = check(['one'])['devices']['one']
    assert fresh['status'] == 'measured' and fresh['cached'] is False
    assert calls.count('one') == 2


def test_disconnect_invalidates_completed_read_while_batch_waits_for_another_phone(setup, monkeypatch):
    checker, _, devices, _ = setup
    completed, release = threading.Event(), threading.Event()
    original_shell, original_finished = cap.adb.shell, checker._finished
    def finished(key, future):
        original_finished(key, future)
        if key[0] == 'one':
            completed.set()
    def shell(serial, *args, **kwargs):
        if serial == 'two':
            assert release.wait(3)
        return original_shell(serial, *args, **kwargs)
    monkeypatch.setattr(checker, '_finished', finished)
    monkeypatch.setattr(cap.adb, 'shell', shell)
    with ThreadPoolExecutor(max_workers=1) as callers:
        batch = callers.submit(check, ['one', 'two'])
        try:
            assert completed.wait(2)
            devices['one'].online = False
            disconnected = checker._future('one', checker._clock() + 20, False,
                lambda *args, **kwargs: {'saved': False, 'error_code': 'not_collected'})
            assert disconnected.result()[1]['error']['code'] == 'offline'
            devices['one'].online = True
        finally:
            release.set()
        result = batch.result(3)['devices']
    assert result['one']['error']['code'] == 'connection_changed'
    assert result['one']['report'] is None
    assert result['two']['status'] == 'measured'
