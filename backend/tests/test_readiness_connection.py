"""Actual registry transitions with synthetic transport; no ADB or device actions."""
import importlib
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from farm import adb, device_readiness as readiness


@pytest.fixture
def connected(monkeypatch):
    module = importlib.import_module('farm.devices.registry')
    monkeypatch.setattr(module.Registry, '_load_labels', lambda self: {})
    monkeypatch.setattr(module.Registry, '_load_json', lambda *args: {})
    registry = module.Registry()
    monkeypatch.setattr(registry, '_read_health', lambda device: None)
    monkeypatch.setattr(module.net, 'all', lambda: [])
    monkeypatch.setattr(module.pool, 'drop', lambda serial: None)
    found = [adb.AdbDevice(serial='one', state='device', props={'transport_id': '1'})]
    monkeypatch.setattr(adb, 'list_devices', lambda: list(found))
    monkeypatch.setattr(readiness, 'registry', registry)
    registry.refresh_once()
    checker = readiness.ReadinessChecker()
    saved, calls = [], []

    def collect(serial):
        calls.append(serial)
        return {'status': 'complete', 'checked_at': readiness._now(), 'os': {'sdk': 34}}

    monkeypatch.setattr(readiness.capabilities, 'collect', collect)

    def save(serial, snapshot=None, **kwargs):
        saved.append((serial, deepcopy(snapshot), kwargs))
        return {'saved': True}

    def reconnect(mode):
        if mode == 'offline':
            found.clear()
            registry.refresh_once()
            found.append(adb.AdbDevice(serial='one', state='device', props={'transport_id': '1'}))
        else:
            found[0] = adb.AdbDevice(serial='one', state='device', props={'transport_id': '2'})
        registry.refresh_once()

    yield checker, registry, save, reconnect, calls, saved
    checker._pool.shutdown(wait=True)


@pytest.mark.parametrize('mode', ['offline', 'transport'])
def test_registry_reconnect_invalidates_cache_without_intermediate_readiness_call(connected, mode):
    checker, _, save, reconnect, calls, _ = connected
    assert checker.check(['one'], save=save)['devices']['one']['status'] == 'measured'
    reconnect(mode)
    current = checker.check(['one'], save=save)['devices']['one']
    assert current['status'] == 'measured'
    assert current['cached'] is False
    assert calls == ['one', 'one']


@pytest.mark.parametrize('mode', ['offline', 'transport'])
def test_connection_change_during_probe_cannot_publish_or_save_mixed_observation(connected, monkeypatch, mode):
    checker, _, save, reconnect, _, saved = connected
    original = readiness.capabilities.collect

    def crossing(serial):
        report = original(serial)
        reconnect(mode)
        return report

    monkeypatch.setattr(readiness.capabilities, 'collect', crossing)
    result = checker.check(['one'], save=save)['devices']['one']
    assert result['status'] == 'error'
    assert result['error']['code'] == 'connection_changed'
    assert result['report'] is None
    assert not any(snapshot is not None for _, snapshot, _ in saved)


def test_unchanged_registry_refresh_preserves_cache_and_only_one_probe(connected):
    checker, registry, save, _, calls, _ = connected
    checker.check(['one'], save=save)
    registry.refresh_once()
    assert checker.check(['one'], save=save)['devices']['one']['cached'] is True
    assert calls == ['one']


def test_completed_observation_is_invalidated_while_waiting_for_other_results(connected, monkeypatch):
    checker, _, save, reconnect, _, _ = connected
    real_wait = readiness.wait

    def crossing(futures, timeout):
        done, pending = real_wait(futures, timeout)
        reconnect('offline')
        return done, pending

    monkeypatch.setattr(readiness, 'wait', crossing)
    result = checker.check(['one'], save=save)['devices']['one']
    assert result['status'] == 'error'
    assert result['error']['code'] == 'connection_changed'
    assert result['report'] is None


def test_queued_old_connection_never_starts_an_adb_probe(connected):
    checker, _, save, reconnect, calls, _ = connected
    checker._pool.shutdown(wait=True)
    checker._pool = ThreadPoolExecutor(max_workers=1)
    gate, entered = threading.Event(), threading.Event()

    def occupy():
        entered.set()
        assert gate.wait(3)

    blocker = checker._pool.submit(occupy)
    try:
        assert entered.wait(1)
        queued = checker._future('one', checker._clock() + 20, False, save)
        reconnect('offline')
    finally:
        gate.set()
    blocker.result(2)
    result = queued.result(2)[1]
    assert result['error']['code'] == 'connection_changed'
    assert calls == []


def test_reconnect_during_app_probe_does_not_save_split_connection_profile(connected, monkeypatch):
    from farm.environment_requirements import EnvironmentRequirements
    checker, _, save, reconnect, _, saved = connected

    def apps(*args, **kwargs):
        reconnect('transport')
        return {}

    monkeypatch.setattr(readiness.compatibility_environment, 'probe_many', apps)
    requirements = EnvironmentRequirements.model_validate({
        'schema': 1, 'apps': [{'package': 'com.example.test', 'version_code': '42'}]})
    result = checker.check(['one'], save=save, requirements=requirements)['devices']['one']
    assert result['error']['code'] == 'connection_changed'
    assert result['requirements_check']['status'] == 'unknown'
    assert result['report'] is None
    assert not saved


@pytest.mark.parametrize('mode', ['offline', 'transport'])
def test_single_capability_read_rejects_reconnected_snapshot(connected, monkeypatch, mode):
    from fastapi import HTTPException
    from farm.api import device_capabilities as api
    _, registry, save, reconnect, _, saved = connected
    monkeypatch.setattr(api, 'registry', registry)
    monkeypatch.setattr(api, '_save', save)
    original = readiness.capabilities.collect

    def crossing(serial):
        report = original(serial)
        reconnect(mode)
        return report

    monkeypatch.setattr(readiness.capabilities, 'collect', crossing)
    with pytest.raises(HTTPException) as error:
        api.capabilities('one')
    assert error.value.status_code == 409
    assert not saved
