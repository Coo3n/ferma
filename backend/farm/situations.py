"""Versioned situation contracts shared by recipes, teaching and execution.

No device access happens here. Predicates are data, never Python expressions.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import re
import uuid

PACKAGE_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)*$')
ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,96}$')
TRIGGERS = ('step_missing', 'screen_obstacle', 'branch_unknown')
SAFE_KINDS = frozenset(('click', 'tap', 'double_tap', 'long_tap', 'swipe', 'key',
                        'type', 'sleep', 'wait', 'wait_gone', 'expect', 'call',
                        'loop', 'until', 'if_seen', 'if_phone', 'chance', 'break'))
_GENERIC = {'ок', 'ok', 'да', 'нет', 'cancel', 'отмена', 'закрыть', 'close',
            'позже', 'later', 'назад', 'back', 'продолжить', 'continue'}


class SituationError(ValueError):
    pass


class SituationConflict(SituationError):
    pass


def revision(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _identity(value, field='id', *, optional=False):
    if optional and not value:
        return ''
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise SituationError(f'{field}: недопустимый идентификатор')
    return value


def _package(value):
    if not isinstance(value, str) or not PACKAGE_RE.fullmatch(value):
        raise SituationError('Укажите приложение, в котором узнавать ситуацию.')
    return value


def normalize_predicate(raw, *, package=None) -> dict:
    """OR alternatives of AND positives and NOT negatives; one fresh dump."""
    from .ui import scope
    if not isinstance(raw, dict):
        raise SituationError('Укажите признаки экрана и ожидаемого результата.')
    groups = raw.get('any')
    if not isinstance(groups, list) or not 1 <= len(groups) <= 8:
        raise SituationError('Условие: от 1 до 8 вариантов узнавания.')
    allowed = scope.TARGET_KEYS - {'resourceIdMatches', 'textMatches',
                                    'descriptionMatches', 'classNameMatches'}

    def selector(value):
        if not isinstance(value, dict) or not value or set(value) - allowed:
            raise SituationError('Условие содержит неподдерживаемый признак элемента.')
        result = {}
        for key, val in value.items():
            if key == 'instance':
                if type(val) is not int or val < 0:
                    raise SituationError('Номер элемента должен быть неотрицательным целым.')
            elif key == 'clickable':
                if type(val) is not bool:
                    raise SituationError('clickable: ожидается логическое значение.')
            elif not isinstance(val, str) or not val.strip() or len(val) > 400:
                raise SituationError('Признак элемента должен быть непустой строкой до 400 символов.')
            result[key] = val
        return result

    out = []
    for group in groups:
        if not isinstance(group, dict) or set(group) - {'all', 'none'}:
            raise SituationError('Условие: ожидаются группы «все признаки» и «кроме».')
        positive, negative = group.get('all'), group.get('none', [])
        if not isinstance(positive, list) or not 1 <= len(positive) <= 8 \
                or not isinstance(negative, list) or len(negative) > 8:
            raise SituationError('Нужен хотя бы один положительный признак экрана.')
        yes, no = [selector(x) for x in positive], [selector(x) for x in negative]
        meaningful = any(k in ('resourceId', 'text', 'textContains', 'textStartsWith',
                              'description', 'descriptionContains', 'descriptionStartsWith')
                         and str(v).strip().lower() not in _GENERIC
                         and not str(v).startswith(('com.android.systemui', 'android:id/'))
                         for sel in yes for k, v in sel.items())
        if not meaningful:
            raise SituationError('Добавьте отличающий признак окна: одного «ОК» или системной кнопки мало.')
        out.append({'all': yes, 'none': no})
    result = {'any': out}
    if package is not None:
        result['package'] = _package(raw.get('package') or package)
    return result


def _bindings(raw):
    from .recorder import steps
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SituationError('Источники параметров должны быть объектом.')
    out = {}
    for name, binding in raw.items():
        if not isinstance(name, str) or not steps.PARAM_NAME_RE.fullmatch(name) or not isinstance(binding, dict):
            raise SituationError('Недопустимый параметр решения.')
        if binding.get('source') == 'literal':
            value = binding.get('value')
            if type(value) not in (str, int, float, bool, type(None)) \
                    or (type(value) is float and not math.isfinite(value)):
                raise SituationError('Значение параметра должно быть обычным JSON-значением.')
            out[name] = {'source': 'literal', 'value': value}
        elif binding.get('source') == 'account':
            if binding.get('platform') not in steps.PLATFORMS or binding.get('field') not in steps.ACCOUNT_FIELDS:
                raise SituationError('Укажите платформу и поле аккаунта текущего телефона.')
            out[name] = {'source': 'account', 'platform': binding['platform'], 'field': binding['field']}
        else:
            raise SituationError('Параметр общего решения: своё значение или поле аккаунта телефона.')
    return out


def normalize_rules(raw, steps=None, *, owner='') -> list:
    from .recorder import steps as schema
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise SituationError('Знакомые ситуации должны быть списком.')
    out, seen = [], set()
    uids = {s.get('uid') for s in steps or [] if isinstance(s, dict) and s.get('uid')}
    for value in raw:
        if not isinstance(value, dict):
            raise SituationError('Ситуация должна быть объектом.')
        identity = _identity(value.get('id') or uuid.uuid4().hex)
        if identity in seen:
            raise SituationError('Две ситуации имеют одинаковый идентификатор.')
        seen.add(identity)
        scope = value.get('scope', 'scenario')
        if scope not in ('scenario', 'application'):
            raise SituationError('Область решения: сюжет или приложение.')
        event = value.get('trigger') or value.get('event')
        if event not in TRIGGERS:
            raise SituationError('Неизвестный вид ситуации.')
        scenario = str(owner or value.get('scenario') or '') if scope == 'scenario' else ''
        if scenario and not schema.RUN_RE.fullmatch(scenario):
            raise SituationError('Недопустимое имя сюжета.')
        step_uid = _identity(value.get('step_uid'), 'step_uid', optional=True)
        if scope == 'application' and step_uid:
            raise SituationError('Общее решение не привязывается к шагу исходного сюжета.')
        if step_uid and steps is not None and step_uid not in uids:
            raise SituationError('Шаг ситуации удалён или изменился: перепривяжите решение.')
        package = _package(value.get('package'))
        name = str(value.get('name') or '').strip()
        if not name or len(name) > 160:
            raise SituationError('Назовите решение (до 160 символов).')
        actions = schema.normalize_steps(value.get('steps'))
        if not actions or any(s['kind'] not in SAFE_KINDS for s in actions):
            raise SituationError('Решение должно содержать обычные действия, без административных команд.')
        from .recorder import save
        portable_assets = value.get('assets') or {}
        decoded = save._decode_assets(portable_assets)
        required_images = {s['crop'] for s in actions if s.get('crop')}
        if scope == 'application' and required_images - decoded.keys():
            raise SituationError('Передайте картинки решения вместе с общим правилом: исходный сюжет может быть другим.')
        bindings = _bindings(value.get('bindings'))
        missing = {s['param'] for s in actions if s.get('param')} - bindings.keys()
        if scope == 'application' and missing:
            raise SituationError('Для общего решения задайте собственный источник: ' + ', '.join(sorted(missing)))
        tries = value.get('max_attempts', 3)
        if type(tries) is not int or not 1 <= tries <= 3:
            raise SituationError('Число попыток решения: от 1 до 3.')
        app_version = value.get('app_version') or ''
        if not isinstance(app_version, str) or len(app_version) > 100:
            raise SituationError('Некорректная версия приложения.')
        rule = {'id': identity, 'name': name, 'scope': scope, 'scenario': scenario,
                'trigger': event, 'step_uid': step_uid, 'package': package,
                'app_version': app_version, 'enabled': bool(value.get('enabled', True)),
                'when': normalize_predicate(value.get('when')),
                'steps': actions, 'expected': normalize_predicate(value.get('expected'), package=package),
                'bindings': bindings, 'max_attempts': tries}
        if decoded:
            # Canonical portable bytes; no references to another recipe directory.
            import base64
            rule['assets'] = {name: base64.b64encode(data).decode('ascii') for name, data in decoded.items()}
            width = save._width(value.get('screen_width'))
            if width:
                rule['screen_width'] = width
        rule['revision'] = revision(rule)
        out.append(rule)
    return deepcopy(out)


def list_rules(scenario='', package=''):
    from .situation_store import list_rules as function
    return function(scenario, package)


def save_rule(rule, scenario='', expected_revision='', command_id=''):
    from .situation_store import save_rule as function
    return function(rule, scenario, expected_revision, command_id)


def delete_rule(id, scope, scenario='', package='', expected_revision=''):
    from .situation_store import delete_rule as function
    return function(id, scope, scenario, package, expected_revision)


def read_application_rules():
    from .situation_store import read_application_rules as function
    return function()
