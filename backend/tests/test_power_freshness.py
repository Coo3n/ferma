"""Power admission uses observations, never a successful-looking old value."""
from types import SimpleNamespace
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from farm import adb, scenarios
from farm.devices import power
from farm.devices.registry import Device, Registry
from farm.devices.runner import runner


def output(body='level: 80\ntemperature: 300\nAC powered: false\nUSB powered: false', rc=0):
    return f'__FARM_BATTERY_BEGIN__\n{body}\n__FARM_BATTERY_END__:{rc}\n'


@pytest.fixture
def setup(monkeypatch):
    registry = Registry()
    phone = Device(serial='power-review', state='device', android='15', width=1080, height=2400)
    registry._devices[phone.serial] = phone
    guard, stops, responses = power.PowerGuard(), [], [output()]
    monkeypatch.setattr(power, 'guard', guard)
    monkeypatch.setattr(runner, 'stop_for_power', lambda serial, reason: stops.append((serial, reason)))
    monkeypatch.setattr(scenarios, 'registry', registry)
    monkeypatch.setattr(adb, 'shell', lambda *args, **kwargs: responses[0])
    return registry, phone, guard, stops, responses


def check(phone):
    return scenarios.preflight(SimpleNamespace(needs_accounts=[]), [phone.serial])['devices'][phone.serial]


def test_failed_observation_blocks_lease_and_preflight_without_fabricating_overheat(setup):
    registry, phone, guard, stops, responses = setup
    registry._read_health(phone)
    responses[0] = output(rc=1)
    registry._read_health(phone)
    assert not phone.available
    assert not registry.acquire(phone.serial, 'must-not-start')
    assert check(phone)['status'] == 'power_unknown'
    assert check(phone)['reason_code'] == 'power_poll_failed'
    assert (phone.battery, phone.temperature, phone.charging) == (None, None, '')
    assert phone.rest == '' and guard.view(phone.serial)['state'] == 'ok'
    assert stops == []
    public = phone.to_dict()
    assert public['power_observation_error'] == 'power_poll_failed'
    assert public['battery'] is None and public['temperature'] is None
    assert public['power']['level'] is None, 'The notification payload must not leak last-known charge as current'
    responses[0] = output()
    registry._read_health(phone)
    assert phone.available and check(phone)['status'] == 'ready'


def test_startup_unknown_and_never_supported_temperature_keep_existing_admission(setup):
    registry, phone, _, _, responses = setup
    assert phone.available and check(phone)['status'] == 'ready'
    responses[0] = output('level: 80\nUSB powered: false')
    registry._read_health(phone)
    assert phone.temperature is None and phone.available
    assert registry.acquire(phone.serial, 'allowed')


def test_failed_first_probe_needs_actual_power_measurement_to_clear_failure(setup):
    registry, phone, _, _, responses = setup
    responses[0] = ''
    registry._read_health(phone)
    assert not phone.available
    responses[0] = output('USB powered: false')
    registry._read_health(phone)
    assert not phone.available, 'A charging flag alone does not replace a failed power measurement'
    responses[0] = output('level: 80\nUSB powered: false')
    registry._read_health(phone)
    assert phone.available, 'No new requirement for a never-supported temperature field'


@pytest.mark.parametrize('body', ['level: 80\nUSB powered: false', 'temperature: 300\nUSB powered: false'])
def test_lost_previously_measured_field_stays_incomplete_until_reobserved(setup, body):
    registry, phone, _, _, responses = setup
    registry._read_health(phone)
    responses[0] = output(body)
    registry._read_health(phone)
    assert not phone.available
    assert check(phone)['reason_code'] == 'power_observation_incomplete'
    registry._read_health(phone)
    assert not phone.available, 'Missing-field knowledge must survive more than one poll'
    responses[0] = output()
    registry._read_health(phone)
    assert phone.available


def test_failed_latch_and_supported_fields_survive_disconnect(setup):
    registry, phone, _, _, responses = setup
    registry._read_health(phone)
    responses[0] = ''
    registry._read_health(phone)
    phone.state = 'offline'
    phone.forget_health()
    phone.state = 'device'
    assert not registry.acquire(phone.serial, 'must-not-bypass')
    responses[0] = output('level: 80\nUSB powered: false')
    registry._read_health(phone)
    assert check(phone)['reason_code'] == 'power_observation_incomplete'


def test_failed_poll_does_not_invent_unplugging_or_advance_old_critical_timer(setup, monkeypatch):
    registry, phone, guard, stops, responses = setup
    responses[0] = output('level: 10\ntemperature: 300\nUSB powered: true')
    registry._read_health(phone)
    assert guard.view(phone.serial)['state'] == 'ok'
    responses[0] = ''
    registry._read_health(phone)
    assert guard.view(phone.serial)['state'] == 'ok' and stops == []


def test_real_dumpsys_indentation_preserves_confirmed_charging(setup):
    registry, phone, guard, stops, responses = setup
    responses[0] = output('  level: 4\n  temperature: 300\n  AC powered: false\n  USB powered: true')
    registry._read_health(phone)
    assert phone.available and not phone.rest
    assert guard.view(phone.serial)['state'] == 'ok' and stops == []


def test_missing_usb_flag_cannot_prove_unplugging_or_start_countdown(setup):
    registry, phone, guard, stops, responses = setup
    responses[0] = output('level: 10\ntemperature: 300\nUSB powered: true')
    registry._read_health(phone)
    responses[0] = output('level: 10\ntemperature: 300\nAC powered: false')
    registry._read_health(phone)
    assert phone.power_observation_error == 'power_observation_incomplete'
    assert not phone.available
    assert guard.view(phone.serial)['state'] == 'ok' and stops == []


def test_reported_wireless_power_is_not_mistaken_for_unplugged(setup):
    registry, phone, guard, stops, responses = setup
    responses[0] = output('level: 4\ntemperature: 300\nAC powered: false\nUSB powered: false\nWireless powered: true')
    registry._read_health(phone)
    assert phone.charging and phone.available
    assert guard.view(phone.serial)['state'] == 'ok' and stops == []


def test_resource_parse_failure_cannot_skip_confirmed_overheat(setup):
    registry, phone, guard, stops, responses = setup
    responses[0] = output('level: 80\ntemperature: 470\nUSB powered: false') + (
        '__FARM_RESOURCES_BEGIN__\nMemTotal: ' + '9' * 5000 + ' kB\n'
        '__FARM_RESOURCES_END__:0\n')
    registry._read_health(phone)
    assert phone.rest and guard.view(phone.serial)['state'] == 'rest'
    assert len(stops) == 1
    assert phone.ram_free is None and phone.rom_used is None and phone.cpu is None


@pytest.mark.parametrize('bad_level', ['²', '9' * 5000, '999'], ids=['unicode-digit', 'oversized-integer', 'out-of-range'])
def test_malformed_battery_field_does_not_hide_measured_hot_temperature(setup, bad_level):
    registry, phone, guard, stops, responses = setup
    registry._read_health(phone)
    responses[0] = output(f'level: {bad_level}\ntemperature: 470\nUSB powered: false')
    registry._read_health(phone)
    assert phone.battery is None and phone.temperature == 47
    assert phone.power_observation_error == 'power_observation_incomplete'
    assert phone.rest and guard.view(phone.serial)['state'] == 'rest'
    assert len(stops) == 1


@pytest.mark.parametrize('partial,blocked', [(output().encode(), False), (b'__FARM_BATTERY_BEGIN__\nlevel: 80', True)])
def test_timeout_only_accepts_closed_battery_and_does_not_retry(setup, monkeypatch, partial, blocked):
    registry, phone, _, _, _ = setup
    calls = []
    def shell(*args, **kwargs):
        calls.append(kwargs['timeout'])
        try:
            raise subprocess.TimeoutExpired(['adb'], 20, output=partial)
        except subprocess.TimeoutExpired as cause:
            raise adb.AdbError('timeout') from cause
    monkeypatch.setattr(adb, 'shell', shell)
    registry._read_health(phone)
    assert phone.available is not blocked
    assert calls == [20]


def test_metadata_failure_before_power_poll_is_not_a_measured_power_failure(setup, monkeypatch):
    registry, phone, _, _, _ = setup
    phone.width = 0
    monkeypatch.setattr(adb, 'screen_size', lambda serial: (_ for _ in ()).throw(adb.AdbError('size failed')))
    registry._read_health(phone)
    assert phone.available and phone.power_observation_error == ''


def test_measured_hot_temperature_without_level_still_stops_and_latches_cooldown(setup):
    registry, phone, guard, stops, responses = setup
    registry._read_health(phone)
    responses[0] = output('temperature: 470\nUSB powered: false')
    registry._read_health(phone)
    assert phone.rest and guard.view(phone.serial)['state'] == 'rest'
    assert len(stops) == 1
    assert phone.power_observation_error == 'power_observation_incomplete'
    responses[0] = output('level: 80\nUSB powered: false')
    registry._read_health(phone)
    assert phone.rest and not phone.available
    responses[0] = output('level: 80\ntemperature: 390\nAC powered: false\nUSB powered: false')
    registry._read_health(phone)
    assert phone.available and not phone.rest


def test_measured_hot_temperature_without_ever_known_level_is_not_ignored(setup):
    registry, phone, guard, stops, responses = setup
    responses[0] = output('temperature: 470')
    registry._read_health(phone)
    assert phone.rest and guard.view(phone.serial)['state'] == 'rest'
    assert len(stops) == 1


def test_overheat_requires_measured_cooling_even_if_temperature_becomes_unknown():
    guard = power.PowerGuard()
    assert guard.update('hot', 80, 47, False, now=0)['state'] == 'rest'
    assert guard.update('hot', 80, None, False, now=1)['state'] == 'rest'
    assert guard.update('hot', 80, 39, False, now=2)['state'] == 'ok'


def test_heat_seen_during_battery_rest_also_requires_measured_cooling():
    guard = power.PowerGuard()
    guard.update('hot', 4, 30, False, now=0)
    guard.update('hot', 4, 47, False, now=1)
    assert guard.update('hot', 80, None, False, now=2)['state'] == 'rest'
    assert guard.update('hot', 80, 39, False, now=3)['state'] == 'ok'


def test_battery_rest_without_temperature_keeps_existing_charging_hysteresis():
    guard = power.PowerGuard()
    guard.update('no-sensor', 4, None, False, now=0)
    assert guard.update('no-sensor', 25, None, False, now=1)['state'] == 'rest'
    assert guard.update('no-sensor', 25, None, True, now=2)['state'] == 'ok'


def test_disabled_and_confirmed_rest_are_rejected_at_lease_boundary(setup):
    registry, phone, _, _, _ = setup
    phone.enabled = False
    assert not registry.acquire(phone.serial, 'disabled')
    assert phone.start_block_code == 'device_disabled'
    phone.enabled, phone.rest = True, 'перегрев'
    assert not registry.acquire(phone.serial, 'resting')
    assert phone.start_block_code == 'device_resting'


def test_observation_time_only_moves_for_measured_power_and_has_no_age_admission(setup, monkeypatch):
    from importlib import import_module
    registry_module = import_module('farm.devices.registry')
    registry, phone, _, _, responses = setup
    now = [1000.0]
    monkeypatch.setattr(registry_module.time, 'time', lambda: now[0])
    registry._read_health(phone)
    assert phone.power_observed_at == 1000
    now[0] = 100000
    assert phone.available, 'No new TTL policy, including 120-second live polling'
    responses[0] = ''
    registry._read_health(phone)
    assert phone.power_observed_at == 1000 and not phone.available


def test_failed_observation_publication_waits_for_registry_lock(setup, monkeypatch):
    registry, phone, _, _, responses = setup
    registry._read_health(phone)
    observed = threading.Event()
    def shell(*args, **kwargs):
        observed.set()
        return ''
    monkeypatch.setattr(adb, 'shell', shell)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with registry._lock:
            pending = pool.submit(registry._read_health, phone)
            assert observed.wait(1), 'Transport must not hold the registry lock'
            assert phone.battery == 80 and phone.available
        pending.result(2)
    assert not phone.available and phone.battery is None
