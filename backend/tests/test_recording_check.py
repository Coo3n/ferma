"""Simulate shell responses; no physical phone, recordings or network calls."""
import pytest
from fastapi import HTTPException

from farm import adb
from farm.api import devices
from farm.control import recording_check
from farm.devices.registry import Registry, Device


def result(uid='2000', cli='0', touches='0', size='Physical size: 1080x1920', space='Size Used Free\n32G 20G 12G'):
    rows = dict(uid=uid, cli=cli, touches=touches, size=size, space=space)
    return ''.join(f'__farm_record_{k}__\r\n{v}\r\n' for k,v in rows.items())


@pytest.fixture
def device(monkeypatch):
    reg = Registry()
    phone = reg._devices['test'] = Device(serial='test',state='device')
    monkeypatch.setattr(devices, 'registry', reg)
    monkeypatch.setattr(adb, 'shell', lambda *args, **kwargs: pytest.fail('unexpected ADB call'))
    return phone


def test_read_only_probe_reserves_a_single_connection(device, monkeypatch):
    calls=[]
    def shell(serial, script, timeout):
        assert serial == device.serial and device.busy_action
        assert serial not in script
        assert 0 < timeout <= 10
        assert 'settings put' not in script and 'su ' not in script
        assert 'command -v screenrecord' in script
        assert 'wm size ' in script and 'df /data' in script
        calls.append(serial)
        return result()
    monkeypatch.setattr(adb,'shell',shell)
    assert devices.check_recording('test') == {
        'shell_root': False, 'recorder': True, 'show_touches': False,
        'free_gb': 12., 'width': 1080, 'height': 1920}
    assert not device.busy_action and calls == ['test']


def test_override_and_low_storage():
    output = result('0', '1', '1', 'Physical size: 1080x1920\nOverride size: 540x960',
                    'Filesystem 1K-blocks Used Available Use% Mounted on\n/data 524288 262144 262144 50% /data')
    assert recording_check.parse(output)=={
        'shell_root': True, 'recorder': False, 'show_touches': True,
        'width': 540, 'height': 960, 'free_gb': .25}


def test_missing_values_never_mean_false_or_true():
    assert set(recording_check.parse(result('n/a', '3', 'null', 'n/a', 'Size Used Free\n1 2 3..4')).values()) == {None}
    assert recording_check.parse(result(cli='127'))['recorder'] is False
    for malformed in (result()+result(), '', '0', 'x'*17000):
        with pytest.raises(ValueError):
            recording_check.parse(malformed)


def test_refuse_busy_or_disconnected(device):
    device.busy_job='abc'
    with pytest.raises(HTTPException) as exc:
        devices.check_recording('test')
    assert exc.value.status_code == 409
    device.busy_job=None
    device.state='offline'
    with pytest.raises(HTTPException) as exc:
        devices.check_recording('test')
    assert exc.value.status_code == 409


def test_ignore_reconnected_phone(device, monkeypatch):
    def shell(serial,script,timeout):
        device._connection_token='other'
        return result()
    monkeypatch.setattr(adb,'shell',shell)
    with pytest.raises(HTTPException) as exc:
        devices.check_recording('test')
    assert exc.value.status_code == 409 and not device.busy_action


def test_no_adb_error_data_in_response(device, monkeypatch):
    def shell(*args, **kwargs):
        raise adb.AdbError('private output')
    monkeypatch.setattr(adb,'shell',shell)
    with pytest.raises(HTTPException) as exc:
        devices.check_recording('test')
    assert exc.value.status_code == 503
    assert 'private' not in exc.value.detail and not device.busy_action
