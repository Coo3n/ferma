"""Bounded read-only Android environment evidence, not app attestation.

No su invocation, root request, full property dump, identifiers or account data.
The current ADB shell and a sandboxed Android app can have different privileges.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re

from . import adb

TIMEOUT = 6
MAX_OUTPUT = 16384
_PROPERTIES = {
    'release': 'ro.build.version.release', 'sdk': 'ro.build.version.sdk',
    'patch': 'ro.build.version.security_patch', 'build_type': 'ro.build.type',
    'tags': 'ro.build.tags', 'debuggable': 'ro.debuggable',
    'qemu': 'ro.kernel.qemu', 'boot_qemu': 'ro.boot.qemu',
    'hardware': 'ro.hardware', 'model': 'ro.product.model',
    'manufacturer': 'ro.product.manufacturer',
    'verified_boot': 'ro.boot.verifiedbootstate',
    'bootloader_locked': 'ro.boot.flash.locked',
}
# All commands and property names are constants. Neither serial nor client input
# is interpolated into the device shell; serial travels in adb's -s argument.
SCRIPT = "printf '__farm_cap_uid__\\n'; id -u 2>/dev/null\n" \
         "printf '__farm_cap_su__\\n'; command -v su >/dev/null 2>&1; printf '%s\\n' \"$?\"\n"
SCRIPT += ''.join(f"printf '__farm_cap_{key}__\\n'; getprop {prop} 2>/dev/null\n"
                  for key, prop in _PROPERTIES.items())
_SETTINGS = ('adb_enabled', 'development_settings_enabled')
SCRIPT += ''.join(f"printf '__farm_cap_{key}__\\n'; settings get global {key} 2>/dev/null\n"
                  for key in _SETTINGS)
SCRIPT += "printf '__farm_cap_selinux__\\n'; getenforce 2>/dev/null; true\n"


# Only the laboratory watcher asks for boot lifetime and system-wide OOM
# counters. An absent field (including SELinux denial) stays unknown.
_LAB_SCRIPT = SCRIPT + (
    "printf '__farm_cap_boot_count__\\n'; settings get global boot_count 2>/dev/null\n"
    "printf '__farm_cap_uptime__\\n'; cut -d ' ' -f 1 /proc/uptime 2>/dev/null\n"
    "printf '__farm_cap_oom_kill__\\n'; grep '^oom_kill ' /proc/vmstat 2>/dev/null; true\n"
)


class CapabilityError(RuntimeError):
    pass


def _fields(output: str) -> dict[str, str]:
    if not isinstance(output, str) or len(output) > MAX_OUTPUT:
        raise CapabilityError('Не удалось прочитать профиль. Проверьте подключение и повторите.')
    chunks = re.split(r'^__farm_cap_([a-z_]+)__\r?\n', output, flags=re.M)
    result = {}
    allowed = set(_PROPERTIES) | set(_SETTINGS) | {'uid', 'su', 'selinux', 'boot_count', 'uptime', 'oom_kill'}
    for index in range(1, len(chunks) - 1, 2):
        key, value = chunks[index], chunks[index + 1].strip()
        # Malformed/repeated markers cannot fabricate a stronger observation.
        if key not in allowed or key in result or len(value) > 256 or '\n' in value:
            if key in allowed:
                result[key] = ''
            continue
        result[key] = value
    if not result:
        raise CapabilityError('Телефон не вернул профиль. Проверьте подключение и повторите.')
    return result


def _match(raw: str | None, pattern: str) -> str | None:
    return raw if raw and re.fullmatch(pattern, raw) else None


def collect(serial: str) -> dict:
    return _collect(serial, lab=False)


def collect_lab(serial: str) -> dict:
    return _collect(serial, lab=True)


def _runtime(fields):
    boots = _match(fields.get('boot_count'), r'[0-9]{1,9}')
    uptime = _match(fields.get('uptime'), r'[0-9]{1,10}(?:\.[0-9]{1,6})?')
    kills = _match(fields.get('oom_kill'), r'oom_kill [0-9]{1,12}')
    return {'boot_count': int(boots) if boots else None,
            'uptime_s': int(uptime.split('.')[0]) if uptime else None,
            'oom_kill': int(kills.split()[-1]) if kills else None}


def _collect(serial: str, *, lab: bool) -> dict:
    script = _LAB_SCRIPT if lab else SCRIPT
    try:
        fields = _fields(adb.shell(serial, script, timeout=TIMEOUT))
    except (adb.AdbError, OSError):
        # ADB errors can contain serial, paths and arbitrary device stderr.
        raise CapabilityError('Профиль недоступен. Проверьте подключение и повторите.') from None
    uid_raw = _match(fields.get('uid'), r'\d{1,10}')
    uid = int(uid_raw) if uid_raw is not None else None
    su = {'0': True, '1': False}.get(fields.get('su'))
    tags_raw = fields.get('tags', '')
    tags = sorted(set(tags_raw.split(','))) if tags_raw and all(tag in {'release-keys', 'test-keys', 'dev-keys'} for tag in tags_raw.split(',')) else None
    build_type = fields.get('build_type') if fields.get('build_type') in {'user', 'userdebug', 'eng'} else None
    debuggable = {'0': False, '1': True}.get(fields.get('debuggable'))
    release = _match(fields.get('release'), r'\d{1,3}(?:\.\d{1,3}){0,3}')
    sdk_raw = _match(fields.get('sdk'), r'\d{1,3}')
    patch = _match(fields.get('patch'), r'\d{4}-\d{2}-\d{2}')
    if patch:
        try:
            datetime.strptime(patch, '%Y-%m-%d')
        except ValueError:
            patch = None
    selinux = {'Enforcing': 'enforcing', 'Permissive': 'permissive', 'Disabled': 'disabled'}.get(fields.get('selinux'), 'unknown')
    hints = []
    if fields.get('qemu') == '1' or fields.get('boot_qemu') == '1':
        hints.append('qemu_property')
    # Return fixed reason IDs, never arbitrary model/hardware strings.
    hardware = fields.get('hardware', '').lower()
    model = fields.get('model', '').lower()
    manufacturer = fields.get('manufacturer', '').lower()
    if hardware in {'goldfish', 'ranchu', 'vbox86'}:
        hints.append('emulator_hardware')
    if model in {'sdk', 'google_sdk', 'android sdk built for x86', 'android sdk built for arm64', 'sdk_gphone64_arm64', 'sdk_gphone64_x86_64'}:
        hints.append('emulator_model')
    if manufacturer == 'genymotion':
        hints.append('emulator_manufacturer')
    emulator_observed = fields.get('qemu') in {'0', '1'} or fields.get('boot_qemu') in {'0', '1'}
    complete = all(v is not None for v in (uid, su, tags, build_type, debuggable, release, sdk_raw, patch)) and selinux != 'unknown'
    result = {
        'checked_at': datetime.now(timezone.utc).isoformat(),
        'status': 'complete' if complete else 'partial',
        'adb_uid': uid, 'adb_shell_root': uid == 0 if uid is not None else None,
        'su_present': su, 'su_scope': 'PATH',
        'root_granted': None, 'root_granted_scope': 'application',
        'os': {'release': release, 'sdk': int(sdk_raw) if sdk_raw else None, 'security_patch': patch},
        'build': {'type': build_type, 'tags': tags, 'debuggable': debuggable},
        'selinux': selinux,
        'emulator': {'status': 'hints_found' if hints else 'not_observed' if emulator_observed else 'unknown', 'hints': hints},
        'play_integrity': {'status': 'unknown', 'reason': 'requires_app_integration'},
        'server_acceptance': {'status': 'unknown', 'reason': 'requires_app_integration'},
        'boot': {
            'verified_boot': fields.get('verified_boot') if fields.get('verified_boot') in {'green', 'yellow', 'orange'} else None,
            'bootloader_locked': {'0': False, '1': True}.get(fields.get('bootloader_locked')),
        },
        'settings': {key: {'0': False, '1': True}.get(fields.get(key)) for key in _SETTINGS},
    }
    if lab:
        result['runtime'] = _runtime(fields)
    result['signals'] = _signals(result)
    # Integration-only unknowns never make an otherwise measured snapshot partial.
    if any(s['status'] == 'unknown' for s in result['signals']
           if s['id'] not in {'play_integrity', 'server_acceptance', 'root_granted'}):
        result['status'] = 'partial'
    return result


# IDs/methods/actions are fixed server text, never device-supplied strings.
_SIGNAL_SPECS = (
    ('adb_uid', 'id -u', 'high', 'Сопоставьте права ADB shell с ожидаемой тестовой конфигурацией.'),
    ('adb_shell_root', 'id -u', 'high', 'Права ADB shell не подтверждают root у приложения.'),
    ('su_present', 'command -v su (exit status only)', 'high', 'Сравните состав тестового образа; наличие su не означает выданные права.'),
    ('os.release', 'getprop ro.build.version.release', 'medium', 'Сверьте поддерживаемую версию Android в требованиях тестового приложения.'),
    ('os.sdk', 'getprop ro.build.version.sdk', 'medium', 'Сверьте API level с требованиями тестового приложения.'),
    ('os.security_patch', 'getprop ro.build.version.security_patch', 'medium', 'Сверьте дату обновления с требованиями тестовой среды.'),
    ('build.type', 'getprop ro.build.type', 'medium', 'Сопоставьте тип сборки с разрешённой тестовой конфигурацией.'),
    ('build.tags', 'getprop ro.build.tags', 'medium', 'Сопоставьте метки сборки с документацией образа.'),
    ('build.debuggable', 'getprop ro.debuggable', 'medium', 'Проверьте, предусмотрена ли отладочная сборка в тестовой среде.'),
    ('selinux', 'getenforce', 'high', 'Сравните режим SELinux с требованиями тестового образа.'),
    ('emulator', 'allowlisted getprop emulator hints', 'medium', 'Проверьте, разрешены ли эмуляторы в вашей тестовой среде; отсутствие признаков не доказывает физическое устройство.'),
    ('boot.verified_boot', 'getprop ro.boot.verifiedbootstate', 'medium', 'Сопоставьте состояние загрузки с документацией образа. Свойство ОС не заменяет аттестацию.'),
    ('boot.bootloader_locked', 'getprop ro.boot.flash.locked', 'medium', 'Сверьте состояние загрузчика с тестовой конфигурацией. Не меняйте блокировку автоматически.'),
    ('settings.adb_enabled', 'settings get global adb_enabled', 'medium', 'Это настройка ADB по USB, прочитанная shell; не результат проверки приложением.'),
    ('settings.development_settings_enabled', 'settings get global development_settings_enabled', 'medium', 'Сопоставьте настройки разработчика с разрешённой тестовой конфигурацией.'),
    ('root_granted', 'not_checked', 'none', 'Доступ приложения к root не проверяется и не запрашивается.'),
    ('play_integrity', 'not_checked', 'none', 'Для вердикта нужна разрешённая интеграция конкретного приложения с Play Integrity.'),
    ('server_acceptance', 'not_checked', 'none', 'Причину отказа может подтвердить только ответ разрешённой тестовой среды.'),
)


def _signals(report: dict) -> list[dict]:
    signals = []
    for name, method, confidence, action in _SIGNAL_SPECS:
        value = report
        for part in name.split('.'):
            value = value.get(part) if isinstance(value, dict) else None
        integration = name in {'root_granted', 'play_integrity', 'server_acceptance'}
        unknown = integration or value is None or value == 'unknown' or (
            isinstance(value, dict) and value.get('status') == 'unknown')
        signals.append({
            'id': name, 'value': None if unknown else value,
            'status': 'unknown' if unknown else 'measured',
            'method': method, 'confidence': 'none' if unknown else confidence,
            'reason': ('requires_app_integration' if integration else 'unavailable_or_invalid') if unknown else 'observed_in_adb_shell',
            'action': action,
        })
    return signals
