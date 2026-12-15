"""Server-owned demonstration sessions. Gesture delivery and publication are distinct receipts."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path

from . import config
from .situation_runtime import matches, _selector
from .situations import normalize_predicate, normalize_rules, save_rule


class TeachingConflict(ValueError):
    pass


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _inspect(serial):
    from .api.devices import inspect_screen
    from .control import current_app
    value = inspect_screen(serial)
    value['package'] = current_app(serial)
    value['app_version'] = _version(serial, value['package'])
    return value


def _version(serial, package):
    from .control.facts import app_version
    version = app_version(serial, package)
    if not version:
        raise ValueError('Не удалось узнать версию приложения. Проверьте подключение и повторите показ.')
    return str(version.get('name', '')) + ':' + str(version.get('code', ''))


def _perform(serial, payload, validate=None):
    from .api import screen
    from . import streaming
    screen._require_online(serial)
    handler = screen.ACTIONS.get(payload['type'])
    if handler is None:
        raise screen.ActionRejected('Такое действие недоступно при показе.')
    def deliver():
        if validate is not None:
            validate()
        return handler(serial, payload)
    result = screen._lane(serial).submit(deliver).result()
    streaming.note_action(serial)
    return result


class TeachingService:
    def __init__(self, root, runner, inspect_fn=None, action_fn=None, save_fn=None):
        self.root = Path(root)
        self.runner = runner
        self.inspect = inspect_fn or _inspect
        self.perform = action_fn or _perform
        self.save = save_fn or save_rule
        self._default_save = save_fn is None
        self.lock = threading.RLock()
        self.sessions = {}
        for path in self.root.glob('*.json') if self.root.exists() else []:
            value = json.loads(path.read_text('utf-8'))
            # A crash while a device command was in flight never permits replay.
            for receipt in value.get('receipts', []):
                if receipt['status'] in ('queued', 'running'):
                    receipt['status'] = 'unknown'
                    receipt['error'] = 'Сервер перезапущен до подтверждения действия. Проверьте экран.'
            if value.get('state') == 'capturing':
                value['state'] = 'capture_failed'
                value['error'] = 'Начальный снимок не подтверждён. Начните показ заново.'
            self.sessions[value['id']] = value
            self._write(value)

    def _write(self, session):
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=self.root, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                json.dump(session, stream, ensure_ascii=False, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
                os.replace(temporary, self.root / (session['id'] + '.json'))
            finally:
                temporary.unlink(missing_ok=True)

    def _get(self, identity):
        try:
            return self.sessions[identity]
        except KeyError:
            raise TeachingConflict('Сеанс показа не найден. Откройте остановленный запуск заново.') from None

    def _valid(self, session):
        if session['state'] not in ('capturing', 'open', 'saved'):
            raise TeachingConflict('Сеанс показа уже завершён или отменён.')
        with self.runner._lock:
            job = self.runner.jobs.get(session['job_id'])
            if (job is None or job.status != 'held' or job.held_at != session['held_at']
                    or job.serial != session['serial'] or job._decided.is_set()
                    or job._cancel.is_set()):
                raise TeachingConflict('Эта остановка уже завершена или изменилась. Действия не отправлены.')
            ctx = getattr(job, '_situation_context', None)
            if ctx is not None and (getattr(ctx, '_situation_owner', job.scenario_key) != session['scenario']
                    or getattr(ctx, '_situation_step_index', session['step_index']) != session['step_index']):
                raise TeachingConflict('Сюжет перешёл к другому шагу. Откройте новую остановку.')
            return job

    def _reserve_lease(self, session):
        with self.runner._lock:
            job = self._valid(session)
            if getattr(job, '_situation_lease', ''):
                raise TeachingConflict('Показ на этом телефоне уже принадлежит другому сеансу.')
            job._situation_lease = session['id']
            if getattr(job, '_situation_idle', None) is None:
                job._situation_idle = threading.Event()
            job._situation_idle.clear()

    def _mark_idle(self, session):
        with self.runner._lock:
            job = self.runner.jobs.get(session['job_id'])
            if job is None or getattr(job, '_situation_lease', '') != session['id']:
                return
            idle = getattr(job, '_situation_idle', None)
            if idle is not None:
                idle.set()
            if session['state'] in ('cancelled', 'capture_failed', 'continued'):
                job._situation_lease = ''

    @staticmethod
    def _command(payload):
        value = payload.get('command_id')
        if not isinstance(value, str) or not 1 <= len(value) <= 128:
            raise ValueError('Для действия нужен идентификатор запроса.')
        return value

    def get(self, identity):
        with self.lock:
            return copy.deepcopy(self._get(identity))

    def active(self, job_id, held_at):
        if type(held_at) not in (int, float) or not math.isfinite(held_at):
            raise ValueError('Нужно указать точную остановку запуска.')
        with self.lock:
            for session in self.sessions.values():
                if session['job_id'] != job_id or session['held_at'] != held_at:
                    continue
                try:
                    self._valid(session)
                except TeachingConflict:
                    continue
                return {key: copy.deepcopy(session[key]) for key in ('id', 'serial', 'job_id', 'held_at', 'state')}
        return None

    def locked(self, serial):
        with self.lock:
            for session in self.sessions.values():
                if session['serial'] != serial or session['state'] not in ('capturing', 'open', 'saved'):
                    continue
                try:
                    self._valid(session)
                    return True
                except TeachingConflict:
                    continue
            return False

    def begin(self, payload):
        command = self._command(payload)
        held_at = payload.get('held_at')
        if type(held_at) not in (int, float) or not math.isfinite(held_at):
            raise ValueError('Нужно указать точную остановку запуска.')
        with self.lock:
            for old in self.sessions.values():
                if old.get('begin_command') == command:
                    if old['job_id'] != payload.get('job_id') or old['held_at'] != held_at:
                        raise TeachingConflict('Запрос показа уже использован для другой остановки.')
                    if old['state'] == 'capturing':
                        raise TeachingConflict('Снимаем исходный экран. Подождите и откройте показ снова.')
                    if old['state'] == 'capture_failed':
                        continue  # No gesture occurred; a new ordered capture is safe.
                    return copy.deepcopy(old)
            job = self.runner.jobs.get(payload.get('job_id'))
            if job is None:
                raise TeachingConflict('Запуск не найден.')
            ctx = getattr(job, '_situation_context', None)
            leaf = getattr(ctx, '_situation_leaf', None) or job._scenario
            recipe = getattr(leaf, 'execution_recipe', None) or {}
            owner = getattr(ctx, '_situation_owner', '') or job.scenario_key
            index = getattr(ctx, '_situation_step_index', getattr(job, 'step_index', -1))
            item = (recipe.get('steps') or [])[index] if 0 <= index < len(recipe.get('steps') or []) else {}
            trigger = 'branch_unknown' if job.held_kind == 'branch_unknown' else 'screen_obstacle' if job.held_kind == 'lost' else 'step_missing'
            session = {'id': uuid.uuid4().hex, 'begin_command': command,
                       'job_id': job.id, 'held_at': held_at, 'serial': job.serial,
                       'scenario': owner, 'step_index': index,
                       'step_uid': getattr(ctx, '_situation_step_uid', '') or item.get('uid', ''),
                       'trigger': trigger, 'state': 'capturing', 'actions': [], 'receipts': [],
                       'commands': {}, 'source_revision': getattr(leaf, 'sha256', ''),
                       'source_kind': item.get('kind', ''), 'source_miss': getattr(job, '_situation_hold_miss', ''),
                       'created_at': time.time(), 'rule': None}
            self._valid(session)
            if self.locked(job.serial):
                raise TeachingConflict('На этом телефоне уже открыт показ. Вернитесь к нему или отмените его.')
            self._reserve_lease(session)
            self.sessions[session['id']] = session
            try:
                self._write(session)  # Reserve the lease before queueing the initial capture.
            except BaseException:
                session['state'] = 'capture_failed'
                self._mark_idle(session)
                raise
        try:
            from .api.screen import _lane
            def capture():
                self._valid(session)
                before = self.inspect(job.serial)
                self._valid(session)
                return before
            before = _lane(job.serial).submit(capture).result()
            package = getattr(ctx, '_situation_app', '') or before.get('package')
            if not package:
                package = next((n.get('package') for n in before.get('nodes', []) if n.get('package')
                                and not n['package'].startswith('com.android.systemui')), '')
            version = before.get('app_version', '')
            if self.inspect is _inspect and package != before.get('package'):
                version = _version(job.serial, package)
            with self.lock:
                self._valid(session)
                if session['state'] != 'capturing':
                    raise TeachingConflict('Показ отменён до получения снимка.')
                session.update(package=package, before=before, app_version=version, state='open')
                session['before']['origin_package'] = package
                self._write(session)
                return copy.deepcopy(session)
        except Exception as error:
            with self.lock:
                if session['state'] == 'capturing':
                    session.update(state='capture_failed', error='Не удалось подтвердить исходный экран. Начните показ заново.')
                    self._write(session)
            if isinstance(error, (TeachingConflict, ValueError)):
                raise
            raise TeachingConflict('Не удалось снять исходный экран. Проверьте телефон и начните показ заново.') from error
        finally:
            self._mark_idle(session)

    def action(self, identity, payload):
        command = self._command(payload)
        action = copy.deepcopy(payload.get('action') or {})
        action['type'] = action.pop('kind', action.get('type'))
        if action['type'] == 'type':
            action['type'] = 'text'
        if action['type'] not in ('tap', 'double_tap', 'long_tap', 'swipe', 'key', 'text'):
            raise ValueError('При показе доступны нажатия, прокрутка, клавиши и ввод.')
        fingerprint = _fingerprint(action)
        with self.lock:
            session = self._get(identity)
            previous = next((r for r in session['receipts'] if r['command_id'] == command), None)
            if previous:
                if previous['fingerprint'] != fingerprint:
                    raise TeachingConflict('Этот запрос действия уже использован.')
                return copy.deepcopy(previous)
            self._valid(session)
            if session['state'] != 'open':
                raise TeachingConflict('Показ уже завершён. Начните новый для изменения действий.')
            if any(r['status'] != 'completed' for r in session['receipts']):
                raise TeachingConflict('Предыдущее действие не подтверждено. Проверьте экран телефона.')
            receipt = {'command_id': command, 'session_id': identity, 'status': 'running',
                       'action': action, 'fingerprint': fingerprint, 'at': time.time()}
            session['receipts'].append(receipt)
            with self.runner._lock:
                self._valid(session)._situation_idle.clear()
            try:
                self._write(session)  # Durable barrier before any device command.
            except BaseException:
                self._mark_idle(session)
                raise
            serial = session['serial']
        try:
            def deliver(payload):
                if self.perform is _perform:
                    return self.perform(serial, payload, validate=lambda: self._valid(session))
                self._valid(session)
                return self.perform(serial, payload)
            if action['type'] == 'double_tap':
                deliver(dict(action, type='tap'))
                deliver(dict(action, type='tap'))
            else:
                deliver(action)
            status, error = 'completed', ''
        except Exception as failure:
            from .api.screen import ActionRejected
            status = 'failed' if isinstance(failure, (ActionRejected, TeachingConflict, ValueError, KeyError)) else 'unknown'
            error = 'Действие не подтверждено. Проверьте экран перед продолжением.'
        finally:
            self._mark_idle(session)
        with self.lock:
            receipt.update(status=status, error=error, finished_at=time.time())
            if status == 'completed':
                session['actions'].append(copy.deepcopy(action))
            self._write(session)
            return copy.deepcopy(receipt)

    def _published_uid(self, session, scope):
        if scope == 'application':
            return ''
        if not self._default_save:
            return session['step_uid']
        from .recorder import save, steps
        with save._lock:
            recipe = save.load_recipe(session['scenario'])
            if not recipe or recipe.get('code_sha256') != session['source_revision']:
                raise TeachingConflict('Сюжет изменился после остановки. Откройте актуальную версию.')
            if session['step_uid']:
                if session['step_uid'] not in {step.get('uid') for step in recipe.get('steps', [])}:
                    raise TeachingConflict('Шаг сюжета изменился. Откройте актуальную версию.')
                return session['step_uid']
            assigned = steps.normalize_steps(recipe['steps'], assign_uids=True)
            save.save(session['scenario'], recipe['meta'], recipe.get('params', {}), assigned,
                      overwrite=True, assets=save.load_assets(session['scenario']),
                      screen_width=recipe.get('screen_width'), situations=recipe.get('situations', []))
            session['step_uid'] = assigned[session['step_index']]['uid']
            return session['step_uid']

    def finish(self, identity, payload):
        command = self._command(payload)
        fingerprint = _fingerprint(payload)
        with self.lock:
            session = self._get(identity)
            old = session['commands'].get(command)
            if old:
                if old['fingerprint'] != fingerprint:
                    raise TeachingConflict('Запрос сохранения уже использован для другого решения.')
                result = copy.deepcopy(old['result'])
                result['session'] = copy.deepcopy(session)
                return result
            self._valid(session)
            if session['state'] != 'open' or not session['receipts'] or any(r['status'] != 'completed' for r in session['receipts']):
                raise TeachingConflict('Показ ещё не завершён: дождитесь подтверждения всех действий.')
            package = session['package']
            expected = normalize_predicate(payload.get('expected'), package=package)
            current = self.inspect(session['serial'])
            if not matches(expected, current):
                raise TeachingConflict('Ожидаемый результат пока не подтверждён. Уточните результат или дополните показ.')
            when = normalize_predicate(payload.get('when'))
            if not matches(when, session['before']):
                raise TeachingConflict('Условие не узнаёт исходную ситуацию. Выберите признак на начальном экране.')
            scope = payload.get('scope', 'scenario')
            from .recorder import save as recipe_save
            with recipe_save._lock:
                uid = self._published_uid(session, scope)
                rule = {'id': uuid.uuid5(uuid.NAMESPACE_URL, 'teaching:' + identity).hex,
                        'name': payload.get('name'), 'scope': scope, 'scenario': session['scenario'],
                        'trigger': session['trigger'], 'step_uid': uid,
                        'package': package, 'app_version': session.get('app_version', ''),
                        'when': when, 'expected': expected, 'steps': payload.get('steps'),
                        'bindings': payload.get('bindings', {}), 'enabled': True, 'max_attempts': 3,
                        'assets': payload.get('assets', {}), 'screen_width': payload.get('screen_width')}
                self._valid(session)
                result = self.save(rule, scenario=session['scenario'], command_id='teaching:' + identity)
            session.update(state='saved', rule=result['rule'], expected=expected)
            receipt = {'saved': True, 'rule': result['rule'], 'continued': False, 'session': None}
            session['commands'][command] = {'fingerprint': fingerprint, 'result': {k:v for k,v in receipt.items() if k != 'session'}}
            self._write(session)
            receipt['session'] = copy.deepcopy(session)
            return receipt

    def _original_available(self, session, current):
        if session['trigger'] in ('branch_unknown', 'screen_obstacle'):
            return True
        if session['source_kind'] in ('wait', 'wait_gone', 'expect'):
            return True
        try:
            target = json.loads(session['source_miss'])
        except (ValueError, TypeError):
            return False
        nodes = current.get('nodes') or []
        return any(_selector(selector, nodes) for selector in target.get('sel') or []) \
            or any(_selector({'text': text}, nodes) for text in target.get('text') or [])

    def continue_(self, identity, payload):
        command = self._command(payload)
        with self.lock:
            session = self._get(identity)
            old = session['commands'].get(command)
            if old:
                return copy.deepcopy(old['result'])
            self._valid(session)
            if session['state'] != 'saved':
                raise TeachingConflict('Сначала завершите показ и сохраните решение.')
            current = self.inspect(session['serial'])
            if not matches(session['expected'], current):
                raise TeachingConflict('Экран изменился после показа. Решение сохранено; проверьте результат перед продолжением.')
            if not self._original_available(session, current):
                raise TeachingConflict('Исходная цель больше не видна. Решение сохранено, но повторять шаг с неизвестным результатом нельзя.')
            self._valid(session)
            continued = self.runner.teaching_continue(session['job_id'], session['held_at'],
                handled_branch=session['trigger'] == 'branch_unknown', teaching_token=session['id'])
            if not continued:
                raise TeachingConflict('Решение сохранено, но эта остановка уже изменилась.')
            session['state'] = 'continued'
            self._mark_idle(session)
            receipt = {'continued': True, 'session_id': identity}
            session['commands'][command] = {'fingerprint': _fingerprint(payload), 'result': receipt}
            self._write(session)
            return copy.deepcopy(receipt)

    def cancel(self, identity, payload):
        self._command(payload)
        with self.lock:
            session = self._get(identity)
            if session['state'] == 'continued':
                raise TeachingConflict('Запуск уже продолжен.')
            session['state'] = 'cancelled'
            self._write(session)
            job = self.runner.jobs.get(session['job_id'])
            idle = getattr(job, '_situation_idle', None)
            if idle is None or idle.is_set():
                self._mark_idle(session)
            return copy.deepcopy(session)


_service = None
_service_lock = threading.Lock()


def get_service():
    global _service
    with _service_lock:
        if _service is None:
            from .devices.runner import runner
            _service = TeachingService(Path(config.DATA_DIR) / 'situations' / 'teaching', runner)
        return _service


def has_active_session(serial):
    return _service is not None and _service.locked(serial)
