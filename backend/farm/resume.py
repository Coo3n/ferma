"""Opt-in continuation of linear screen navigation. Never a business receipt.

Only wait/tap/wait recipes, exact generated code, no accounts or runtime inputs.
Observations do not use context resolvers, watchers, recovery or UI actions.
A tap has a durable claim before its SINGLE adb dispatch. Any uncertainty after
that claim consumes the action; neither a timeline nor an exception can reset it.
"""
from __future__ import annotations

import ast
import copy
from datetime import date
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time
import uuid
from xml.etree import ElementTree as ET

from . import accounts, adb, config
from .package_bundles import BundleStore
from .resume_store import ResumeError, ResumeStore, _digest, _encoded

_ID = re.compile(r'[0-9a-f]{12,32}\Z')
_PACKAGE = re.compile(r'[A-Za-z]\w*(?:\.[A-Za-z]\w*)+\Z', re.ASCII)
_KEYS = {'text': 'text', 'resourceId': 'resource-id', 'description': 'content-desc', 'packageName': 'package'}


def normalize_flag(value):
    if value != {'schema': 1, 'scope': 'screen'} or type(value.get('schema')) is not int:
        raise ResumeError('Продолжение: поддерживается только schema 1, scope screen.')
    return {'schema': 1, 'scope': 'screen'}


def selector(raw):
    try:
        call = ast.parse('dict(' + raw + ')', mode='eval').body
        if not isinstance(call, ast.Call) or call.args:
            raise ValueError()
        result = {}
        for kw in call.keywords:
            if kw.arg not in _KEYS or _KEYS[kw.arg] in result or not isinstance(kw.value, ast.Constant):
                raise ValueError()
            value = kw.value.value
            if not isinstance(value, str) or not value.strip() or len(value) > 512:
                raise ValueError()
            result[_KEYS[kw.arg]] = value
        if not _PACKAGE.fullmatch(result.get('package', '')) or len(result) < 2:
            raise ValueError()
        return result
    except (SyntaxError, ValueError, TypeError):
        raise ResumeError('Контрольный экран: нужен точный text/resourceId/description и packageName.') from None


def contract(recipe):
    meta = recipe.get('meta') or {}
    normalize_flag(meta.get('resume'))
    if meta.get('watch_popups', True) or meta.get('human', True) or recipe.get('params'):
        raise ResumeError('Продолжение требует отключённых обработчиков окон и очеловечивания, без параметров.')
    steps = recipe.get('steps') or []
    if len(steps) < 3 or len(steps) % 2 != 1 or len(steps) > 201:
        raise ResumeError('Продолжение поддерживает цепочку: ждать экран → нажатие → ждать результат.')
    checkpoints, actions = [], []
    for i, step in enumerate(steps):
        if any(step.get(k) for k in ('optional', 'retries', 'param')):
            raise ResumeError('Продолжение несовместимо с пропусками, повторами и параметрами.')
        args = step.get('args') or {}
        if i % 2 == 0:
            if (step.get('kind') != 'wait' or args.get('on_fail', 'fail') != 'fail'
                    or len(step.get('any') or []) != 1):
                raise ResumeError('Каждому нажатию нужны точные экраны до и после (шаг «Ждать»).')
            checkpoints.append(selector(step['any'][0]))
        else:
            if step.get('kind') != 'tap' or set(args) != {'x', 'y'}:
                raise ResumeError('Первый режим продолжения поддерживает только одиночные нажатия tap.')
            if any(type(args[k]) not in (int, float) or not math.isfinite(args[k]) or args[k] < 0 for k in args):
                raise ResumeError('Некорректные координаты нажатия.')
            actions.append({'step_index': i, 'x': args['x'], 'y': args['y'],
                            'timeout': min(30, max(0, float((steps[i + 1].get('args') or {}).get('timeout', 20))))})
    if len({s['package'] for s in checkpoints}) != 1:
        raise ResumeError('Продолжение поддерживает одно приложение.')
    return {'scope': 'screen', 'package': checkpoints[0]['package'],
            'checkpoints': checkpoints, 'actions': actions}


def matches(xml, target):
    try:
        tree = ET.fromstring(xml)
        found = [n for n in tree.iter('node') if all(n.get(k) == v for k, v in target.items())
                 and n.get('visible-to-user', 'true') == 'true'
                 and re.fullmatch(r'\[\d+,\d+\]\[\d+,\d+\]', n.get('bounds', ''))]
        if len(found) != 1:
            return False
        x1, y1, x2, y2 = map(int, re.findall(r'\d+', found[0].get('bounds')))
        return x2 > x1 and y2 > y1
    except (ET.ParseError, TypeError):
        return False


def default_display_rotation(display_dump):
    """Current DisplayManager viewport only, never input history or snapshots.

    New Android releases omit SurfaceOrientation from dumpsys input. Their
    DisplayManager mViewports record names the valid active default display.
    No guessed orientation from arbitrary orientation=0 occurrences is allowed.
    """
    lines = re.findall(r'^\s*mViewports=\[(.*)\]\s*$', display_dump, re.MULTILINE)
    if len(lines) != 1:
        raise ResumeError('Ориентация основного экрана не определена однозначно.')
    raw = lines[0]
    entries = re.findall(r'DisplayViewport\{([^{}]*)\}', raw)
    remainder = re.sub(r'DisplayViewport\{[^{}]*\}', '', raw)
    if not entries or remainder.strip(' ,'):
        raise ResumeError('Формат viewport основного экрана не поддерживается.')
    defaults = []
    for entry in entries:
        fields = {}
        for key in ('displayId', 'type', 'valid', 'isActive', 'orientation'):
            values = re.findall(r'(?:^|,\s*)' + key + r'=([^,]+)(?=,|$)', entry)
            if len(values) != 1:
                raise ResumeError('Viewport неоднозначен или повреждён.')
            fields[key] = values[0].strip()
        if fields['displayId'] == '0':
            defaults.append(fields)
    expected = {'displayId': '0', 'type': 'INTERNAL', 'valid': 'true',
                'isActive': 'true', 'orientation': '0'}
    if defaults != [expected]:
        raise ResumeError('Для продолжения нужен единственный активный основной экран без поворота.')
    return 0


def _observe_environment(serial, package):
    """Read-only package/activity/version/default-display identity."""
    activity = adb.shell(serial, ['dumpsys', 'activity', 'activities'], timeout=10)
    foreground = re.findall(r'(?:topResumedActivity|mResumedActivity)\s*[:=][^\n]*?\s([\w.]+/[\w.$]+)', activity)
    if len(set(foreground)) != 1 or foreground[0].split('/')[0] != package:
        raise ResumeError('Не подтверждено активное приложение/окно.')
    version = adb.shell(serial, ['dumpsys', 'package', package], timeout=10)
    codes = set(re.findall(r'\bversionCode=(\d+)\b', version))
    if len(codes) != 1:
        raise ResumeError('Версия приложения не определена однозначно.')
    size = adb.screen_size(serial)
    rotation = adb.shell(serial, ['dumpsys', 'input'], timeout=10)
    rotations = re.findall(r'^\s*SurfaceOrientation:\s*([^\s]+)\s*$', rotation, re.MULTILINE)
    if not rotations:
        if 'SurfaceOrientation' in rotation:
            raise ResumeError('Формат ориентации экрана не поддерживается.')
        # Do not use the historical inactive Viewport entries in InputReader.
        default_display_rotation(adb.shell(serial, ['dumpsys', 'display'], timeout=10))
        rotations = ['0']
    if not size or rotations != ['0']:
        raise ResumeError('Для продолжения нужен подтверждённый вертикальный экран.')
    return {'package': package, 'activity': foreground[0], 'version': next(iter(codes)),
            'width': size[0], 'height': size[1], 'rotation': 0}


def observe(serial, package):
    """Fresh active-root observation from an existing server; no CLI/recovery."""
    from .resume_observation import read_hierarchy
    before = _observe_environment(serial, package)
    xml = read_hierarchy(serial)
    after = _observe_environment(serial, package)
    if before != after:
        raise ResumeError('Окружение приложения изменилось во время чтения экрана.')
    return after, xml


def _verify_code(sc, recipe):
    from .recorder.codegen import render
    raw = Path(sc.path).read_text('utf-8')
    stamp = re.search(r'(\d{2})\.(\d{2})\.(\d{4})', raw[:200])
    if not stamp:
        raise ResumeError('Нет точного исходника конструктора.')
    day = date(int(stamp[3]), int(stamp[2]), int(stamp[1]))
    if raw != render(recipe['meta'], recipe.get('params') or {}, recipe['steps'], today=day):
        raise ResumeError('Код отличается от линейного рецепта: продолжение запрещено.')


class ResumeService:
    def __init__(self, root):
        self.root = Path(root)
        self.store = ResumeStore(self.root / 'ledger.sqlite3')
        self.bundles = BundleStore(self.root / 'bundles')

    def _path(self, job_id):
        if not isinstance(job_id, str) or not _ID.fullmatch(job_id):
            raise ResumeError('Некорректный идентификатор запуска.')
        return self.root / (job_id + '.json')

    def load(self, source_id):
        try:
            path = self._path(source_id)
            if path.is_symlink():
                raise ValueError()
            data = json.loads(path.read_text('utf-8'))
            identity = self.store.source(source_id)
            if identity['assets_digest'] != _digest(data):
                raise ValueError()
            if not self.bundles.available(source_id, data['bundle']):
                raise ValueError()
            return data, identity
        except (OSError, ValueError, KeyError, TypeError):
            raise ResumeError('Нет принятого снимка для продолжения, либо он повреждён.') from None

    def prepare(self, job):
        recipe = getattr(job._scenario, 'execution_recipe', None) or {}
        if not (recipe.get('meta') or {}).get('resume'):
            return
        cap = contract(recipe)
        if job.start_step or job.stop_step is not None or job.task_package_id or job.params or job.account_bindings:
            raise ResumeError('Продолжение недоступно для диапазона, пакета, параметров или привязанного аккаунта.')
        _verify_code(job._scenario, recipe)
        self._device_ready(job.serial)
        from .devices.registry import registry
        owner = 'resume-prepare-' + job.id
        if not registry.acquire(job.serial, owner):
            raise ResumeError('Телефон занят: подготовить продолжение сейчас нельзя.')
        try:
            env, xml = observe(job.serial, cap['package'])
            if not matches(xml, cap['checkpoints'][0]):
                raise ResumeError('Исходный контрольный экран не подтверждён.')
            data = {'serial': job.serial, 'scenario_key': job.scenario_key,
                    'scenario_name': job.scenario_name, 'device_name': job.device_name,
                    'params': copy.deepcopy(job.params), 'bindings': copy.deepcopy(job.account_bindings),
                    'speed': job.speed, 'contract': cap, 'environment': env,
                    'bundle': self.bundles.save(job.id, job._scenario)}
            raw = _encoded(data).encode()
            self.root.mkdir(parents=True, exist_ok=True)
            with self._path(job.id).open('xb') as out:
                out.write(raw)
                out.flush()
                os.fsync(out.fileno())
            fd = os.open(self.root, os.O_RDONLY)
            try: os.fsync(fd)
            finally: os.close(fd)
            self.store.register_source(job.id, {
                'serial': job.serial, 'execution_revision': job._scenario.execution_revision,
                'bundle_revision': job._scenario.execution_bundle_revision,
                'params_digest': _digest(job.params), 'bindings_digest': _digest(job.account_bindings),
                'assets_digest': _digest(data), 'step_count': len(cap['actions'])})
            job._resume_source = job.id
            job._resume_service = self
        finally:
            registry.release(job.serial, owner)

    def _observation(self, env, xml, target):
        # Private durable evidence, independent of the optimistic UI timeline.
        evidence = _encoded({'observed_at': time.time(), 'environment': env,
                             'selector': target, 'xml': xml}).encode()
        digest = hashlib.sha256(evidence).hexdigest()
        directory = self.root / 'observations'
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = directory / (digest + '.json')
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, 'wb') as out:
            out.write(evidence)
            out.flush()
            os.fsync(out.fileno())
        fd = os.open(directory, os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)
        return 'observations/' + digest + '.json'

    @staticmethod
    def _device_ready(serial):
        from .devices.registry import registry
        dev = registry.get(serial)
        if dev is None or not dev.online or not dev.enabled or dev.rest:
            raise ResumeError('Телефон недоступен, отключён оператором или отдыхает.')
        if reason := getattr(dev, 'start_block_reason', ''):
            raise ResumeError(reason)

    def _check(self, data, index):
        self._device_ready(data['serial'])
        current = accounts.snapshot_bindings([data['serial']]).get(data['serial'])
        if current != data['bindings']:
            raise ResumeError('Привязки аккаунтов изменились после принятия запуска.')
        env, xml = observe(data['serial'], data['contract']['package'])
        if env != data['environment']:
            raise ResumeError('Приложение, активность, версия или размер экрана изменились.')
        if not matches(xml, data['contract']['checkpoints'][index]):
            raise ResumeError('Контрольный экран отсутствует или неоднозначен.')
        return self._observation(env, xml, data['contract']['checkpoints'][index])

    def preview(self, source_id):
        base = {'source_job_id': source_id, 'scope': 'screen', 'eligible': False}
        try:
            data, identity = self.load(source_id)
            cp = self.store.checkpoint(source_id)
            if cp is None:
                raise ResumeError('Нет доказанного сбоя до отправки действия; неизвестный эффект повторять нельзя.')
            if cp['consumed']:
                raise ResumeError('Продолжение уже принято; повторная отправка запрещена.')
            self._device_ready(data['serial'])
            from .devices.registry import registry
            owner = 'resume-preview-' + uuid.uuid4().hex
            if not registry.acquire(data['serial'], owner):
                raise ResumeError('Телефон занят: проверку состояния нужно повторить после освобождения.')
            try: self._check(data, cp['boundary'])
            finally: registry.release(data['serial'], owner)
            index = data['contract']['actions'][cp['boundary']]['step_index']
            return {**base, 'eligible': True, 'reason': '', 'preview_revision': cp['id'],
                    'boundary': index, 'skipped_steps': [{'index': n, 'label': 'Нажатие' if n % 2 else 'Проверка экрана'} for n in range(index)],
                    'remaining_steps': [{'index': n, 'label': 'Нажатие' if n % 2 else 'Проверка экрана'} for n in range(index, len(data['contract']['actions']) * 2 + 1)],
                    'serial': data['serial'], 'device_name': data['device_name']}
        except Exception as exc:
            return {**base, 'reason': str(exc)}

    def accept(self, runner, source_id, payload):
        if not isinstance(payload, dict) or set(payload) != {'preview_revision', 'command_id'}:
            raise ResumeError('Требуются только preview_revision и command_id.')
        data, identity = self.load(source_id)
        cp = self.store.checkpoint(source_id)
        if not cp or payload['preview_revision'] != cp['id']:
            raise ResumeError('Проверка устарела или относится к другому запуску.')
        # Durable claim is deliberately before restore/enqueue. Any crash/error
        # consumes it; a repeated command returns the receipt without enqueue.
        if self.store.command_receipt(payload['command_id']) is None:
            self._device_ready(data['serial'])
        receipt, fresh = self.store.claim(cp['id'], payload['command_id'], identity)
        result = {**receipt, 'job_id': receipt['attempt_id'], 'scope': 'screen',
                  'boundary': data['contract']['actions'][receipt['boundary']]['step_index']}
        if not fresh:
            return {**result, 'attempt': self.store.attempt(receipt['attempt_id'])}
        from .devices.runner import Job
        sc = None
        try:
            sc = self.bundles.restore(source_id, data['bundle'])
            job = Job(id=receipt['attempt_id'], scenario_key=data['scenario_key'],
                      scenario_name=data['scenario_name'], serial=data['serial'], device_name=data['device_name'],
                      params=copy.deepcopy(data['params']), account_bindings=copy.deepcopy(data['bindings']),
                      account_platforms=[], speed=data['speed'], _scenario=sc)
            job._resume_source, job._resume_service = source_id, self
            job._resume_attempt, job._resume_boundary = receipt['attempt_id'], receipt['boundary']
            runner.submit_resume_rows([job], lambda: self.store.fail_claimed(job.id, 'queue-unavailable'))
        except Exception:
            try:
                self.store.fail_claimed(receipt['attempt_id'], 'delivery-failed')
            finally:
                if sc is not None:
                    sc.execution_scenarios.release()
            raise
        return {**result, 'attempt': self.store.attempt(receipt['attempt_id'])}

    def accept_batch(self, runner, payload):
        """Internal batch handoff. No public route until the recovery contract is proven."""
        if not isinstance(payload, dict) or set(payload) != {'items', 'command_id'}:
            raise ResumeError('Требуются только items и command_id.')
        items = payload['items']
        if not isinstance(items, list) or not 1 <= len(items) <= 100:
            raise ResumeError('Нужна непустая группа запусков (не более 100).')
        if any(not isinstance(item, dict) or set(item) != {'source_job_id', 'preview_revision'}
               for item in items):
            raise ResumeError('Некорректный элемент группы продолжения.')
        command_id = payload['command_id']
        prior = self.store.command_receipt(command_id)
        if prior is not None:
            if (not isinstance(prior, list) or
                    [(r['source_job_id'], r['checkpoint_id']) for r in prior] !=
                    [(item['source_job_id'], item['preview_revision']) for item in items]):
                raise ResumeError('Команда уже использована для другого запроса.')
            return {'items': [{**receipt, 'attempt': self.store.attempt(receipt['attempt_id'])}
                              for receipt in prior]}
        prepared = []
        for item in items:
            source_id = item['source_job_id']
            data, identity = self.load(source_id)
            checkpoint = self.store.checkpoint(source_id)
            if checkpoint is None or checkpoint['id'] != item['preview_revision']:
                raise ResumeError('Проверка устарела или относится к другому запуску.')
            prepared.append((source_id, data, identity, checkpoint))
        if len({source_id for source_id, _, _, _ in prepared}) != len(prepared):
            raise ResumeError('Исходный запуск повторяется в группе.')
        if len({data['serial'] for _, data, _, _ in prepared}) != len(prepared):
            raise ResumeError('Один телефон нельзя продолжать по нескольким исходным запускам в одной группе.')
        scenarios = []
        receipts = None
        fresh = False
        try:
            for source_id, data, _, _ in prepared:
                self._device_ready(data['serial'])
                scenarios.append(self.bundles.restore(source_id, data['bundle']))
            receipts, fresh = self.store.claim_many([
                {'checkpoint_id': cp['id'], 'identity': identity}
                for _, _, identity, cp in prepared], command_id)
            if not fresh:
                return {'items': [{**receipt, 'attempt': self.store.attempt(receipt['attempt_id'])}
                                  for receipt in receipts]}
            from .devices.runner import Job
            jobs = []
            for receipt, (source_id, data, _, _), sc in zip(receipts, prepared, scenarios):
                job = Job(id=receipt['attempt_id'], scenario_key=data['scenario_key'],
                          scenario_name=data['scenario_name'], serial=data['serial'],
                          device_name=data['device_name'], params=copy.deepcopy(data['params']),
                          account_bindings=copy.deepcopy(data['bindings']), account_platforms=[],
                          speed=data['speed'], _scenario=sc)
                job._resume_source, job._resume_service = source_id, self
                job._resume_attempt, job._resume_boundary = receipt['attempt_id'], receipt['boundary']
                jobs.append(job)
            response = {'items': [{**receipt, 'attempt': self.store.attempt(receipt['attempt_id'])}
                                  for receipt in receipts]}
            runner.submit_resume_rows(jobs, lambda: [self.store.fail_claimed(job.id, 'queue-unavailable')
                                                      for job in jobs])
            scenarios = []  # Jobs own their scenarios after full enqueue.
            return response
        except Exception:
            if fresh:
                for receipt in receipts:
                    self.store.fail_claimed(receipt['attempt_id'], 'batch-delivery-failed')
            raise
        finally:
            for sc in scenarios:
                sc.execution_scenarios.release()

    def recover_delivery(self, runner):
        """At exclusive startup, deliver only batch claims never begun by workers."""
        from .devices.runner import Job
        pending = self.store.recover_delivery()
        jobs = []
        for receipt in pending:
            source_id = receipt['source_job_id']
            if runner.get(receipt['attempt_id']) is not None:
                continue
            sc = None
            try:
                data, _ = self.load(source_id)
                checkpoint = self.store.checkpoint(source_id)
                if (checkpoint is None or checkpoint['id'] != receipt['checkpoint_id']
                        or checkpoint['boundary'] != receipt['boundary']):
                    raise ResumeError('Checkpoint изменился после принятия группы.')
                sc = self.bundles.restore(source_id, data['bundle'])
                job = Job(id=receipt['attempt_id'], scenario_key=data['scenario_key'],
                          scenario_name=data['scenario_name'], serial=data['serial'],
                          device_name=data['device_name'], params=copy.deepcopy(data['params']),
                          account_bindings=copy.deepcopy(data['bindings']), account_platforms=[],
                          speed=data['speed'], _scenario=sc)
                job._resume_source, job._resume_service = source_id, self
                job._resume_attempt, job._resume_boundary = receipt['attempt_id'], receipt['boundary']
                jobs.append(job)
            except Exception:
                if sc is not None:
                    sc.execution_scenarios.release()
                self.store.fail_claimed(receipt['attempt_id'], 'archive-unavailable-at-startup')
        if not jobs:
            return []
        try:
            runner.submit_resume_rows(jobs, lambda: [self.store.fail_claimed(job.id, 'queue-unavailable-at-startup')
                                                      for job in jobs], _recovering=True)
        except Exception:
            for job in jobs:
                self.store.fail_claimed(job.id, 'queue-unavailable-at-startup')
                job._scenario.execution_scenarios.release()
            raise
        return [job.id for job in jobs]

    def execute(self, job, mark):
        from .context import Cancelled
        source_id = job._resume_source
        attempt = job._resume_attempt
        if attempt and not self.store.begin_attempt(attempt):
            if job._cancel.is_set():
                raise Cancelled('Отменено до отправки действия.')
            raise ResumeError('Попытка уже запущена или её состояние неизвестно.')
        dispatched = False
        try:
            data, identity = self.load(source_id)
            # Worker verifies the actual archived bytes again under device ownership.
            restored = self.bundles.restore(source_id, data['bundle'])
            try:
                _verify_code(restored, restored.execution_recipe)
                if contract(restored.execution_recipe) != data['contract']:
                    raise ResumeError('Сохранённый контракт изменился.')
            finally:
                restored.execution_scenarios.release()
            if (job.serial != data['serial'] or job.params != data['params'] or job.speed != data['speed']
                    or job.account_bindings != data['bindings']):
                raise ResumeError('Принятый контекст задачи изменился.')
            cap = data['contract']
            for i in range(job._resume_boundary, len(cap['actions'])):
                action = cap['actions'][i]
                mark(action['step_index'] - 1)
                if job._cancel.is_set():
                    raise Cancelled('Отменено до отправки действия.')
                try:
                    evidence = self._check(data, i)
                except Exception:
                    if not attempt:
                        self.store.record_action(source_id, i, 'not_dispatched', 'pre-dispatch-check-failed')
                        self.store.save_checkpoint(source_id, i, _digest([data['environment'], cap['checkpoints'][i]]))
                    raise
                mark(action['step_index'])
                if job._cancel.is_set():
                    raise Cancelled('Отменено до отправки действия.')
                if not attempt:
                    self.store.record_action(source_id, i, 'dispatch_claimed', evidence)
                dispatched = True
                x, y = action['x'], action['y']
                if isinstance(x, float) and isinstance(y, float) and 0 <= x <= 1 and 0 <= y <= 1:
                    x, y = round(x * data['environment']['width']), round(y * data['environment']['height'])
                if not (0 <= int(x) < data['environment']['width'] and 0 <= int(y) < data['environment']['height']):
                    raise ResumeError('Нажатие за пределами подтверждённого экрана.')
                if job._cancel.is_set():
                    raise Cancelled('Отменено после резервирования действия; повтор заблокирован.')
                # No u2 fallback/retry: timeout is an unknown effect.
                adb.shell(job.serial, ['input', 'tap', str(int(x)), str(int(y))], timeout=10)
                deadline = time.monotonic() + action['timeout']
                while True:
                    try:
                        evidence = self._check(data, i + 1)
                        break
                    except Exception:
                        if time.monotonic() >= deadline or job._cancel.is_set():
                            raise
                        time.sleep(.2)
                if not attempt:
                    self.store.record_action(source_id, i, 'confirmed', evidence)
                dispatched = False
                mark(action['step_index'] + 1)
            if attempt:
                self.store.finish_attempt(attempt, 'confirmed', 'all-screen-postconditions-confirmed')
            job._resume_result = 'confirmed'
        except BaseException:
            if attempt:
                self.store.finish_attempt(attempt, 'unknown' if dispatched else 'failed', 'continuation-stopped')
            raise


service = ResumeService(Path(config.DATA_DIR) / 'resume')
