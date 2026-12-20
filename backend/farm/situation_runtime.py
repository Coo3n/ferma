"""Bounded recovery using the accepted rules and the ordinary recorder compiler."""
from __future__ import annotations

import copy
import json
import re
import time
from collections import Counter
from pathlib import Path

from .context import TERMINAL_STEP_ERRORS, StepFailed, Finished
from .recorder import codegen


class SituationBlocked(StepFailed):
    failure_kind = 'situation_blocked'


class SituationRetry(Exception):
    """A human requested fresh branch recognition, not completion of that branch."""


def observe(ctx) -> dict:
    """One fresh hierarchy shared by every predicate, without taking a screenshot."""
    provider = getattr(ctx, 'situation_observe', None)
    if provider:
        return provider()
    ctx.check_cancel()
    package = ctx.current_app()
    width, height = ctx.size
    return _observation(package, width, height, ctx.dump_hierarchy(), getattr(ctx, '_situation_app', ''))


def _observation(package, width, height, xml, origin=''):
    from .ui import tree
    nodes = tree.parse(xml, width, height)
    if tree.modal_root(nodes) is not None:
        nodes = [n for n in nodes if n.modal_root is not None]
    return {'package': package, 'origin_package': origin or package,
            'width': width, 'height': height,
            'nodes': [{'text': n.text if not n.password else '', 'resourceId': n.resource_id,
                       'description': n.description if not n.password else '',
                       'className': n.cls, 'class': n.cls, 'package': n.package,
                       'clickable': n.clickable, 'enabled': n.enabled, 'password': n.password}
                      for n in nodes]}


def _selector(selector, nodes):
    matches_ = []
    for node in nodes:
        if node.get('password'):
            continue
        good = True
        for key, value in selector.items():
            if key == 'instance':
                continue
            base, operation = key, 'equal'
            for suffix in ('Contains', 'StartsWith', 'Matches'):
                if key.endswith(suffix):
                    base, operation = key[:-len(suffix)], suffix
                    break
            actual = node.get(base, node.get({'className': 'class', 'packageName': 'package'}.get(base, base)))
            if operation == 'equal':
                found = actual == value
            elif actual is None:
                found = False
            elif operation == 'Contains':
                found = str(value) in str(actual)
            elif operation == 'StartsWith':
                found = str(actual).startswith(str(value))
            else:
                found = bool(re.fullmatch(str(value), str(actual)))
            if not found:
                good = False
                break
        if good:
            matches_.append(node)
    instance = selector.get('instance')
    return bool(matches_) if instance is None else isinstance(instance, int) and 0 <= instance < len(matches_)


def matches(predicate, observation) -> bool:
    nodes = observation.get('nodes') or []
    if not nodes:
        return False
    package = predicate.get('package')
    if package and observation.get('package') != package:
        return False
    return any(group.get('all') and all(_selector(s, nodes) for s in group['all'])
               and not any(_selector(s, nodes) for s in group.get('none', []))
               for group in predicate.get('any', []))


SYSTEM_WINDOW_PACKAGES = frozenset(('android', 'com.android.permissioncontroller',
    'com.google.android.permissioncontroller', 'com.android.packageinstaller', 'com.google.android.packageinstaller'))


def in_application(rule, screen):
    foreground, owner = screen.get('package'), rule['package']
    if foreground == owner:
        return True
    # Last launch is only a hint, never permission to act in another app.
    # A system overlay additionally needs fresh underlying owner nodes.
    if foreground not in SYSTEM_WINDOW_PACKAGES:
        return False
    packages = {node.get('package') for node in screen.get('nodes') or []}
    return owner in packages and foreground in packages


def _version_label(expected, version):
    return (str(version.get('name', '')) + ':' + str(version.get('code', ''))
            if ':' in expected else version.get('name', ''))


def compare_window(rule, serial):
    """Read one tree without binding job callbacks, saving evidence or executing a solution."""
    from . import control
    from .control.facts import app_version
    package = control.current_app(serial)
    width, height = control.size(serial)
    screen = _observation(package, width, height, control.dump_hierarchy(serial))
    if not package or package != control.current_app(serial):
        raise ValueError('Приложение сменилось во время проверки. Откройте нужное окно и повторите.')
    nodes = screen['nodes']
    if not any(not n['password'] for n in nodes):
        raise ValueError('Телефон не показал элементы окна. Откройте нужное окно и повторите проверку.')
    predicate = rule['when']
    groups = []
    for group in predicate['any']:
        groups.append({key: [_selector(selector, nodes) for selector in group.get(key, [])]
                       for key in ('all', 'none')})
    owner_ok = in_application(rule, screen)
    version_ok = None
    if owner_ok and rule.get('app_version'):
        try:
            version = app_version(serial, rule['package'])
            if version:
                version_ok = _version_label(rule['app_version'], version) == rule['app_version']
        except Exception:
            pass  # The window can still be compared if package metadata is unavailable.
    # Never send arbitrary phone text, credentials, screenshots or the hierarchy.
    return {'recognized': owner_ok and matches(predicate, screen),
            'application_ok': owner_ok, 'window_ok': not predicate.get('package') or predicate['package'] == package,
            'version_ok': version_ok, 'groups': groups}


class SituationRuntime:
    def __init__(self, ctx):
        self.ctx = ctx
        self.active = False
        self.total = 0
        self.attempts = Counter()
        self.deadline = 0.0
        self.episode = None
        self.versions = {}

    def rules(self, event, step_uid=''):
        ctx = self.ctx
        owner = getattr(ctx, '_situation_owner', '') or getattr(ctx, 'scenario_key', '')
        catalog = getattr(ctx, '_execution_scenarios', None)
        source = getattr(catalog, 'situation_rules', {}).get(owner, [])
        return [r for r in source if r.get('enabled', True) and r.get('trigger') == event
                and (r.get('scope') == 'application' or r.get('scenario') in ('', owner))
                and (not r.get('step_uid') or r['step_uid'] == step_uid)]

    def _emit(self, rule, outcome, **extra):
        record = {'rule_id': rule.get('id'), 'revision': rule.get('revision'),
                  'scope': rule.get('scope'), 'package': rule.get('package'), 'scenario': getattr(self.ctx, '_situation_owner', ''),
                  'step_uid': getattr(self.ctx, '_situation_step_uid', ''), 'outcome': outcome,
                  'at': time.time(), **extra}
        self.ctx.log(f"ситуация «{rule.get('name') or rule.get('id')}»: {outcome}")
        callback = getattr(self.ctx, 'situation_note', None)
        if callback:
            callback(copy.deepcopy(record))
        path = getattr(self.ctx, 'artifacts_dir', None)
        if path:
            try:
                with (Path(path) / 'situations.jsonl').open('a', encoding='utf-8') as stream:
                    stream.write(json.dumps(record, ensure_ascii=False) + '\n')
            except OSError:
                self.ctx.log('не удалось сохранить историю ситуации')

    def _check(self):
        if self.deadline and time.monotonic() > self.deadline:
            raise SituationBlocked('Истёк лимит времени решения ситуации (60 секунд).')

    def _parameters(self, rule):
        params = {} if rule.get('scope') == 'application' else dict(self.ctx.params)
        for name, binding in rule.get('bindings', {}).items():
            if binding.get('source') == 'literal':
                params[name] = copy.deepcopy(binding.get('value'))
            elif binding.get('source') == 'account':
                account = self.ctx.account(binding.get('platform'))
                field = binding.get('field')
                if field not in account or account[field] in (None, ''):
                    raise SituationBlocked('Для решения не заполнено поле аккаунта.')
                params[name] = account[field]
            else:
                raise SituationBlocked('Неизвестный источник параметра решения.')
        return params

    def _check_calls(self, steps, seen=None):
        seen = seen or set()
        from .situations import SAFE_KINDS
        allowed = SAFE_KINDS | {'finish', 'branch'}
        for step in steps:
            if step.get('kind') not in allowed:
                raise SituationBlocked('В автоматическом решении есть административное действие.')
            account = step.get('args', {}).get('account')
            if account:
                field = step['args'].get('field', 'login')
                current = self.ctx.account(account)
                if current.get(field) in (None, ''):
                    raise SituationBlocked('Для решения не заполнено поле аккаунта.')
            keys = ([step.get('args', {}).get('scenario')] if step.get('kind') == 'call' else
                    [arm['run'] for arm in step.get('arms') or [] if arm.get('run')])
            for key in keys:
                if key in seen:
                    raise SituationBlocked('Решение рекурсивно вызывает сюжет.')
                catalog = getattr(self.ctx, '_execution_scenarios', None)
                sc = catalog.get(key) if catalog is not None else None
                if sc is None:
                    raise SituationBlocked('Вызываемый сюжет отсутствует в принятой версии.')
                recipe = getattr(sc, 'execution_recipe', None)
                if recipe is None:
                    try:
                        path = Path(sc.path).with_name(Path(sc.path).stem + '_assets') / 'recipe.json'
                        recipe = json.loads(path.read_text('utf-8'))
                    except (OSError, ValueError):
                        raise SituationBlocked('Для автоматического обхода нужен записанный сюжет.') from None
                self._check_calls(recipe.get('steps', []), seen | {key})

    def _execute(self, rule):
        ctx = self.ctx
        self._check_calls(rule['steps'])
        source = codegen.render({'name': rule.get('name') or 'Ситуация', 'watch_popups': False, 'human': False}, {}, rule['steps'])
        namespace = {}
        exec(compile(source, '<situation-rule>', 'exec'), namespace)
        old_params, old_check = ctx.params, ctx.check_cancel
        old_assets = getattr(ctx, 'scenario_assets', None)
        def guarded_check():
            old_check()
            self._check()
        try:
            ctx.params = self._parameters(rule)
            assets = getattr(getattr(ctx, '_execution_scenarios', None), 'situation_assets', {})
            ctx.scenario_assets = assets.get(rule.get('revision'), old_assets)
            ctx.check_cancel = guarded_check
            namespace['run'](ctx)
        except TERMINAL_STEP_ERRORS:
            raise
        except SituationBlocked:
            raise
        except Finished:
            pass  # Successful finish ends the body; the postcondition is still mandatory.
        except Exception as error:
            raise SituationBlocked('Не удалось выполнить сохранённое решение; требуется помощь.') from error
        finally:
            ctx.params = old_params
            ctx.check_cancel = old_check
            ctx.scenario_assets = old_assets

    def recover(self, event, step_uid='', check_original=None):
        if self.active:
            return False
        step_uid = step_uid or getattr(self.ctx, '_situation_step_uid', '')
        candidates = self.rules(event, step_uid)
        if not candidates:
            return False
        ctx = self.ctx
        ctx.check_cancel()
        episode = (getattr(ctx, '_situation_owner', '') or getattr(ctx, 'scenario_key', ''), step_uid,
                   getattr(ctx, '_situation_generation', 0), event)
        if episode != self.episode:
            self.episode = episode
            self.deadline = time.monotonic() + 60
            self.attempts.clear()
        self._check()
        screen = observe(ctx)
        possible = [r for r in candidates if in_application(r, screen) and matches(r['when'], screen)]
        local = [r for r in possible if r['scope'] == 'scenario']
        possible = local or possible
        if not possible:
            return False
        if len(possible) != 1:
            raise SituationBlocked('Подходят несколько решений ситуации. Выберите нужное вручную.')
        rule = possible[0]
        if rule.get('app_version'):
            package = rule['package']
            if package not in self.versions:
                from .control.facts import app_version
                try:
                    version = app_version(ctx.serial, package)
                except Exception as error:
                    raise SituationBlocked('Не удалось проверить версию приложения. Требуется помощь.') from error
                self.versions[package] = version or {}
            version = self.versions[package]
            actual_version = _version_label(rule['app_version'], version)
            if actual_version != rule['app_version']:
                raise SituationBlocked('Приложение обновилось. Проверьте совместимость решения.')
        identity = (rule['id'], rule.get('revision'))
        if self.total >= 10 or self.attempts[identity] >= min(3, rule.get('max_attempts', 3)):
            raise SituationBlocked('Достигнут лимит автоматических обходов; требуется помощь.')
        self.total += 1
        self.attempts[identity] += 1
        self.active = True
        self._emit(rule, 'started', attempt=self.attempts[identity])
        try:
            self._execute(rule)
            self._check()
            ctx.check_cancel()
            after = observe(ctx)
            if not matches(rule['expected'], after):
                self._emit(rule, 'result_failed')
                raise SituationBlocked('Ожидаемый результат обхода не подтверждён; требуется помощь.')
            self._emit(rule, 'verified')
            return True
        finally:
            self.active = False
