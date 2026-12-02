"""Durable record → expected result → second-phone proof workflow.

Source serial is recording provenance supplied by the recorder, never inferred
from the currently selected target. Evidence reuses the exact bundle verifier.
"""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path
import re
import threading
import time
import uuid
from . import block_catalog, block_verification, config, execution, scenarios
from .recorder import save, steps

_lock = threading.RLock()
ID_RE = re.compile(r"^[0-9a-f]{32}$")
RESULT_ACTIONS = {'click', 'tap', 'double_tap', 'long_tap', 'swipe', 'type', 'key'}

class FlowError(ValueError):
    pass


def _result_contract(expected, recipe):
    mode = expected.get('mode', 'present')
    if mode not in ('present', 'appears'):
        raise FlowError('Выберите проверку наличия или появления текста')
    contract = {'mode': mode}
    if mode == 'appears':
        items = recipe['steps']
        if any(item.get('kind') in steps.BLOCKS | {'branch', 'call', 'finish', 'budget'} for item in items):
            raise FlowError('Проверка появления доступна для линейной записи без ветвлений и вложенных сценариев')
        index = expected.get('before_step')
        if (type(index) is not int or not 0 <= index < len(items)
                or items[index].get('kind') not in RESULT_ACTIONS):
            raise FlowError('Выберите действие, перед которым проверяется отсутствие текста')
        # An absence on a launcher/another app is not a meaningful baseline.
        # The generated checks still verify the actual screen at runtime.
        if not any(item.get('kind') == 'launch_app'
                   and item.get('args', {}).get('package') == expected.get('package', '').strip()
                   and not item.get('param') for item in items[:index]):
            raise FlowError('До выбранного действия нужен шаг открытия приложения результата')
        contract['before_step'] = index
    return contract


UNKNOWN_SUBMISSION = ('Исход отправки запуска неизвестен. Повтор заблокирован, чтобы не выполнить действия дважды. '
                      'Обновите статус и проверьте журнал запусков.')


def _recover_submission(draft, runner):
    """A durable intent precedes enqueue; absence from memory never permits retry."""
    pending = draft.get('submission')
    if not pending or draft.get('job_id'):
        return True
    # GET may have loaded the draft before another request recovered it.
    latest = load(draft['id'])
    draft.clear()
    draft.update(latest)
    pending = draft.get('submission')
    if not pending or draft.get('job_id'):
        return True
    rows = runner.list_jobs(limit=10000) if hasattr(runner, 'list_jobs') else []
    matches = [row for row in rows if row.get('batch') == pending['batch']
               and row.get('scenario_key') == draft['scenario_key']
               and row.get('serial') == draft['target_serial']]
    if len(matches) != 1:
        return False
    draft['job_id'] = matches[0]['id']
    draft['revision'] = pending['revision']
    draft['started_revision'] = pending['revision']
    _write(draft)
    return True


def _path(identifier):
    if not isinstance(identifier, str) or not ID_RE.fullmatch(identifier):
        raise FlowError("Неверный идентификатор записи")
    return Path(config.DATA_DIR) / "show_once" / (identifier + ".json")


def load(identifier):
    try:
        return json.loads(_path(identifier).read_text("utf-8"))
    except (OSError, ValueError) as error:
        raise FlowError("Черновик не найден или недоступен") from error


def _write(draft):
    path = _path(draft['id'])
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(draft, ensure_ascii=False)
    if len(raw.encode('utf-8')) > 26_000_000:
        raise FlowError("Запись слишком большая. Уменьшите число шагов с изображениями")
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def create(payload):
    source = payload.get('source_serial')
    if not isinstance(source, str) or not source.strip() or len(source) > 256:
        raise FlowError("Телефон записи неизвестен. Запишите действия заново на одном телефоне")
    recipe = payload.get('recipe')
    if not isinstance(recipe, dict) or not recipe.get('steps'):
        raise FlowError("Сначала запишите действия на телефоне")
    # Validate everything before persisting, including crop bytes.
    steps.normalize_steps(recipe['steps'])
    save._decode_assets(recipe.get('assets'))
    draft = {'id': uuid.uuid4().hex, 'source_serial': source, 'recipe': copy.deepcopy(recipe),
             'name': str(payload.get('name') or 'Записанный сценарий')[:120],
             'expected': {'text': '', 'package': ''}, 'target_serial': '',
             'revision': 1, 'created_at': time.time(), 'job_id': '',
             'scenario_key': '', 'bundle_revision': '', 'scenario_revision': ''}
    with _lock:
        _write(draft)
    return draft


def update(identifier, payload, runner=None):
    with _lock:
        draft = load(identifier)
        if draft.get('submission') and (not runner or not _recover_submission(draft, runner)):
            raise FlowError(UNKNOWN_SUBMISSION)
        if runner and draft.get('job_id'):
            job = runner.get(draft['job_id'])
            if not job and not status(draft, runner)['verified']:
                raise FlowError(UNKNOWN_SUBMISSION)
            if job and job.status in ('queued', 'running', 'held', 'paused'):
                raise FlowError('Проверка уже идёт. Дождитесь завершения перед изменением результата')
        if payload.get('revision') != draft['revision']:
            raise FlowError("Черновик изменился. Обновите окно перед сохранением")
        expected = payload.get('expected', draft['expected'])
        if not isinstance(expected, dict):
            raise FlowError("Укажите ожидаемый результат")
        for key in ('text', 'package'):
            if not isinstance(expected.get(key, ''), str) or len(expected.get(key, '')) > 500:
                raise FlowError("Ожидаемый результат слишком длинный")
        _result_contract(expected, draft['recipe'])
        target = payload.get('target_serial', draft['target_serial'])
        if not isinstance(target, str) or len(target) > 256:
            raise FlowError("Выберите второй телефон")
        if target and target == draft['source_serial']:
            raise FlowError("Для проверки нужен другой телефон, не телефон записи")
        changed = (expected != draft['expected'] or target != draft['target_serial']
                   or str(payload.get('name', draft['name']))[:120] != draft['name'])
        draft.update(expected=copy.deepcopy(expected), target_serial=target,
                     name=str(payload.get('name', draft['name']))[:120], revision=draft['revision'] + 1)
        if changed:
            draft['job_id'] = ''
            draft.pop('submission', None)
        _write(draft)
        return draft


def prepare(identifier):
    with _lock:
        draft = load(identifier)
        expected = draft['expected']
        text, package = expected.get('text', '').strip(), expected.get('package', '').strip()
        if not text or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+', package):
            raise FlowError("Укажите текст результата и пакет приложения, например com.example.app")
        if not draft['target_serial'] or draft['target_serial'] == draft['source_serial']:
            raise FlowError("Выберите другой телефон для проверки")
        recipe = draft['recipe']
        contract = _result_contract(expected, recipe)
        items = steps.normalize_steps(recipe['steps'])
        selector = 'text=' + json.dumps(text, ensure_ascii=False) + ', packageName=' + json.dumps(package)
        if contract['mode'] == 'appears':
            index = contract['before_step']
            # Scope the baseline after recorded navigation, immediately before
            # the selected action. Never infer absence from another app.
            guards = steps.normalize_steps([
                {'kind': 'wait', 'args': {'timeout': 20, 'on_fail': 'fail'},
                 'any': ['packageName=' + json.dumps(package)], 'note': 'Приложение перед проверкой отсутствия'},
                {'kind': 'wait_gone', 'args': {'timeout': 1, 'on_fail': 'fail'},
                 'any': [selector], 'note': 'Текст отсутствует перед выбранным действием'},
                {'kind': 'wait', 'args': {'timeout': 1, 'on_fail': 'fail'},
                 'any': ['packageName=' + json.dumps(package)], 'note': 'Приложение после проверки отсутствия'},
            ])
            items[index:index] = guards
        items += steps.normalize_steps([{'kind': 'wait', 'args': {'timeout': 20, 'on_fail': 'fail'},
                   'any': [selector]}])
        meta = steps.normalize_meta(dict(recipe.get('meta') or {}, name=draft['name']))
        params = steps.normalize_params(recipe.get('params'))
        steps.check_params(params, items)
        key = draft['scenario_key'] or 'shown_' + identifier[:20]
        path = save.save(key, meta, params, items, bool(draft['scenario_key']),
                         assets=recipe.get('assets'), screen_width=recipe.get('screen_width'),
                         expected_revision=draft['scenario_revision'] or None)
        scenarios.invalidate(key)
        sc = scenarios.get(key)
        draft.update(scenario_key=key, scenario_revision=save.execution_revision(path),
                     bundle_revision=execution.bundle_info(sc)['revision'], result_contract=contract)
        _write(draft)
        return draft


def status(draft, runner):
    result = {'state': 'draft', 'verified': False, 'job': None,
              'result_check': draft.get('result_contract', {}).get('mode', 'present'),
              'message': 'Запись сохранена. Укажите результат и второй телефон.'}
    with _lock:
        if not _recover_submission(draft, runner):
            return dict(result, state='unknown', message=UNKNOWN_SUBMISSION)
    result['result_check'] = draft.get('result_contract', {}).get('mode', 'present')
    key, revision = draft.get('scenario_key'), draft.get('bundle_revision')
    if not key or not revision or not draft.get('job_id'):
        return result
    sc = scenarios.get(key)
    try:
        current = execution.bundle_info(sc)['revision'] if sc and not sc.error else ''
    except (ValueError, OSError, SyntaxError):
        current = ''
    if current != revision:
        return dict(result, state='changed', message='Сценарий или его блоки изменились. Нужна новая проверка.')
    if not draft['target_serial'] or draft['target_serial'] == draft['source_serial']:
        return dict(result, state='unverified', message='Запуск на телефоне записи не подтверждает переносимость.')
    job = runner.get(draft['job_id'])
    evidence = runner.job_dict(job, with_log=True) if job else None
    if evidence:
        result['job'] = {k: evidence.get(k) for k in ('id', 'status', 'error', 'step_index', 'step_total', 'held_reason')}
        clean = (evidence.get('scenario_key') == key and evidence.get('serial') == draft['target_serial']
                 and block_catalog._full_clean(evidence, revision, sc))
    else:
        # Same persisted evidence used by the block catalogue. No optimistic
        # inference from an old status label or incomplete report.
        clean = any(r['scenario_key'] == key and r['execution_bundle_revision'] == revision
                    and r['job_id'] == draft['job_id'] and r['serial'] == draft['target_serial']
                    for r in block_verification.load())
    if clean:
        observed = ('Перед выбранным действием текст отсутствовал в приложении, а в конце записи найден на другом телефоне.'
                    if result['result_check'] == 'appears' else
                    'Наличие текста в конце записи проверено на другом телефоне. Его новое появление не проверялось.')
        return dict(result, state='verified', verified=True,
                    message=observed + ' Эта версия доступна как проверенный блок. Это проверка экрана, не подтверждение операции на сервере приложения.')
    if evidence is None:
        return dict(result, state='unknown', message=UNKNOWN_SUBMISSION)
    if evidence and evidence.get('status') in ('queued', 'running', 'held', 'paused'):
        return dict(result, state='running', message='Проверка на втором телефоне продолжается.' if evidence.get('status') != 'held'
                    else 'Проверка остановилась и ждёт решения. Вмешательство не даст чистого подтверждения.')
    return dict(result, state='unverified', message='Проверка не пройдена. Подробности — в отчёте запуска.')


def run(identifier, runner):
    with _lock:
        draft = load(identifier)
        if not _recover_submission(draft, runner):
            raise FlowError(UNKNOWN_SUBMISSION)
        if draft.get('job_id') and draft.get('started_revision') == draft['revision']:
            return draft
        if draft.get('job_id'):
            existing = runner.get(draft['job_id'])
            if existing and existing.status in ('queued', 'running', 'held', 'paused'):
                return draft
        draft = prepare(identifier)
        try:
            sc = execution.freeze(scenarios.get(draft['scenario_key']))
            scenarios.resolve_params(sc, None)
        except ValueError as error:
            raise FlowError(str(error)) from error
        if (sc.execution_revision != draft['scenario_revision']
                or sc.execution_bundle_revision != draft['bundle_revision']):
            raise FlowError('Сценарий или его блоки изменились. Повторите подготовку проверки.')
        check = scenarios.preflight(sc, [draft['target_serial']])
        device = check.get('devices', {}).get(draft['target_serial'], {})
        if device.get('status') not in ('ready', 'login'):
            raise FlowError('Второй телефон не готов: ' + str(device.get('reason') or device.get('status') or 'нет связи'))
        draft['submission'] = {'batch': uuid.uuid4().hex, 'revision': draft['revision'] + 1}
        draft['job_id'] = ''
        _write(draft)
        from .devices.runner import QueueCapacityError
        try:
            jobs = runner.submit(draft['scenario_key'], [draft['target_serial']], repeat=1,
                                 start_step=0, stop_step=None, step_shots=True,
                                 _scenario=sc, batch=draft['submission']['batch'])
        except QueueCapacityError:
            draft.pop('submission', None)
            _write(draft)  # Only a persisted refusal permits another explicit action.
            raise
        if len(jobs) != 1:
            raise FlowError('Не удалось создать проверку на одном телефоне')
        draft['job_id'] = jobs[0].id
        draft['revision'] += 1
        draft['started_revision'] = draft['revision']
        _write(draft)
        return draft
