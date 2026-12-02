"""Exercise the owning registry path with synthetic ADB transport only."""
import subprocess

import pytest

from farm import adb, health, config
from farm.devices.registry import Device, Registry


BATTERY = 'level: 75\ntemperature: 315\nUSB powered: true\nstatus: 2\n'
RESOURCES = ('MemTotal: 100000 kB\nMemAvailable: 60000 kB\n#df\n'
             '/data 100 20 80 20% /data\n#stat\ncpu 100 0 100 800 0 0 0 0\n')


def section(name, body, status=0):
    return f'__FARM_{name}_BEGIN__\n{body}\n__FARM_{name}_END__:{status}\n'


def envelope(battery=BATTERY, resources=RESOURCES, battery_status=0, resource_status=0):
    return section('BATTERY', battery, battery_status) + section('RESOURCES', resources, resource_status)


def device(serial='one'):
    return Device(serial=serial, state='device', android='15', width=1080, height=2400,
                  battery=50, temperature=25, charging='AC', ram_free=2, rom_used=99, cpu=90)


@pytest.mark.parametrize('count', [20, 40])
def test_warm_fleet_uses_one_shell_per_phone_and_retains_cpu_delta(count, monkeypatch):
    calls = []
    output = [RESOURCES]
    def shell(serial, command, timeout=None):
        calls.append((serial, command, timeout))
        if command == ['dumpsys', 'battery']:
            return BATTERY
        if command == health.HEALTH_CMD:
            return output[0]
        return envelope(resources=output[0])
    monkeypatch.setattr(adb, 'shell', shell)
    registry = Registry()
    devices = [device(str(i)) for i in range(count)]
    for phone in devices:
        registry._read_health(phone)
    assert len(calls) == count
    assert {call[2] for call in calls} == {20}
    assert all((phone.battery, phone.temperature, phone.charging, phone.ram_free, phone.rom_used, phone.cpu)
               == (75, 31.5, 'USB', 60, 20, None) for phone in devices)
    output[0] = RESOURCES.replace('cpu 100 0 100 800', 'cpu 200 0 100 900')
    calls.clear()
    for phone in devices:
        registry._read_health(phone)
    assert len(calls) == count
    assert all(phone.cpu == 50 for phone in devices)


@pytest.mark.parametrize('raw,expected', [
    (envelope(battery_status=1), (None, None, '', 60, 20)),
    (envelope(resource_status=1), (75, 31.5, 'USB', None, None)),
    (section('BATTERY', BATTERY) + '__FARM_RESOURCES_BEGIN__\n' + RESOURCES, (75, 31.5, 'USB', None, None)),
    (section('RESOURCES', RESOURCES), (None, None, '', 60, 20)),
    (envelope(resources='MemTotal: 100000 kB\nMemAvailable: 60000 kB'), (75, 31.5, 'USB', 60, None)),
    ('incomplete or unsupported shell output', (None, None, '', None, None)),
])
def test_subsystem_failure_or_partial_output_cannot_erase_other_measurement(monkeypatch, raw, expected):
    monkeypatch.setattr(adb, 'shell', lambda *args, **kwargs: raw)
    phone = device()
    Registry()._read_health(phone)
    assert (phone.battery, phone.temperature, phone.charging, phone.ram_free, phone.rom_used) == expected
    assert phone.error == ''


@pytest.mark.parametrize('partial,expected', [
    (section('BATTERY', BATTERY).encode(), (75, 31.5, 'USB')),
    (('__FARM_BATTERY_BEGIN__\n' + BATTERY).encode(), (None, None, '')),
    (None, (None, None, '')),
])
def test_timeout_keeps_only_closed_sections_without_transport_retry(monkeypatch, partial, expected):
    calls = []
    def shell(serial, command, timeout=None):
        calls.append(timeout)
        try:
            raise subprocess.TimeoutExpired(['adb'], timeout, output=partial)
        except subprocess.TimeoutExpired as cause:
            raise adb.AdbError('timeout') from cause
    monkeypatch.setattr(adb, 'shell', shell)
    phone = device()
    Registry()._read_health(phone)
    assert calls == [20]
    assert (phone.battery, phone.temperature, phone.charging) == expected
    assert phone.ram_free is None and phone.rom_used is None and phone.cpu is None
    assert phone.error == ''


def test_transport_failure_has_no_automatic_fallback_or_stale_resource_success(monkeypatch):
    calls = []
    def shell(*args, **kwargs):
        calls.append(1)
        raise adb.AdbError('offline')
    monkeypatch.setattr(adb, 'shell', shell)
    phone = device()
    Registry()._read_health(phone)
    assert len(calls) == 1
    assert (phone.battery, phone.temperature, phone.charging) == (None, None, '')
    assert (phone.ram_free, phone.rom_used, phone.cpu) == (None, None, None)


def test_standalone_battery_preserves_its_existing_parser_and_timeout(monkeypatch):
    calls = []
    def shell(serial, command, timeout=None):
        calls.append((serial, command, timeout))
        return BATTERY
    monkeypatch.setattr(adb, 'shell', shell)
    assert adb.battery('one') == {'level': 75, 'temperature': 31.5, 'plugged': 'USB', 'status': 'charging'}
    assert calls == [('one', ['dumpsys', 'battery'], 10)]


@pytest.mark.parametrize('live', [False, True])
def test_poll_frequency_and_measurement_start_timestamp_are_unchanged(monkeypatch, live):
    from importlib import import_module
    module = import_module('farm.devices.registry')
    registry = Registry()
    phone = device()
    registry._devices[phone.serial] = phone
    now, calls = [1000.0], []
    monkeypatch.setattr(module.time, 'time', lambda: now[0])
    monkeypatch.setattr(adb, 'list_devices', lambda: [type('Found', (), {'serial': 'one', 'state': 'device', 'props': {}})()])
    monkeypatch.setattr(module.net, 'all', lambda: [])
    monkeypatch.setattr(module.streaming, 'is_live', lambda serial: live)
    monkeypatch.setattr(registry, '_apply_power', lambda phone, **kwargs: False)
    def shell(*args, **kwargs):
        calls.append(now[0])
        now[0] += 1
        return envelope()
    monkeypatch.setattr(adb, 'shell', shell)
    registry.refresh_once()
    assert calls == [1000]
    assert registry._last_health['one'] == 1000
    interval = config.HEALTH_INTERVAL * (6 if live else 1)
    now[0] = 1000 + interval - .1
    registry.refresh_once()
    assert calls == [1000]
    now[0] = 1000 + interval
    registry.refresh_once()
    assert calls == [1000, 1000 + interval]


@pytest.mark.parametrize('battery_status,resource_status', [(0, 0), (1, 0), (0, 1)])
def test_actual_shell_envelope_keeps_subsystem_exit_statuses_separate(battery_status, resource_status):
    # Execute only a local POSIX shell and synthetic functions, never ADB or
    # host /proc reads. This exercises the production separators and $? flow.
    functions = f'''dumpsys() {{ printf 'level: 75\\ntemperature: 315\\n'; return {battery_status}; }}
head() {{
    case "$*" in
        *meminfo*) printf 'MemTotal: 100000 kB\\nMemAvailable: 60000 kB\\n';;
        *) printf 'cpu 100 0 100 800 0 0 0 0\\n'; return {resource_status};;
    esac
}}
df() {{ printf '/data 100 20 80 20%% /data\\n'; }}
'''
    process = subprocess.run(['sh', '-c', functions + health.POLL_CMD], capture_output=True, text=True, timeout=2)
    assert process.returncode == 0
    assert process.stderr == ''
    battery, resources = health.parse_poll_snapshot(process.stdout)
    assert battery == ({'level': 75, 'temperature': 31.5} if battery_status == 0 else {})
    if resource_status:
        assert resources is None
    else:
        assert health.read(resources, None)[0] == {'ram_free': 60, 'rom_used': 20, 'cpu': None}


def test_duplicate_or_unterminated_markers_do_not_certify_the_affected_section():
    battery, resources = health.parse_poll_snapshot(section('BATTERY', BATTERY) + envelope())
    assert battery == {}
    assert health.read(resources, None)[0]['ram_free'] == 60
    battery, resources = health.parse_poll_snapshot(envelope().replace('__FARM_RESOURCES_END__:0', '__FARM_RESOURCES_END__:'))
    assert battery['level'] == 75
    assert resources is None


def test_failed_resource_section_does_not_replace_previous_cpu_sample(monkeypatch):
    outputs = iter([envelope(), envelope(resource_status=1),
                    envelope(resources=RESOURCES.replace('cpu 100 0 100 800', 'cpu 200 0 100 900'))])
    monkeypatch.setattr(adb, 'shell', lambda *args, **kwargs: next(outputs))
    registry, phone = Registry(), device()
    registry._read_health(phone)
    registry._read_health(phone)
    assert phone.cpu is None
    registry._read_health(phone)
    assert phone.cpu == 50
