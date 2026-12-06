"""Atomic situation memory. Lock order is recipe lock, then registry lock."""
from __future__ import annotations

from copy import deepcopy
import json
import hashlib
import os
from pathlib import Path
import tempfile
import threading
import uuid

from . import config
from .situations import (SituationError, SituationConflict, normalize_rules,
                         revision, SAFE_KINDS)
from .recorder import save

_lock = threading.RLock()


def application_registry_path():
    return Path(config.DATA_DIR) / 'situations' / 'applications.json'


def _read():
    try:
        value = json.loads(application_registry_path().read_text('utf-8'))
    except FileNotFoundError:
        return {'rules': [], 'commands': {}, 'pending': {}}
    if not isinstance(value, dict) or not isinstance(value.get('rules'), list) \
            or not isinstance(value.get('commands', {}), dict):
        raise SituationError('Память ситуаций повреждена. Исходный файл сохранён.')
    value.setdefault('commands', {})
    value.setdefault('pending', {})
    if not isinstance(value['pending'], dict):
        raise SituationError('Журнал сохранения ситуаций повреждён.')
    return value


def _write(value):
    path = application_registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         prefix='.applications.', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, sort_keys=True, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def read_application_rules():
    with save._lock, _lock:
        registry = _read()
        _recover_pending(registry)
        rules = normalize_rules(registry['rules'])
        if any(rule['scope'] != 'application' for rule in rules):
            raise SituationError('В общей памяти найдено правило с неверной областью.')
        return rules


def list_rules(scenario='', package=''):
    with save._lock, _lock:
        registry = _read()
        _recover_pending(registry)
        recipe = save.load_recipe(scenario) if scenario else None
        local = normalize_rules((recipe or {}).get('situations', []),
                                (recipe or {}).get('steps'), owner=scenario)
        app = normalize_rules(registry['rules'])
        if package:
            local = [r for r in local if r['package'] == package]
            app = [r for r in app if r['package'] == package]
        rules = local + app
        return {'rules': deepcopy(rules), 'revision': revision(rules)}


def _validate_calls(actions, visited=None):
    """Auto solutions cannot smuggle an administrative action through call."""
    visited = set() if visited is None else visited
    for action in actions:
        if action['kind'] not in SAFE_KINDS | {'finish', 'branch'}:
            raise SituationError('Вызываемый сюжет содержит административное действие: ' + action['kind'])
        keys = ([action['args']['scenario']] if action['kind'] == 'call' else
                [a['run'] for a in action.get('arms') or [] if a.get('run')])
        for key in keys:
            if key in visited:
                continue
            visited.add(key)
            recipe = save.load_recipe(key)
            path = save.target_path(key)
            from . import scenarios
            if not recipe or not path.is_file() or not scenarios.is_recorded(path):
                raise SituationError(f'Для автоматического обхода нужен записанный сюжет «{key}».')
            if recipe.get('code_sha256') != hashlib.sha256(path.read_bytes()).hexdigest():
                raise SituationError(f'Код сюжета «{key}» изменён вручную. Пересохраните его в конструкторе перед автоматическим обходом.')
            from .recorder.steps import normalize_steps
            _validate_calls(normalize_steps(recipe.get('steps')), visited)


def _save_recipe(key, recipe, rules):
    if not recipe:
        raise SituationError('Сюжет нельзя редактировать: нет записанного рецепта.')
    save.save(key, recipe['meta'], recipe.get('params', {}), recipe['steps'],
              overwrite=True, assets=save.load_assets(key),
              screen_width=recipe.get('screen_width'), situations=rules)


def _complete_pending(registry, key):
    """Publish the destination first; an interrupted move can duplicate, never lose."""
    transaction = registry['pending'][key]
    owner = transaction['owner']
    desired_app = transaction['app_rules']
    if revision(registry['rules']) not in (transaction['old_app_revision'], revision(desired_app)):
        raise SituationConflict('Общая память изменилась во время незавершённого сохранения.')
    if transaction['destination'] == 'application' and registry['rules'] != desired_app:
        registry['rules'] = desired_app
        _write(registry)
    if transaction['local_rules'] is not None:
        recipe = save.load_recipe(owner)
        if recipe is None:
            raise SituationConflict('Сюжет удалён во время сохранения решения.')
        current = normalize_rules(recipe.get('situations', []), recipe.get('steps'), owner=owner)
        if current != transaction['local_rules']:
            if save.execution_revision(save.target_path(owner)) != transaction['owner_revision']:
                raise SituationConflict('Сюжет изменился во время сохранения решения. Исходные данные сохранены.')
            _save_recipe(owner, recipe, transaction['local_rules'])
    registry['rules'] = desired_app
    result = transaction['result']
    if transaction['command_id']:
        registry['commands'][transaction['command_id']] = {
            'fingerprint': transaction['fingerprint'], 'result': result}
    del registry['pending'][key]
    _write(registry)
    return deepcopy(result)


def _recover_pending(registry):
    for key in list(registry['pending']):
        _complete_pending(registry, key)


def save_rule(rule, scenario='', expected_revision='', command_id=''):
    if not isinstance(rule, dict):
        raise SituationError('Не задано решение ситуации.')
    fingerprint = revision({'rule': rule, 'scenario': scenario, 'expected_revision': expected_revision})
    with save._lock, _lock:
        registry = _read()
        _recover_pending(registry)
        if command_id in registry['commands']:
            old = registry['commands'][command_id]
            if old['fingerprint'] != fingerprint:
                raise SituationConflict('Этот запрос уже использован для другого изменения.')
            return deepcopy(old['result'])
        value = deepcopy(rule)
        if not value.get('id') and command_id:
            value['id'] = uuid.uuid5(uuid.NAMESPACE_URL, 'farm-situation:' + command_id).hex
        owner = scenario or value.get('scenario') or ''
        recipe = save.load_recipe(owner) if owner else None
        if recipe:
            required = {step.get('crop') for step in value.get('steps') or []
                        if isinstance(step, dict) and step.get('crop')}
            portable = dict(value.get('assets') or {})
            if required - portable.keys():
                existing_assets = save.load_assets(owner)
                portable.update({name: existing_assets[name] for name in required - portable.keys()
                                 if name in existing_assets})
            if portable:
                value['assets'] = portable
                value.setdefault('screen_width', recipe.get('screen_width'))
        normalized = normalize_rules([value], (recipe or {}).get('steps') if value.get('scope', 'scenario') == 'scenario' else None,
                                     owner=owner)[0]
        if normalized['scope'] == 'scenario' and not recipe:
            raise SituationError('Выберите редактируемый сюжет для решения.')
        if normalized['enabled']:
            _validate_calls(normalized['steps'])
        app = normalize_rules(registry['rules'])
        local = normalize_rules((recipe or {}).get('situations', []), (recipe or {}).get('steps'), owner=owner)
        matches = [r for r in local + app if r['id'] == normalized['id']]
        existing = matches[0] if matches else None
        if expected_revision and (existing is None or existing['revision'] != expected_revision):
            raise SituationConflict('Решение изменилось. Откройте его заново.')
        elif existing and not expected_revision:
            if existing['revision'] != normalized['revision']:
                raise SituationConflict('Для изменения решения нужна его актуальная версия.')
        destination = normalized['scope']
        new_local = [r for r in local if r['id'] != normalized['id']]
        new_app = [r for r in app if r['id'] != normalized['id']]
        (new_local if destination == 'scenario' else new_app).append(normalized)
        result = {'saved': True, 'rule': normalized, 'revision': normalized['revision']}
        transaction_id = command_id or uuid.uuid4().hex
        registry['pending'][transaction_id] = {
            'owner': owner, 'owner_revision': save.execution_revision(save.target_path(owner)) if recipe else '',
            'local_rules': new_local if recipe and new_local != local else None,
            'app_rules': new_app, 'old_app_revision': revision(app),
            'destination': destination, 'command_id': command_id,
            'fingerprint': fingerprint, 'result': result}
        _write(registry)
        return _complete_pending(registry, transaction_id)


def delete_rule(id, scope, scenario='', package='', expected_revision=''):
    if scope not in ('scenario', 'application'):
        raise SituationError('Область решения: сюжет или приложение.')
    with save._lock, _lock:
        registry = _read()
        _recover_pending(registry)
        recipe = save.load_recipe(scenario) if scenario else None
        rules = normalize_rules(registry['rules'] if scope == 'application' else (recipe or {}).get('situations', []),
                                (recipe or {}).get('steps') if scope == 'scenario' else None, owner=scenario)
        existing = next((r for r in rules if r['id'] == id and (not package or r['package'] == package)), None)
        if existing is None:
            return {'deleted': True, 'id': id}
        if expected_revision and existing['revision'] != expected_revision:
            raise SituationConflict('Решение изменилось. Откройте его заново.')
        remaining = [r for r in rules if r['id'] != id]
        if scope == 'application':
            registry['rules'] = remaining
            _write(registry)
        else:
            _save_recipe(scenario, recipe, remaining)
        return {'deleted': True, 'id': id}
