"""One failed step → demonstrated sequence → isolated copy → explicit canary.

Reuses the rollout's exact-bundle proof, but never exposes group apply or edits
an accepted job. Recording provenance is recorder attestation, not cryptographic
proof of a physical action. No device I/O or job submission happens here.
"""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import re
import time

from . import config, execution, scenarios
from .failure_clusters import _evidence
from .failure_replay import _json
from .recorder import codegen, save, steps
from .repair_rollout import Rollouts, RolloutError, _digest, _lock, _version

ACTIONS = {'click', 'tap', 'double_tap', 'long_tap', 'swipe', 'type', 'key'}
LINEAR_ONLY = steps.BLOCKS | {'branch', 'call', 'finish', 'budget', 'break'}


class Demonstrations(Rollouts):
    def _path(self, identity):
        super()._path(identity)  # same bounded identifier validation
        return Path(config.DATA_DIR) / 'demonstrated_repairs' / (identity + '.json')

    def source(self, job_id):
        j = self._job(job_id)
        if j.status != 'failed' or not j.finished_at:
            raise RolloutError('Показ исправления доступен для завершённого сбоя.')
        if (j.failure_kind == 'operation_uncertain'
                or any(op.get('state') in ('submitted', 'uncertain') for op in j.operations)):
            raise RolloutError('Исход внешнего действия неизвестен. Сначала проверьте его результат; повтор отсюда заблокирован.')
        _, evidence = _evidence(j, self.root)
        recipe = j._scenario.execution_recipe
        if any(s.get('kind') in LINEAR_ONLY for s in recipe['steps']):
            raise RolloutError('Показ исправления пока доступен только для линейного сценария без вложенных блоков.')
        report = _json(self.root / j.id, 'report.json')
        version = _version(report.get('app_version'))
        package = report['app_version'].get('package')
        if not isinstance(package, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+', package):
            raise RolloutError('Приложение сбоя не сохранено в отчёте.')
        c = dict(representative=j.id, source_serial=j.serial, device_name=j.device_name,
                 scenario_key=j.scenario_key, scenario_name=j.scenario_name,
                 source_revision=evidence['execution_revision'], source_bundle=evidence['execution_bundle_revision'],
                 step_index=evidence['step_index'], original_step=copy.deepcopy(recipe['steps'][evidence['step_index']]),
                 context={'package': package, 'version': version}, original_error=j.error)
        self._source(c)
        return c

    def create(self, payload):
        if not isinstance(payload, dict): raise RolloutError('Нужна запись исправления.', 400)
        identity = payload.get('id'); self._path(identity)
        digest = _digest(payload)
        with _lock:
            if self._path(identity).exists():
                c = self.get(identity)
                if c['request_digest'] != digest:
                    raise RolloutError('Эта запись уже сохранена с другим содержимым. Начните новый показ.')
                return c
            c = self.source(payload.get('job_id'))
            if any(payload.get(k) != c[k] for k in ('source_serial', 'source_revision', 'source_bundle')):
                raise RolloutError('Телефон или версия исходного сбоя изменились. Начните показ заново.')
            raw = payload.get('steps')
            if not isinstance(raw, list) or not 1 <= len(raw) <= 12:
                raise RolloutError('Покажите от 1 до 12 действий вместо упавшего шага.')
            for item in raw:
                if (not isinstance(item, dict) or item.get('recordedSerial') != c['source_serial']
                        or item.get('adopted') or item.get('param') or item.get('optional')
                        or item.get('kind') not in ACTIONS | {'expect', 'wait', 'wait_gone', 'sleep'}):
                    raise RolloutError('Нужна новая запись на исходном телефоне, без импортированных, условных или параметризованных шагов.')
                if item.get('crop'):
                    raise RolloutError('В показе исправления используйте цель элемента или координаты без кропа.')
            if not any(item['kind'] in ACTIONS for item in raw):
                raise RolloutError('Запись должна содержать хотя бы одно действие.')
            replacement = steps.normalize_steps(raw)
            if any(s['kind'] in ('wait', 'wait_gone') and s.get('args', {}).get('on_fail', 'fail') != 'fail' for s in replacement):
                raise RolloutError('Проверки показанного исправления должны останавливать запуск при ошибке.')
            expected = payload.get('expected')
            if (not isinstance(expected, dict) or expected.get('package') != c['context']['package']
                    or not isinstance(expected.get('text'), str) or not 1 <= len(expected['text'].strip()) <= 500):
                raise RolloutError('Укажите текст результата в приложении исходного сбоя.')
            c.update(schema=1, id=identity, state='candidate', created_at=time.time(), request_digest=digest,
                     replacement=replacement, expected={'text': expected['text'].strip(), 'package': expected['package']},
                     trial={'state': 'unverified'}, copy=None)
            return self._write(c)

    def stage(self, identity):
        with _lock:
            c = self._active(identity)
            self.source(c['representative']); self._source(c)
            if c['copy']:
                self._copy(c)
                return c
            with save._lock:
                recipe = save.load_recipe(c['scenario_key'])
                assets = save.load_assets(c['scenario_key'])
                if not recipe or save.execution_revision(save.target_path(c['scenario_key'])) != c['source_revision']:
                    raise RolloutError('Исходный рецепт изменился.')
            selector = 'text=' + json.dumps(c['expected']['text'], ensure_ascii=False) + ', packageName=' + json.dumps(c['expected']['package'])
            result = steps.normalize_step({'kind': 'wait', 'any': [selector],
                'args': {'timeout': 20, 'on_fail': 'fail'}, 'note': 'Результат показанного исправления'})
            index = c['step_index']
            recipe['steps'][index:index+1] = copy.deepcopy(c['replacement']) + [result]
            key = 'shown_fix_' + identity
            meta = dict(recipe['meta'], name=recipe['meta'].get('name', c['scenario_name']) + ' · показ исправления')
            path = save.target_path(key)
            if not c.get('stage_started_at'):
                if path.exists():
                    raise RolloutError('Имя копии уже занято. Создайте новый показ; существующий сценарий не изменён.')
                c['stage_started_at'] = time.time()
                self._write(c)  # durable intent before publishing the copy
            if not path.exists():
                path = save.save(key, meta, recipe['params'], recipe['steps'], assets=assets,
                                 screen_width=recipe.get('screen_width'))
            # Bind identity while the normal recorder cannot edit this copy.
            # This also recovers only our exact publication after a lost write.
            with save._lock:
                code, line_map = codegen.render_mapped(meta, recipe['params'], recipe['steps'])
                expected_recipe = save._recipe_bytes(meta, recipe['params'], recipe['steps'],
                    recipe.get('screen_width'), line_map, hashlib.sha256(code.encode('utf-8')).hexdigest())
                if (path.read_bytes() != code.encode('utf-8')
                        or save.recipe_path(key).read_bytes() != expected_recipe
                        or save.load_assets(key) != assets):
                    raise RolloutError('Копия после сохранения изменилась. Создайте новый показ; перезапись запрещена.')
                source = scenarios.get(c['scenario_key'])
                if (not source or source.error
                        or save.execution_revision(Path(source.path)) != c['source_revision']
                        or execution.bundle_info(source, {})['revision'] != c['source_bundle']):
                    raise RolloutError('Исходный сценарий изменился во время подготовки копии.')
                sc = scenarios._load_file(path)
                c['copy'] = {'key': key, 'revision': save.execution_revision(path),
                             'bundle': execution.bundle_info(sc, {})['revision'], 'staged_at': c['stage_started_at']}
                c['state'] = 'staged'
                return self._write(c)

    def launch(self, identity, replay_acknowledged=False):
        c = self._active(identity)
        self.source(c['representative']); self._source(c); self._copy(c)
        if replay_acknowledged is not True:
            raise RolloutError('Подтвердите новый запуск с начала после проверки исхода предыдущих действий.')
        j = self._job(c['representative'])
        return {'scenario': c['copy']['key'], 'serials': [j.serial], 'params': copy.deepcopy(j.params)}
