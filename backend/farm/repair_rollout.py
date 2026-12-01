"""Staged selector repair, conservative live compatibility and clean canary gate.

This service never executes jobs, taps, resumes holds, or edits accepted jobs.
A receipt opens the ordinary new-run flow; it is not proof of mass repair.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path
import threading
import time
import uuid

from . import config, execution, scenarios, repair_evidence
from .block_catalog import _full_clean
from .failure_clusters import _evidence
from .failure_replay import _json, _read, _parse, _selector, validate_id, MAX_XML, Unavailable, ReplayError
from .recorder import save, steps
from .ui import scope

_lock = threading.RLock()
MAX_CASES = 16
FRESH_SECONDS = 45


class RolloutError(ValueError):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _version(value):
    if (not isinstance(value, dict) or type(value.get('code')) is not int or value['code'] <= 0
            or not isinstance(value.get('name'), str)):
        raise Unavailable('Версия приложения неизвестна.')
    return {'name': value['name'], 'code': value['code']}


def _screen(xml, width, height, selector, package=None):
    if (not isinstance(xml, str) or len(xml.encode()) > MAX_XML
            or any(type(n) is not int or not 0 < n <= 16384 for n in (width, height))):
        raise Unavailable('Нет полного дерева и размера экрана.')
    nodes, raw = _parse(xml, width, height)
    matches = scope.find(nodes, selector)
    if len(matches) != 1:
        raise RolloutError('Цель не найдена или неоднозначна.')
    node = matches[0]
    element, hidden, known = raw[node.id]
    if package and node.package != package:
        raise RolloutError('Цель принадлежит другому приложению.')
    if (hidden or not known or node.area <= 0 or element.get('visible-to-user') != 'true'
            or element.get('enabled') != 'true'):
        raise RolloutError('Цель скрыта, недоступна или её видимость неизвестна.')
    return _digest([width, height, [dict(sorted(el.attrib.items())) for el, _, _ in raw]])


def read_live(serial):
    """Read twice: a changing app/tree/version cannot become a clean probe."""
    from . import control
    from .control import facts
    from .devices.runner import runner
    from .devices.registry import registry
    def busy():
        dev = registry.get(serial)
        if dev and (dev.busy_job or dev.busy_action):
            return True
        with runner._lock:
            return any(job.serial == serial and job.status in ('running', 'held', 'queued')
                       for job in runner.jobs.values())
    if busy():
        raise Unavailable('На устройстве есть активный запуск. Дождитесь его завершения.')
    started = time.time()
    package = control.current_app(serial)
    version = facts.app_version(serial, package) if package else None
    width, height = control.size(serial)
    xml = control.dump_hierarchy(serial)
    if (control.current_app(serial) != package or control.dump_hierarchy(serial) != xml
            or facts.app_version(serial, package) != version or busy()):
        raise Unavailable('Экран или приложение изменились во время проверки.')
    return dict(package=package, version=version, width=width, height=height, xml=xml, observed_at=started)


class Rollouts:
    def __init__(self, lookup, artifacts_root, live_reader=None):
        self.lookup = lookup
        self.root = Path(artifacts_root).resolve()
        self.live = live_reader or read_live

    def _path(self, identity):
        if not isinstance(identity, str) or len(identity) != 32 or any(c not in '0123456789abcdef' for c in identity):
            raise RolloutError('Недопустимый кандидат.', 400)
        return Path(config.DATA_DIR) / 'repair_rollouts' / (identity + '.json')

    def _write(self, data):
        path = self._path(data['id'])
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(data, ensure_ascii=False).encode()
        if len(raw) > 256 * 1024:
            raise RolloutError('Кандидат слишком большой.', 400)
        temporary = path.with_suffix('.tmp')
        try:
            with temporary.open('wb') as stream:
                stream.write(raw); stream.flush(); os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        return copy.deepcopy(data)

    def get(self, identity):
        path = self._path(identity)
        try:
            with path.open('rb') as stream: raw = stream.read(256 * 1024 + 1)
            data = json.loads(raw) if len(raw) <= 256 * 1024 else None
            if not isinstance(data, dict) or data.get('id') != identity or data.get('schema') != 1:
                raise ValueError()
            return data
        except FileNotFoundError:
            raise RolloutError('Кандидат не найден.', 404) from None
        except (OSError, ValueError):
            raise RolloutError('Данные кандидата недоступны. Создайте новый.') from None

    def _active(self, identity):
        c = self.get(identity)
        if c['state'] in ('cancelled', 'applied'):
            raise RolloutError('Этот кандидат уже закрыт.')
        return c

    def _job(self, job_id):
        validate_id(job_id)
        j = self.lookup(job_id)
        if not j: raise Unavailable('Исходный запуск больше недоступен.')
        return j

    def _source(self, c):
        sc = scenarios.get(c['scenario_key'])
        if (not sc or sc.error or save.execution_revision(Path(sc.path)) != c['source_revision']
                or execution.bundle_info(sc)['revision'] != c['source_bundle']):
            raise RolloutError('Исходный сценарий или его блоки изменились. Создайте нового кандидата.')
        return sc

    def _copy(self, c):
        info = c.get('copy')
        sc = scenarios.get(info['key']) if info else None
        if (not sc or sc.error or save.execution_revision(Path(sc.path)) != info['revision']
                or execution.bundle_info(sc)['revision'] != info['bundle']):
            raise RolloutError('Исправленная копия изменилась или ещё не создана. Нужна новая проба.')
        return sc

    def _saved(self, j, selector, context=None):
        family, evidence = _evidence(j, self.root)
        directory = self.root / j.id
        report = _json(directory, 'report.json')
        version = _version(report.get('app_version'))
        package = report['app_version'].get('package')
        if not isinstance(package, str) or not package:
            raise Unavailable('Пакет приложения не сохранён.')
        size = _json(directory, 'failure_size.json', 4096)
        signature = _screen(_read(directory, 'failure_hierarchy.xml', MAX_XML), size.get('width'), size.get('height'), selector, package)
        digest = (_digest(j.params) if context and not context['params_digest'].startswith('hmac-v1:')
                  else repair_evidence.params_digest(j.params))
        return family, evidence, dict(package=package, version=version, screen=signature, params_digest=digest)

    def create(self, representative, job_ids, selector):
        if (not isinstance(job_ids, list) or not 1 <= len(job_ids) <= MAX_CASES
                or any(not isinstance(jid, str) for jid in job_ids)
                or len(set(job_ids)) != len(job_ids) or representative not in job_ids):
            raise RolloutError('Выберите от 1 до 16 разных случаев с представителем.', 400)
        selector = copy.deepcopy(_selector(selector))
        with _lock:
            j = self._job(representative)
            family, evidence, context = self._saved(j, selector)
            recipe = j._scenario.execution_recipe
            kind = recipe['steps'][evidence['step_index']].get('kind')
            if kind not in ('click', 'wait', 'expect'):
                raise RolloutError('Для групповой правки поддерживаются нажатие и ожидание цели.', 400)
            c = dict(schema=1, id=uuid.uuid4().hex, state='candidate', created_at=time.time(),
                     representative=representative, scenario_key=j.scenario_key, scenario_name=j.scenario_name,
                     source_revision=evidence['execution_revision'], source_bundle=evidence['execution_bundle_revision'],
                     family=family, step_index=evidence['step_index'], selector=selector, context=context,
                     trial={'state': 'unverified'}, cases=[], copy=None, receipt=None)
            self._source(c)
            for job_id in job_ids:
                row = dict(job_id=job_id, serial='', name='', state='unknown', reason='Нужна свежая проверка на устройстве.')
                try:
                    other = self._job(job_id); row.update(serial=other.serial, name=other.device_name)
                    other_family, _, other_context = self._saved(other, selector)
                    if other_family != family or other_context != context:
                        row.update(state='rejected', reason='Другой сценарий, шаг, приложение, версия или экран.')
                except RolloutError as e: row.update(state='rejected', reason=str(e))
                except (Unavailable, ReplayError, ValueError) as e: row.update(reason=str(e))
                c['cases'].append(row)
            return self._write(c)

    def _probe(self, c, row):
        try:
            j = self._job(row['job_id'])
            family, _, context = self._saved(j, c['selector'], c['context'])
            if family != c['family'] or context != c['context']:
                raise RolloutError('Сохранённый контекст отличается от представителя.')
            live = self.live(j.serial)
            stamp = live.get('observed_at')
            if (type(stamp) not in (int, float) or not math.isfinite(stamp)
                    or not 0 <= time.time() - stamp <= FRESH_SECONDS):
                raise Unavailable('Проверка экрана устарела.')
            version = _version(live.get('version'))
            if live.get('package') != context['package'] or version != context['version']:
                raise RolloutError('На устройстве другое приложение или версия.')
            signature = _screen(live.get('xml'), live.get('width'), live.get('height'), c['selector'], context['package'])
            if signature != context['screen']:
                raise RolloutError('Экран изменился. Верните устройство в сохранённое состояние и проверьте заново.')
            row.update(state='compatible', reason='Свежий экран, приложение, версия и единственная цель совпадают.', checked_at=stamp)
        except RolloutError as e: row.update(state='rejected', reason=str(e), checked_at=None)
        except Exception as e: row.update(state='unknown', reason=str(e)[:300] or 'Устройство недоступно.', checked_at=None)
        return row

    def probe(self, identity, job_id):
        with _lock:
            c = self._active(identity)
            self._source(c)
            row = next((r for r in c['cases'] if r['job_id'] == job_id), None)
            if row is None: raise RolloutError('Случай не входит в кандидата.', 400)
            self._probe(c, row)
            return self._write(c)

    def stage(self, identity):
        with _lock:
            c = self._active(identity)
            self._source(c)
            if c['copy']:
                self._copy(c)
                return c
            row = next(r for r in c['cases'] if r['job_id'] == c['representative'])
            if self._probe(c, row)['state'] != 'compatible':
                self._write(c)
                raise RolloutError(row['reason'])
            with save._lock:
                recipe = save.load_recipe(c['scenario_key'])
                assets = save.load_assets(c['scenario_key'])
                if save.execution_revision(save.target_path(c['scenario_key'])) != c['source_revision']:
                    raise RolloutError('Исходный сценарий изменился.')
            item = copy.deepcopy(recipe['steps'][c['step_index']])
            args = ', '.join(k + '=' + repr(v) for k, v in sorted(c['selector'].items()))
            if item['kind'] == 'click':
                for key in ('texts', 'crop', 'image', 'point', 'within', 'near', 'point_rel'):
                    item.pop(key, None)
                item['selector'] = {'call': 'click', 'args': args, 'fallbacks': []}
            else: item['any'] = [args]
            recipe['steps'][c['step_index']] = steps.normalize_step(item)
            key = 'repair_' + c['id'][:20]
            meta = dict(recipe['meta'], name=recipe['meta'].get('name', c['scenario_name']) + ' · проверка исправления')
            path = save.save(key, meta, recipe['params'], recipe['steps'],
                             assets=assets, screen_width=recipe.get('screen_width'))
            self._source(c)
            sc = scenarios._load_file(path)
            c['copy'] = dict(key=key, revision=save.execution_revision(path), bundle=execution.bundle_info(sc)['revision'], staged_at=time.time())
            c['state'] = 'staged'
            return self._write(c)

    def verify_trial(self, identity, job_id):
        with _lock:
            c = self._active(identity)
            self._source(c); self._copy(c)
            j = self._job(job_id)
            representative = self._job(c['representative'])
            accepted = getattr(j, '_scenario', None)
            if (j.scenario_key != c['copy']['key'] or j.serial != representative.serial
                    or j.created_at < c['copy']['staged_at'] or j.params != representative.params
                    or getattr(accepted, 'execution_revision', '') != c['copy']['revision']
                    or getattr(accepted, 'execution_bundle_revision', '') != c['copy']['bundle']):
                raise RolloutError('Проба должна быть новым запуском этой копии на представителе с исходными параметрами.')
            clean = _full_clean(j.to_dict(with_log=True), c['copy']['bundle'], accepted)
            reason = ''
            if clean:
                try:
                    report = _json(self.root / j.id, 'report.json')
                    version = _version(report.get('app_version'))
                    if (report.get('job') != j.id or report.get('serial') != j.serial
                            or report.get('status') != 'passed'
                            or report.get('execution_revision') != c['copy']['revision']
                            or report.get('execution_bundle_revision') != c['copy']['bundle']
                            or report['app_version'].get('package') != c['context']['package']
                            or version != c['context']['version']):
                        raise Unavailable('Приложение, версия или отчёт пробы не совпадают с кандидатом.')
                except (Unavailable, ReplayError) as e:
                    clean = False; reason = str(e)
            c['trial'] = dict(state='clean' if clean else 'pending' if j.status in ('queued', 'running', 'held') else 'not_clean',
                              job_id=j.id, status=j.status, finished_at=j.finished_at, reason=reason)
            # Demonstrated sequences share trial verification, but are not
            # selector repairs eligible for cross-failure memory reuse.
            if clean and 'selector' in c and 'family' in c:
                from .repair_memory import RepairMemory
                RepairMemory(self)._archive(c)
            return self._write(c)

    def apply(self, identity, job_ids):
        if not isinstance(job_ids, list) or not job_ids or len(job_ids) > MAX_CASES or any(not isinstance(jid, str) for jid in job_ids) or len(set(job_ids)) != len(job_ids):
            raise RolloutError('Выберите совместимые случаи.', 400)
        with _lock:
            c = self.get(identity)
            if c['state'] == 'applied':
                if c['receipt']['job_ids'] != sorted(job_ids): raise RolloutError('Для другого выбора создайте нового кандидата.')
                return c
            c = self._active(identity)
            self._source(c); self._copy(c)
            if c['trial']['state'] != 'clean': raise RolloutError('Сначала нужен полный чистый запуск исправленной копии на представителе.')
            c = self.verify_trial(identity, c['trial']['job_id'])
            if c['trial']['state'] != 'clean': raise RolloutError('Проба больше не подтверждает исправление.')
            rows = [r for r in c['cases'] if r['job_id'] in job_ids]
            if len(rows) != len(job_ids): raise RolloutError('Выбран посторонний случай.', 400)
            for row in rows: self._probe(c, row)
            if any(r['state'] != 'compatible' or time.time() - (r.get('checked_at') or 0) > FRESH_SECONDS for r in rows):
                self._write(c)
                raise RolloutError('Часть выбранных случаев не прошла свежую проверку. Обновите список.')
            self._source(c); self._copy(c)
            c['state'] = 'applied'
            c['receipt'] = dict(job_ids=sorted(job_ids), serials=sorted({r['serial'] for r in rows}),
                                scenario_key=c['copy']['key'], execution_bundle_revision=c['copy']['bundle'],
                                trial_job_id=c['trial']['job_id'], created_at=time.time(), execution_started=False)
            return self._write(c)

    def cancel(self, identity):
        with _lock:
            c = self.get(identity)
            if c['state'] == 'applied': raise RolloutError('Выбор уже применён; новые запуски отсюда не выполнялись.')
            c['state'] = 'cancelled'
            return self._write(c)
