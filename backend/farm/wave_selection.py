"""Frozen cache evidence and deterministic first-wave planning. Never probes devices.

Counts describe complete measured combinations for explicit recipe packages at
preview capture, not current environment or execution/whole-scenario coverage.
"""
from copy import deepcopy
import hashlib
import re
from types import SimpleNamespace

from . import compatibility_environment as environment
from .task_package_store import encoded

_FIELDS = ('android', 'api', 'version_name', 'version_code', 'language')
_STATIC_STEPS = ('click', 'tap', 'double_tap', 'long_tap', 'swipe', 'type', 'key',
                 'unlock', 'launch_app', 'stop_app', 'sleep', 'wait', 'wait_gone',
                 'proxy', 'screenshot', 'expect', 'branch', 'loop', 'chance',
                 'until', 'if_seen', 'break', 'finish', 'if_phone', 'budget')


def _intent(recipe, params):
    steps = recipe.get('steps') if isinstance(recipe, dict) else None
    if not isinstance(steps, list) or not steps or len(steps) > 10000:
        return [], False
    packages, complete = [], True
    for step in steps:
        if not isinstance(step, dict) or not isinstance(step.get('args', {}), dict):
            complete = False
            continue
        if step.get('kind') not in _STATIC_STEPS:
            complete = False  # Child, shell, URL, install and future intent are unresolved.
        found = environment.packages_for(SimpleNamespace(execution_recipe={'steps':[step]}), params)
        if step.get('kind') == 'launch_app' and not found:
            complete = False
        if step.get('kind') == 'wait' and step.get('args', {}).get('on_fail', 'fail') == 'fail':
            from .ui.scope import parse_args, ScopeError
            selectors = step.get('any', [])
            if not isinstance(selectors, list) or len(selectors) > 64:
                complete = False
                selectors = []
            found = []
            for selector in selectors:
                if isinstance(selector, str):
                    try:
                        selector = parse_args(selector) if len(selector) < 4096 else None
                    except ScopeError:
                        selector = None
                if not isinstance(selector, dict):
                    complete = False
                elif 'packageName' in selector:
                    if environment.valid_package(selector['packageName']):
                        found.append(selector['packageName'])
                    else:
                        complete = False
        for package in found:
            if package not in packages:
                packages.append(package)
    return sorted(packages[:environment.MAX_APPS]), complete and 0 < len(packages) <= environment.MAX_APPS


def _reason(snapshot, captured_at):
    if snapshot is None:
        return 'missing'
    try:
        valid = environment.valid_snapshot(snapshot)
    except (TypeError, ValueError):
        valid = False
    if not valid:
        return 'invalid'
    if snapshot['status'] != 'measured':
        return 'partial'
    if not all(snapshot[k] for k in _FIELDS):
        return 'incomplete'
    if (not re.fullmatch(r'[0-9A-Za-z._-]{1,64}', snapshot['android'])
            or not re.fullmatch(r'[0-9]{1,24}', snapshot['version_code'])
            or snapshot['version_name'].strip() in ('', 'unknown', 'null')):
        return 'invalid'
    age = captured_at - snapshot['observed_at']
    if age < 0:
        return 'future'
    if age > environment.FRESH_SECONDS:
        return 'stale'
    return 'known'


def capture_environment(rows, recipe, captured_at, current=None):
    """One read per serial; keep only allowlisted valid snapshots for row intent."""
    current = current or environment.current
    cache = {serial: current(serial) for serial in dict.fromkeys(r['serial'] for r in rows)}
    for row in rows:
        packages, complete = _intent(recipe, row['params'])
        apps = []
        for package in packages:
            snapshot = cache[row['serial']].get(package) if isinstance(cache[row['serial']], dict) else None
            reason = _reason(snapshot, captured_at)
            apps.append({'package':package, 'snapshot':deepcopy(snapshot) if reason not in ('missing','invalid') else None,
                         'reason':reason})
        row['environment'] = {'source':'environment_cache','captured_at':captured_at,
                              'intent_complete':complete,'apps':apps}


def _signature(row, captured_at):
    evidence = row.get('environment', {})
    apps = evidence.get('apps', [])
    if not evidence.get('intent_complete') or not apps:
        return None
    if any(_reason(app.get('snapshot'), captured_at) != 'known' for app in apps):
        return None
    return tuple(sorted((app['package'], *(app['snapshot'][key] for key in _FIELDS)) for app in apps))


def build_plan(preview, trial_row_id, rollout_mode='all', wave_size=5, wave_selection='csv'):
    """Pure plan, bound to preview evidence, selected trial and rollout policy."""
    if rollout_mode not in ('all','waves'):
        raise ValueError('Неизвестный порядок запуска пакета.')
    if type(wave_size) is not int or not 1 <= wave_size <= 200:
        raise ValueError('Размер волны должен быть целым числом от 1 до 200.')
    if wave_selection not in ('csv','representative'):
        raise ValueError('Неизвестный способ выбора первой волны.')
    if wave_selection == 'representative' and rollout_mode != 'waves':
        raise ValueError('Подбор окружений доступен только для запуска волнами.')
    rows = preview['rows']
    if not isinstance(trial_row_id, str) or trial_row_id not in {row['row_id'] for row in rows}:
        raise ValueError('Выберите строку для пробного запуска.')
    captured_at = preview['created_at']
    signatures = {row['row_id']:_signature(row,captured_at) for row in rows}
    pending = [row['row_id'] for row in rows if row['row_id'] != trial_row_id]
    limit = wave_size if rollout_mode == 'waves' else len(pending)
    selected, represented = [], {signatures[trial_row_id]} - {None}
    if wave_selection == 'representative':
        for row_id in pending:
            signature = signatures[row_id]
            if len(selected) < limit and signature is not None and signature not in represented:
                selected.append(row_id)
                represented.add(signature)
    for row_id in pending:
        if len(selected) >= limit:
            break
        if row_id not in selected:
            selected.append(row_id)
    selected = [row_id for row_id in pending if row_id in selected]
    known = set(signatures.values()) - {None}
    covered = {signatures[row_id] for row_id in [trial_row_id, *selected]} - {None}
    unknown = sum(signature is None for signature in signatures.values())
    warnings = ['Сочетания относятся только к явно указанным приложениям и измерениям, сохранённым при предпросмотре; это не подтверждение текущей среды или успешного выполнения.']
    if wave_selection == 'representative':
        warnings.append('Строки могут запускаться раньше их места в CSV. Для зависимых заданий сохраняйте порядок CSV.')
    if unknown:
        warnings.append(f'Нет полного известного окружения у {unknown} строк: данные отсутствуют, неполны, устарели либо состав приложений не определён.')
    if len(covered) < len(known):
        warnings.append(f'После пробы и первой волны останется {len(known)-len(covered)} непредставленных известных сочетаний.')
    plan = {'wave_selection':wave_selection, 'trial_row_id':trial_row_id,
            'rollout_mode':rollout_mode,'wave_size':wave_size,'first_wave_row_ids':selected,
            'known_total':len(known),'known_selected':len(covered),'unknown_rows':unknown,
            'observed_at':captured_at,'created_at':captured_at,'warnings':warnings}
    observed = [app['snapshot']['observed_at'] for row in rows if row['row_id'] in [trial_row_id,*selected]
                and signatures[row['row_id']] is not None for app in row['environment']['apps']]
    plan['observation_oldest_at'] = min(observed) if observed else None
    plan['plan_revision'] = hashlib.sha256(encoded({'preview_revision':preview['preview_revision'],'plan':plan}).encode()).hexdigest()
    return plan
