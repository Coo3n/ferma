"""Read-only previews, verified writes and process-local undo of Android settings.

Call under registry.idle_action(serial). Only static keys and vetted numeric
values from this device get written. No value is accepted from a client.
"""
import hashlib
import json
import re
import secrets

from .. import adb
from .provisioning import FARM_SETTINGS, _same_value

PROFILES = {'shoot': FARM_SETTINGS[3:], 'run': FARM_SETTINGS,
            'record': [('system', 'show_touches', '1')]}
# Android can omit these overrides. Preserve that state on undo.
_ANIMATION_KEYS = frozenset({'animator_duration_scale', 'window_animation_scale', 'transition_animation_scale'})
_secret = secrets.token_bytes(32)
_sessions = {}


class Conflict(ValueError):
    pass


def current_user(serial):
    try:
        user = adb.shell(serial, ['am', 'get-current-user'], timeout=3).strip()
    except adb.AdbError:
        return None
    return user if re.fullmatch(r'[0-9]{1,8}', user) else None


def _context(serial, profile):
    if profile != 'record':
        return serial, PROFILES[profile]
    user = current_user(serial)
    if user is None:
        raise Conflict('Не удалось определить пользователя Android. Проверьте подключение.')
    # Never retarget a write or undo to a different Android user.
    return (serial, 'record', user), [
        (f'{scope}:{user}', key, value) for scope, key, value in PROFILES[profile]]


def _ensure_owner(serial, identity):
    if isinstance(identity, tuple) and current_user(serial) != identity[2]:
        raise Conflict('Пользователь Android изменился. Повторите проверку.')


def _settings(scope, key, action):
    if key != 'show_touches':
        return ['settings', action, scope, key]
    name, _, user = scope.partition(':')
    if name != 'system' or not re.fullmatch(r'[0-9]{1,8}', user):
        raise Conflict('Пользователь Android изменился. Повторите проверку.')
    return ['settings', '--user', user, action, name, key]


def read(serial, scope, key):
    return adb.shell(serial, _settings(scope, key, 'get'), timeout=3).strip()


def write(serial, scope, key, value):
    if value == 'null' and (key == 'show_touches' or (scope == 'global' and key in _ANIMATION_KEYS)):
        # The device originally had no explicit setting. Only remove our own override.
        args = _settings(scope, key, 'delete')
    else:
        args = _settings(scope, key, 'put') + [value]
    adb.shell(serial, args, timeout=4)


def _equal(current, expected):
    return current == 'null' if expected == 'null' else _same_value(current, expected)


def _observe(serial, scope, key):
    try:
        value = read(serial, scope, key)
    except adb.AdbError:
        return None
    if scope == 'global' and key in _ANIMATION_KEYS and value == 'null':
        return 'null'
    if key == 'show_touches':
        return value if value in ('0', '1', 'null') else None
    pattern = r'[0-9]{1,10}' if key in ('stay_on_while_plugged_in', 'screen_off_timeout') else r'[0-9]{1,3}(?:\.[0-9]{1,12})?'
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else None


def _change(key, before, goal):
    if before is None:
        return 'unknown', goal
    # Preserve the wireless and dock bits when adding AC and USB.
    if key == 'stay_on_while_plugged_in':
        goal = str(int(before) | int(goal))
    return ('same' if _same_value(before, goal) else 'change'), goal


def preview(serial, profile, connection):
    identity, settings = _context(serial, profile)
    result = _preview(serial, profile, connection, identity, settings)
    _ensure_owner(serial, identity)
    return result


def _preview(serial, profile, connection, identity, settings):
    rows = []
    for scope, key, value in settings:
        before = _observe(serial, scope, key)
        status, after = _change(key, before, value)
        rows.append(dict(key=key, before=before, after=after, status=status))
    undo = _sessions.get(identity)
    restore = undo['token'] if undo and undo['connection'] == connection else None
    payload = json.dumps([identity, connection, profile, rows, restore]).encode()
    return dict(rows=rows, profile=profile, restore=restore,
                token=hashlib.blake2b(payload, key=_secret).hexdigest())


def _set(serial, scope, key, desired, ensure_connected):
    ensure_connected()
    if key == 'show_touches' and current_user(serial) != scope.partition(':')[2]:
        raise Conflict('Пользователь Android изменился. Повторите проверку.')
    ensure_connected()
    try:
        write(serial, scope, key, desired)
    except adb.AdbError:
        pass  # A timeout may happen after a successful change. Always verify.
    return _observe(serial, scope, key)


def apply(serial, profile, connection, token, ensure_connected):
    identity, settings = _context(serial, profile)
    result = _preview(serial, profile, connection, identity, settings)
    if token != result['token']:
        raise Conflict('Настройки изменились. Проверьте телефон ещё раз.')
    if any(r['status'] == 'unknown' for r in result['rows']):
        raise Conflict('Не все параметры удалось прочитать. Проверьте телефон ещё раз.')
    session = _sessions[identity] if result['restore'] else dict(connection=connection, changes={})
    for (scope, key, _), row in zip(settings, result['rows']):
        if row['status'] != 'change':
            continue
        if _observe(serial, scope, key) != row['before']:
            row['status'] = 'conflict'
            continue
        actual = _set(serial, scope, key, row['after'], ensure_connected)
        if actual is None or _same_value(actual, row['after']):
            # Save even an unconfirmed write; restore will independently check it.
            session['changes'][key] = (scope, row['before'], row['after'])
            session['token'] = secrets.token_hex(24)
            _sessions[identity] = session
            result['restore'] = session['token']
            row['status'] = 'applied' if actual is not None else 'unknown'
        else:
            row['status'] = 'failed'
    _ensure_owner(serial, identity)
    return result


def restore(serial, profile, connection, token, ensure_connected):
    identity, _ = _context(serial, profile)
    session = _sessions.get(identity)
    if not session or session['connection'] != connection or session['token'] != token:
        raise Conflict('Сохранённые настройки устарели. Проверьте телефон ещё раз.')
    rows = []
    for key, (scope, original, expected) in list(session['changes'].items()):
        before = _observe(serial, scope, key)
        if before is None:
            status = 'unknown'
        elif _equal(before, original):
            status = 'same'
        elif not _same_value(before, expected):
            status = 'conflict'
        else:
            status = 'restored' if _equal(_set(serial, scope, key, original, ensure_connected), original) else 'failed'
        if status in ('restored', 'same', 'conflict'):
            del session['changes'][key]
        rows.append(dict(key=key, before=before, after=original, status=status))
    session['token'] = secrets.token_hex(24) if session['changes'] else None
    if not session['changes']:
        del _sessions[identity]
    _ensure_owner(serial, identity)
    return dict(rows=rows, profile=profile, restore=session['token'], token=None)
