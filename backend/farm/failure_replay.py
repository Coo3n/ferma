"""Bounded, read-only target diagnostics on a saved failure tree.

No device, model, screenshot inference or scenario execution is involved.
A unique XML match is not proof of visibility, correct tap or business outcome.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import stat
import xml.etree.ElementTree as ET

from .ui import scope, tree

JOB_ID = re.compile(r'[0-9a-f]{6,32}')
MAX_XML = 2 * 1024 * 1024
MAX_JSON = 512 * 1024
MAX_NODES = 5000
MAX_DEPTH = 100
LITERAL_KEYS = {'text', 'textContains', 'textStartsWith', 'description',
                'descriptionContains', 'descriptionStartsWith', 'resourceId',
                'className', 'packageName', 'clickable'}


class ReplayError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class Unavailable(ValueError):
    pass


def validate_id(job_id):
    if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
        raise ReplayError('Недопустимый идентификатор запуска.')


def _read(directory, name, limit):
    path = directory / name  # All names are constants in this module.
    if path.is_symlink() or path.resolve().parent != directory:
        raise ReplayError('Артефакт находится вне папки запуска.')
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            raise Unavailable('Артефакт не является обычным файлом.')
        if info.st_size > limit:
            raise Unavailable('Артефакт слишком большой для локального разбора.')
        with path.open('rb') as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise Unavailable('Артефакт слишком большой для локального разбора.')
        return raw.decode('utf-8')
    except (OSError, UnicodeError):
        raise Unavailable('Нужные артефакты не сохранены, удалены или не читаются.') from None


def _json(directory, name, limit=MAX_JSON):
    try:
        value = json.loads(_read(directory, name, limit))
    except (json.JSONDecodeError, RecursionError):
        raise Unavailable('Сохранённые данные повреждены.') from None
    if not isinstance(value, dict):
        raise Unavailable('Сохранённые данные имеют неизвестный формат.')
    return value


def _selector(value):
    if (not isinstance(value, dict) or not value or len(value) > 10
            or any(k not in LITERAL_KEYS for k in value)
            or any(type(v) is not (bool if k == 'clickable' else str)
                   or (isinstance(v, str) and len(v) > 512) for k, v in value.items())):
        raise Unavailable('Эта цель требует проверки, которую нельзя повторить по XML-снимку.')
    return value


def _targets(step):
    if not isinstance(step, dict) or any(step.get(k) for k in ('within', 'near', 'point_rel')):
        raise Unavailable('Цель с областью поиска пока не поддерживается локальным разбором.')
    targets = []
    if step.get('kind') == 'call':
        raise Unavailable('Шаг вызывает другой блок. Его внутренняя цель не сохранена отдельно для этого снимка.')
    if step.get('kind') == 'click':
        selector, texts = step.get('selector'), step.get('texts') or []
        if (not isinstance(selector, dict) or selector.get('call') != 'click'
                or not isinstance(texts, list)
                or not isinstance(selector.get('fallbacks', []), list)):
            raise Unavailable('Формат цели не распознан.')
        # These are the normalized recipe fields written by recorder.save,
        # not the sel/text kwargs generated for DeviceContext at runtime.
        for args in [selector.get('args'), *selector.get('fallbacks', [])]:
            if not isinstance(args, str) or len(args) > 2048:
                raise Unavailable('Селектор не является простым набором условий.')
            try:
                targets.append(_selector(scope.parse_args(args)))
            except scope.ScopeError:
                raise Unavailable('Селектор не является простым набором условий.') from None
        targets.extend(_selector({'text': text}) for text in texts)
    elif step.get('kind') in ('wait', 'wait_gone', 'expect'):
        features = step.get('any') or []
        if not isinstance(features, list):
            raise Unavailable('Формат условия не распознан.')
        for feature in features:
            if not isinstance(feature, str) or len(feature) > 2048:
                raise Unavailable('Условие не является простым селектором.')
            try:
                targets.append(_selector(scope.parse_args(feature)))
            except scope.ScopeError:
                raise Unavailable('Условие не является простым селектором.') from None
    if not targets or len(targets) > 16:
        raise Unavailable('У этого шага нет поддерживаемой цели для разбора по XML.')
    unique = []
    for target in targets:
        if target not in unique:
            unique.append(target)
    return unique


def _parse(xml, width, height):
    if re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b', xml, re.I):
        raise Unavailable('XML с объявлениями сущностей не разбирается.')
    try:
        root = ET.fromstring(xml)
        if root.tag not in ('hierarchy', 'node'):
            raise Unavailable('XML не похож на сохранённое дерево Android.')
        pending, nodes, raw_nodes, count = [(root, 0, False, None)], [], [], 0
        while pending:
            element, depth, hidden, parent = pending.pop()
            count += 1
            if count > MAX_NODES or depth > MAX_DEPTH:
                raise Unavailable('XML превышает безопасный размер дерева.')
            hidden = hidden or element.get('visible-to-user') == 'false'
            if element.tag == 'node':
                try:
                    bounds = tree.parse_bounds(element.get('bounds'), width, height)
                except ValueError:
                    bounds = None
                node = tree.Node(id=len(nodes), parent=parent, bounds=bounds or (0, 0, 0, 0),
                                 text=element.get('text', ''), resource_id=element.get('resource-id', ''),
                                 description=element.get('content-desc', ''), cls=element.get('class', ''),
                                 clickable=element.get('clickable') == 'true',
                                 package=element.get('package', ''), enabled=element.get('enabled') != 'false')
                nodes.append(node)
                if parent is not None:
                    nodes[parent].children.append(node.id)
                parent = node.id
                raw_nodes.append((element, hidden, bounds is not None))
            pending.extend((child, depth + 1, hidden, parent) for child in reversed(list(element)))
        return nodes, raw_nodes
    except (ET.ParseError, tree.InspectError, RecursionError, ValueError) as e:
        if isinstance(e, Unavailable):
            raise
        raise Unavailable('Сохранённое XML-дерево повреждено.') from None


def analyze(job, artifacts_root):
    validate_id(job.id)
    root = Path(artifacts_root).resolve()
    directory = root / job.id
    if directory.is_symlink() or directory.resolve().parent != root:
        raise ReplayError('Папка артефактов находится вне хранилища.')
    result = {'basis': 'saved_snapshot', 'state': 'unknown', 'checks': [], 'step': None,
              'message': '', 'execution_revision': ''}
    try:
        if job.status != 'failed':
            raise Unavailable('Разбор доступен для завершившегося с ошибкой запуска.')
        report = _json(directory, 'report.json')
        sc = getattr(job, '_scenario', None)
        revision = getattr(sc, 'execution_revision', '')
        recipe = getattr(sc, 'execution_recipe', None)
        if not revision or not isinstance(recipe, dict):
            raise Unavailable('Принятый снимок сценария недоступен; текущая версия не подставляется.')
        if (report.get('job') != job.id or report.get('execution_revision') != revision
                or report.get('execution_bundle_revision') != getattr(sc, 'execution_bundle_revision', '')
                or recipe.get('code_sha256') != getattr(sc, 'sha256', None)):
            raise ReplayError('Версия отчёта и принятый сценарий не совпадают. Разбор остановлен.', 409)
        steps, timeline = recipe.get('steps'), report.get('steps')
        if not isinstance(steps, list) or not isinstance(timeline, list):
            raise Unavailable('В отчёте нет данных о шагах.')
        failed = [s for s in timeline if isinstance(s, dict) and s.get('status') == 'failed']
        index = failed[-1].get('i') if failed else None
        if type(index) is not int or not 0 <= index < len(steps):
            raise Unavailable('Не удалось надёжно связать снимок с шагом сценария.')
        targets = _targets(steps[index])
        size = _json(directory, 'failure_size.json', 4096)
        width, height = size.get('width'), size.get('height')
        if any(type(v) is not int or not 0 < v <= 16384 for v in (width, height)):
            raise Unavailable('Исходный размер экрана неизвестен или некорректен.')
        nodes, raw_nodes = _parse(_read(directory, 'failure_hierarchy.xml', MAX_XML), width, height)
        checks = []
        for selector in targets:
            matched = scope.find(nodes, selector)
            flags = [raw_nodes[n.id] for n in matched]
            geometry_known = all(known for _, _, known in flags)
            visible = (sum(not hidden and n.area > 0 for n, (_, hidden, _) in zip(matched, flags))
                       if geometry_known and all(hidden or el.get('visible-to-user') in ('true', 'false')
                                                 for el, hidden, _ in flags) else None)
            enabled = (sum(el.get('enabled') == 'true' for el, _, _ in flags)
                       if all(el.get('enabled') in ('true', 'false') for el, _, _ in flags) else None)
            count = len(matched)
            checks.append({'label': ', '.join(f'{k}={json.dumps(v, ensure_ascii=False)}'
                                             for k, v in selector.items()),
                           'matches': count, 'visible_matches': visible,
                           'in_bounds_matches': sum(n.area > 0 for n in matched) if geometry_known else None,
                           'enabled_matches': enabled})
        first = next((c['matches'] for c in checks if c['matches']), 0)
        result.update(state='absent' if not first else 'unique' if first == 1 else 'ambiguous',
                      checks=checks, execution_revision=revision,
                      step={'index': index, 'kind': steps[index]['kind'],
                            'label': str(failed[-1].get('label') or '')[:160]})
    except Unavailable as e:
        result['message'] = str(e)
    return result


# A JPG taken after a step is not a pre-action hierarchy. Only the failure
# hierarchy is a searchable state. Columns are independent observations.
_MATRIX_PAGE = 10
_MATRIX_COLUMNS = 4
_MATRIX_KINDS = ('click', 'wait', 'wait_gone', 'expect')


def _matrix_identity(job):
    sc = getattr(job, '_scenario', None)
    return (getattr(job, 'scenario_key', None), getattr(job, 'serial', None),
            getattr(sc, 'execution_revision', None), getattr(sc, 'execution_bundle_revision', None),
            getattr(sc, 'sha256', None))


def _matrix_state(job, root, steps):
    """Validate ownership before looking at any screen. Return no raw fields."""
    source = {'id': job.id, 'index': None, 'state': 'missing'}
    try:
        directory = root / job.id
        if directory.is_symlink() or directory.resolve().parent != root:
            raise ReplayError('Папка снимка недоступна.')
        report = _json(directory, 'report.json')
        _, serial, revision, bundle, _ = _matrix_identity(job)
        if (report.get('job') != job.id or report.get('status') != job.status
                or report.get('execution_revision') != revision
                or report.get('execution_bundle_revision') != bundle
                or report.get('serial') != serial or report.get('finished_at') != job.finished_at):
            raise ReplayError('Не удалось подтвердить связь отчёта с запуском.', 409)
        timeline = report.get('steps')
        if not isinstance(timeline, list) or not all(isinstance(s, dict) for s in timeline):
            raise Unavailable()
        if job.status != 'failed':
            if any(row.get('shot') and not row.get('private_screen') for row in timeline):
                source['state'] = 'photo'
            return source, None
        failed = [s for s in timeline if s.get('status') == 'failed']
        index = failed[0].get('i') if len(failed) == 1 else None
        if type(index) is not int or not 0 <= index < len(steps):
            source['state'] = 'unbound'
            return source, None
        if (failed[0].get('private_screen') or failed[0].get('account_checks')
                or any(row.get('i') == index and row.get('private_screen')
                       for row in getattr(job, 'timeline', []) if isinstance(row, dict))):
            source['state'] = 'private'
            return source, None
        source['index'] = index
        size = _json(directory, 'failure_size.json', 4096)
        width, height = size.get('width'), size.get('height')
        if any(type(x) is not int or not 0 < x <= 16384 for x in (width, height)):
            raise Unavailable()
        nodes, raw = _parse(_read(directory, 'failure_hierarchy.xml', MAX_XML), width, height)
        if any(el.get('password') == 'true' for el, _, _ in raw):
            source['state'] = 'private'
            return source, None
        if not nodes:
            return source, None
        source['state'] = 'xml'
        return source, nodes
    except (Unavailable, ValueError, RecursionError, OSError, RuntimeError) as exc:
        if isinstance(exc, ReplayError):
            raise
        return source, None


def _matrix_match(nodes, targets):
    if not targets or not nodes:
        return None
    for i, sel in enumerate(targets):
        found = scope.find(nodes, sel)
        if found:
            return {'count': len(found), 'fallback': bool(i)}
    return {'count': 0, 'fallback': False}


def rehearse(job, recent, artifacts_root, offset=None):
    """Compare frozen literal targets against this and up to three prior failures."""
    validate_id(job.id)
    identity = _matrix_identity(job)
    recipe = getattr(getattr(job, '_scenario', None), 'execution_recipe', None)
    if (job.status not in ('failed', 'passed') or not job.finished_at
            or not all(identity) or not isinstance(recipe, dict)
            or recipe.get('code_sha256') != identity[-1]):
        raise ReplayError('Нужен завершённый запуск с сохранённой версией сценария.', 409)
    steps = recipe.get('steps')
    if not isinstance(steps, list) or not steps:
        raise ReplayError('В принятой версии нет шагов для проверки.', 409)
    root = Path(artifacts_root).resolve()
    first = _matrix_state(job, root, steps)
    states = [first]
    inspected = 0
    for previous in recent[:200]:
        if (previous.id == job.id or previous.status != 'failed'
                or not previous.finished_at or previous.finished_at > job.finished_at
                or _matrix_identity(previous) != identity):
            continue
        if len(states) >= _MATRIX_COLUMNS or inspected >= 8:
            break
        inspected += 1
        try:
            validate_id(previous.id)
            state = _matrix_state(previous, root, steps)
        except ReplayError:
            continue
        if state[1] is not None:
            states.append(state)
    if offset is None:
        offset = ((first[0]['index'] or 0) // _MATRIX_PAGE) * _MATRIX_PAGE
    if type(offset) is not int or not 0 <= offset < len(steps):
        raise ReplayError('Выберите существующий шаг.')
    rows = []
    for index in range(offset, min(offset + _MATRIX_PAGE, len(steps))):
        step = steps[index]
        kind = step.get('kind') if isinstance(step, dict) else None
        targets = []
        if kind in _MATRIX_KINDS:
            try:
                targets = _targets(step)
            except (Unavailable, TypeError, RecursionError):
                pass
        rows.append({'index': index, 'kind': kind if kind in _MATRIX_KINDS else 'other',
                     'supported': bool(targets),
                     'results': [_matrix_match(nodes, targets) for _, nodes in states]})
    return {'basis': 'saved_failure_matrix', 'job_id': job.id, 'sources': [source for source, _ in states],
            'offset': offset, 'page_size': _MATRIX_PAGE, 'total': len(steps), 'rows': rows}
