"""Read-only capability evidence; all transports synthetic, no Android commands."""
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException


def sample(**overrides):
    fields = dict(uid='2000', su='1', release='14', sdk='34',
                  patch='2026-10-05', build_type='user', tags='release-keys', debuggable='0',
                  qemu='0', boot_qemu='', hardware='tensor', model='Example phone',
                  manufacturer='Example', selinux='Enforcing')
    fields.update(overrides)
    return ''.join(f'__farm_cap_{key}__\n{value}\n' for key, value in fields.items())


def test_root_and_emulator_are_evidence_not_app_or_integrity_verdict(monkeypatch):
    from farm import device_capabilities as cap
    calls = []
    def shell(serial, command, timeout):
        calls.append((serial, command, timeout))
        return sample(uid='0', su='0', qemu='1')
    monkeypatch.setattr(cap.adb, 'shell', shell)
    result = cap.collect('synthetic-phone')
    assert result['adb_shell_root'] is True and result['su_present'] is True
    assert result['root_granted'] is None, 'ADB root or su discovery must not claim app access'
    assert result['play_integrity']['status'] == 'unknown'
    assert result['emulator']['status'] == 'hints_found'
    assert result['emulator']['hints'] == ['qemu_property']
    assert len(calls) == 1 and 0 < calls[0][2] <= 6
    assert 'command -v su' in calls[0][1] and 'su -' not in calls[0][1]
    assert 'synthetic-phone' not in calls[0][1], 'serial must not enter the device shell script'


def test_missing_fields_and_untrusted_output_never_become_positive_verdicts(monkeypatch):
    from farm import device_capabilities as cap
    secret = 'Bearer sensitive-synthetic-value'
    monkeypatch.setattr(cap.adb, 'shell', lambda *a, **k: sample(uid=secret, release='<script>bad</script>',
        patch=secret, model=secret, tags=secret, su='127', qemu='', hardware='', manufacturer=''))
    result = cap.collect('phone; echo unsafe')
    serialized = json.dumps(result)
    assert result['adb_shell_root'] is None and result['su_present'] is None
    assert result['os']['release'] is None and result['build']['tags'] is None
    assert result['emulator']['status'] == 'unknown'
    assert result['status'] == 'partial'
    assert secret not in serialized and '<script>' not in serialized and 'phone;' not in serialized


@pytest.mark.parametrize('failure', ['adb', 'os', 'permission'])
def test_transport_failure_and_oversized_output_are_redacted(monkeypatch, failure):
    from farm import device_capabilities as cap
    def fail(*a, **k):
        error = {'adb': cap.adb.AdbError, 'os': OSError, 'permission': PermissionError}[failure]
        raise error('adb failure: serial secret-token /private/path')
    monkeypatch.setattr(cap.adb, 'shell', fail)
    with pytest.raises(cap.CapabilityError) as exc:
        cap.collect('phone')
    assert 'secret-token' not in str(exc.value)
    monkeypatch.setattr(cap.adb, 'shell', lambda *a, **k: 'x' * 20000)
    with pytest.raises(cap.CapabilityError):
        cap.collect('phone')


def test_api_blocks_unknown_offline_and_does_not_echo_transport_error(monkeypatch, tmp_path):
    from farm.api import device_capabilities as endpoint
    from farm.capability_history import HistoryStore
    monkeypatch.setattr(endpoint, 'history_store', lambda: HistoryStore(tmp_path / 'history.sqlite3'))
    calls = []
    monkeypatch.setattr(endpoint.registry, 'get', lambda serial: None)
    monkeypatch.setattr(endpoint.report, 'collect', lambda serial: calls.append(serial))
    with pytest.raises(HTTPException) as exc:
        endpoint.capabilities('missing')
    assert exc.value.status_code == 404 and not calls
    monkeypatch.setattr(endpoint.registry, 'get', lambda serial: SimpleNamespace(online=False))
    with pytest.raises(HTTPException) as exc:
        endpoint.capabilities('offline')
    assert exc.value.status_code == 409 and not calls
    monkeypatch.setattr(endpoint.registry, 'get', lambda serial: SimpleNamespace(online=True))
    def fail(serial): raise endpoint.report.CapabilityError('Профиль недоступен. Проверьте подключение и повторите.')
    monkeypatch.setattr(endpoint.report, 'collect', fail)
    with pytest.raises(HTTPException) as exc:
        endpoint.capabilities('online')
    assert exc.value.status_code == 503


def test_uid_measurement_does_not_depend_on_android_group_list(monkeypatch):
    from farm import device_capabilities as cap
    def shell(serial, command, timeout):
        # Android shell's complete id response can exceed the 256-char field
        # limit with supplementary groups. Read just the numeric effective UID.
        assert 'id -u 2>/dev/null' in command
        return sample(uid='2000')
    monkeypatch.setattr(cap.adb, 'shell', shell)
    result = cap.collect('synthetic-phone')
    assert result['adb_uid'] == 2000
    assert result['adb_shell_root'] is False
    signal = next(s for s in result['signals'] if s['id'] == 'adb_uid')
    assert signal['method'] == 'id -u'


@pytest.mark.parametrize('raw', ['2000 extra', '-1', '0\n2000', '99999999999'])
def test_malformed_numeric_uid_is_unknown(monkeypatch, raw):
    from farm import device_capabilities as cap
    monkeypatch.setattr(cap.adb, 'shell', lambda *a, **k: sample(uid=raw))
    result = cap.collect('synthetic-phone')
    assert result['adb_uid'] is None and result['adb_shell_root'] is None
