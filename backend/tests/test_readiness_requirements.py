"""Readiness integration: real parsers, queue and evaluator; synthetic ADB only."""
from concurrent.futures import ThreadPoolExecutor
import threading

import pytest
from farm import device_capabilities as cap, device_readiness as readiness
from farm.api import device_capabilities as api
from test_device_readiness import setup


def requirements(*packages, version='42', **extra):
    return {'schema': 1, 'apps': [{'package': p, 'version_code': version} for p in packages], **extra}


def check(req=None, force=False, serials=None):
    return api.device_readiness(api.ReadinessRequest(serials=serials or ['one'], force=force, requirements=req))['devices']


@pytest.fixture
def app_transport(setup, monkeypatch):
    calls = []
    original = cap.adb.shell
    def shell(serial, script, *, timeout):
        if script == cap.SCRIPT:
            return original(serial, script, timeout=timeout)
        calls.append((serial, script, timeout))
        packages = [line.removeprefix('echo __CM_PACKAGE__') for line in script.splitlines() if line.startswith('echo __CM_PACKAGE__')]
        return '14\n34\nen-US\n__CM_APPS__\n' + ''.join(
            f'__CM_PACKAGE__{p}\nversionCode=42\nversionName=1.0\n__CM_END__\n' for p in packages)
    monkeypatch.setattr(cap.adb, 'shell', shell)
    return calls


def test_legacy_has_no_app_probe_and_requirements_are_not_stored_in_history(setup, app_transport):
    _, store, _, calls = setup
    legacy = check()['one']
    assert legacy['requirements_check']['status'] == 'not_configured'
    assert not app_transport and calls == ['one']
    item = check(requirements('com.a'))['one']
    assert item['requirements_check']['status'] == 'matched'
    assert len(app_transport) == 1
    assert 'requirements_check' not in store.list('one')[0]['report']


def test_cache_scope_is_exact_package_set_and_versions_are_evaluated_again(setup, app_transport):
    first = check(requirements('com.a'))['one']
    changed = check(requirements('com.a', version='43'))['one']
    assert changed['cached'] is True
    assert changed['requirements_check']['status'] == 'mismatch'
    assert changed['requirements_check']['requirements_revision'] != first['requirements_check']['requirements_revision']
    expanded = check(requirements('com.a', 'com.b'))['one']
    assert expanded['cached'] is False
    assert [c['status'] for c in expanded['requirements_check']['checks']] == ['matched', 'matched']
    assert check(requirements('com.b', 'com.a'))['one']['cached'] is True
    assert len(app_transport) == 2
    assert check(requirements('com.a'), force=True)['one']['cached'] is False
    assert len(app_transport) == 3


def test_profile_failure_and_partial_app_locale_do_not_erase_measured_version(setup, app_transport):
    item = check(requirements('com.a', min_api=33), serials=['bad'])['bad']
    assert item['status'] == 'error'
    assert [c['status'] for c in item['requirements_check']['checks']] == ['unknown', 'matched']
    partial = check(requirements('com.a', min_api=33), serials=['partial'])['partial']
    assert partial['status'] == 'partial'
    assert partial['requirements_check']['status'] == 'matched'


def test_app_probe_gets_only_remaining_budget_and_no_probe_below_transport_floor(setup, app_transport, monkeypatch):
    checker, _, _, _ = setup
    now = [100.0]
    monkeypatch.setattr(checker, '_clock', lambda: now[0])
    original = cap.adb.shell
    def shell(serial, script, *, timeout):
        result = original(serial, script, timeout=timeout)
        if script == cap.SCRIPT:
            now[0] += 19.8
        return result
    monkeypatch.setattr(cap.adb, 'shell', shell)
    item = check(requirements('com.a'))['one']
    assert item['requirements_check']['status'] == 'matched'
    assert app_transport[0][2] == pytest.approx(.2)
    now[0] = 200.0
    def exhausted(serial, script, *, timeout):
        result = original(serial, script, timeout=timeout)
        if script == cap.SCRIPT:
            now[0] += 19.99
        return result
    monkeypatch.setattr(cap.adb, 'shell', exhausted)
    item = check(requirements('com.b'))['one']
    assert item['requirements_check']['status'] == 'unknown'
    assert item['requirements_check']['checks'][0]['reason'] == 'timeout'
    assert len(app_transport) == 1


def test_cached_observation_expiring_while_other_device_runs_is_unknown(setup, app_transport, monkeypatch):
    checker, _, _, _ = setup
    now = [100.0]
    monkeypatch.setattr(checker, '_clock', lambda: now[0])
    assert check(requirements('com.a'))['one']['requirements_check']['status'] == 'matched'
    now[0] = 129.0
    real_wait = readiness.wait
    def wait(futures, timeout):
        result = real_wait(futures, timeout=timeout)
        now[0] = 131.0
        return result
    monkeypatch.setattr(readiness, 'wait', wait)
    item = check(requirements('com.a'), serials=['one', 'two'])['one']
    assert item['age_ms'] == 31000 and item['cached'] is True
    assert item['requirements_check']['status'] == 'unknown'
    assert item['requirements_check']['checks'][0]['reason'] == 'stale_observation'


@pytest.mark.parametrize('second_package,expected_calls', [('com.a', 1), ('com.b', 2)])
def test_concurrent_requests_share_only_same_package_scope(setup, app_transport, monkeypatch, second_package, expected_calls):
    first_started, second_waiting, gate = threading.Event(), threading.Event(), threading.Event()
    original = cap.adb.shell
    def shell(serial, script, *, timeout):
        if script == cap.SCRIPT:
            first_started.set()
            assert gate.wait(3)
        return original(serial, script, timeout=timeout)
    monkeypatch.setattr(cap.adb, 'shell', shell)
    real_wait = readiness.wait
    def wait(futures, timeout):
        if threading.current_thread().name.endswith('_1'):
            second_waiting.set()
        return real_wait(futures, timeout=timeout)
    monkeypatch.setattr(readiness, 'wait', wait)
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix='caller') as pool:
        first = pool.submit(check, requirements('com.a'))
        assert first_started.wait(2)
        second = pool.submit(check, requirements(second_package, version='43'))
        try:
            assert second_waiting.wait(2)
        finally:
            gate.set()
        assert first.result(3)['one']['requirements_check']['status'] == 'matched'
        changed = second.result(3)['one']['requirements_check']
        assert changed['status'] == 'mismatch'
        assert changed['checks'][0]['id'] == 'app:' + second_package
    assert len(app_transport) == expected_calls


def test_probe_failure_is_unknown_and_does_not_replace_profile(setup, app_transport, monkeypatch):
    original = cap.adb.shell
    def shell(serial, script, *, timeout):
        if script != cap.SCRIPT:
            raise cap.adb.AdbError('private-token')
        return original(serial, script, timeout=timeout)
    monkeypatch.setattr(cap.adb, 'shell', shell)
    item = check(requirements('com.a', min_api=33))['one']
    assert item['status'] == 'measured'
    assert [c['status'] for c in item['requirements_check']['checks']] == ['matched', 'unknown']
    assert 'private-token' not in str(item)


@pytest.mark.parametrize('token', ['42.5', '42-rc1', '42_0', '４２', '42' * 13])
def test_malformed_dumpsys_version_is_not_a_numeric_prefix_match(setup, monkeypatch, token):
    original = cap.adb.shell
    def shell(serial, script, *, timeout):
        if script == cap.SCRIPT:
            return original(serial, script, timeout=timeout)
        return f'14\n34\nen-US\n__CM_APPS__\n__CM_PACKAGE__com.a\nversionCode={token} minSdk=23\nversionName=1\n__CM_END__\n'
    monkeypatch.setattr(cap.adb, 'shell', shell)
    item = check(requirements('com.a'))['one']
    assert item['requirements_check']['status'] == 'unknown'
    assert item['requirements_check']['checks'][0]['observed'] is None


def test_missing_app_end_marker_does_not_inherit_next_package_version(setup, monkeypatch):
    original = cap.adb.shell
    def shell(serial, script, *, timeout):
        if script == cap.SCRIPT:
            return original(serial, script, timeout=timeout)
        return ('14\n34\nen-US\n__CM_APPS__\n__CM_PACKAGE__com.a\n'
                '__CM_PACKAGE__com.b\nversionCode=42 minSdk=23\n__CM_END__\n')
    monkeypatch.setattr(cap.adb, 'shell', shell)
    item = check(requirements('com.a', 'com.b'))['one']
    assert [c['status'] for c in item['requirements_check']['checks']] == ['unknown', 'matched']
