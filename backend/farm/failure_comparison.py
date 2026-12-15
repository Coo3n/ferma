"""Bounded comparison of retained, frozen runs. No live device or catalogue reads.

This describes the recorded path through an outer step, never a cause or a server
outcome. Missing inputs stay unknown; partial environment may yield a reference.
"""
from __future__ import annotations

from contextlib import nullcontext
from copy import deepcopy
import json
import math
from pathlib import Path
from types import SimpleNamespace

from . import compatibility_environment as environment, failure_replay
from .block_catalog import _full_clean

MAX_JOBS = 500
MAX_REPORTS = 25  # Includes the current report; at most 24 candidate reads.
MAX_STEPS = 500
KINDS = {'click', 'tap', 'double_tap', 'long_tap', 'swipe', 'type', 'key', 'unlock',
         'launch_app', 'stop_app', 'sleep', 'wait', 'wait_gone', 'expect', 'screenshot'}
LAYERS = {'selector', 'tree-text', 'ocr', 'template', 'point'}
DIMENSIONS = ('android', 'api', 'version_name', 'version_code', 'system_locale',
              'app_locale_override', 'language', 'language_source')
PRIVATE_FAILURES = {'account_screen_check', 'operation_uncertain', 'operation_unavailable'}
MESSAGES = {
    'snapshot_missing': 'Принятый снимок сценария недоступен.',
    'report_missing': 'Сохранённый отчёт ещё не появился или уже удалён.',
    'report_invalid': 'Сохранённый отчёт не подтверждает данные этого запуска.',
    'inputs_unknown': 'Недостаточно сохранённых данных для сравнения входов запуска.',
    'environment_invalid': 'Сохранённую среду нельзя надёжно связать с запуском.',
    'unsupported_flow': 'Этот сценарий нельзя сопоставить по сохранённой последовательности шагов.',
    'private_evidence': 'Для этого шага сравнение сохранённых экранов недоступно.',
    'no_clean_history': 'В сохранённом журнале нет подходящего полного успешного запуска.',
    'known_environment_mismatch': 'У сохранённых запусков различаются измеренные условия.',
    'no_matching_inputs': 'Не найден успешный запуск с теми же принятыми входами.',
    'search_window_exhausted': 'В проверенной части журнала подходящий запуск не найден.',
}


class Invalid(ValueError):
    def __init__(self, reason):
        self.reason = reason


def _finite(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _canonical(value, limit=32768, depth=16):
    """Bound the structure before encoding, preserving JSON scalar types."""
    pending, count, text_size = [(value, 0)], 0, 0
    while pending:
        item, level = pending.pop()
        count += 1
        if count > limit or level > depth:
            raise Invalid('inputs_unknown')
        if isinstance(item, dict):
            if len(item) > limit or any(type(k) is not str for k in item):
                raise Invalid('inputs_unknown')
            pending.extend((v, level + 1) for v in item.values())
            pending.extend((k, level + 1) for k in item)
        elif isinstance(item, list):
            if len(item) > limit:
                raise Invalid('inputs_unknown')
            pending.extend((v, level + 1) for v in item)
        elif type(item) is str:
            text_size += len(item)
            if text_size > limit:
                raise Invalid('inputs_unknown')
        elif item is not None and type(item) not in (int, float, bool):
            raise Invalid('inputs_unknown')
        elif type(item) is float and not math.isfinite(item):
            raise Invalid('inputs_unknown')
    try:
        encoded = json.dumps(value, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=False, allow_nan=False).encode('utf-8')
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise Invalid('inputs_unknown') from None
    if len(encoded) > limit:
        raise Invalid('inputs_unknown')
    return encoded


_FIELDS = ('id', 'scenario_key', 'serial', 'params', 'account_bindings', 'status',
           'started_at', 'finished_at', 'error', 'failure_kind', 'operator_actions',
           'review_flags', 'start_step', 'stop_step', 'speed', 'timeline', 'step_total',
           'compatibility_environment')


def snapshot(job):
    """Copy only bounded comparison inputs under the Job lock, not logs/catalogue."""
    with getattr(job, '_state_lock', nullcontext()):
        fields = {}
        invalid_fields = set()
        for key in _FIELDS:
            value = getattr(job, key, None)
            try:
                _canonical(value, 32768 if key in ('params', 'account_bindings') else 512 * 1024)
                fields[key] = deepcopy(value)
            except Invalid:
                fields[key] = None
                invalid_fields.add(key)
        original = getattr(job, '_scenario', None)
        recipe = getattr(original, 'execution_recipe', None)
        try:
            _canonical(recipe, 512 * 1024)
            recipe = deepcopy(recipe)
        except Invalid:
            recipe = None
        fields['_invalid_fields'] = invalid_fields
        fields['_scenario'] = SimpleNamespace(execution_recipe=recipe, **{
            key: getattr(original, key, None) for key in
            ('recorded', 'sha256', 'execution_revision', 'execution_bundle_revision')})
        # Preserve bundle lifetime even if retention evicts the original Job.
        fields['_frozen_owner'] = original
    return SimpleNamespace(**fields)


def _timeline(job, steps, passed):
    timeline = job.timeline
    if not isinstance(timeline, list) or not 1 <= len(timeline) <= MAX_STEPS:
        raise Invalid('snapshot_missing')
    indices = []
    for item in timeline:
        if (not isinstance(item, dict) or type(item.get('i')) is not int
                or type(item.get('n', 1)) is not int or item.get('n', 1) != 1):
            raise Invalid('unsupported_flow')
        indices.append(item['i'])
    failed = [item['i'] for item in timeline if item.get('status') == 'failed']
    index = len(steps) - 1 if passed else failed[0] if len(failed) == 1 else -1
    if (not 0 <= index < len(steps) or indices != list(range(index + 1))
            or any(t.get('status') != ('failed' if not passed and t['i'] == index else 'ok')
                   for t in timeline)):
        raise Invalid('unsupported_flow')
    return index


def _inputs(job, passed=False):
    sc = job._scenario
    recipe = sc.execution_recipe
    if (not sc.recorded or not isinstance(recipe, dict)
            or not all(isinstance(v, str) and v for v in
                       (sc.execution_revision, sc.execution_bundle_revision, sc.sha256,
                        job.scenario_key, job.serial))
            or recipe.get('code_sha256') != sc.sha256):
        raise Invalid('snapshot_missing')
    steps = recipe.get('steps')
    mapping = recipe.get('line_map')
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS or not isinstance(mapping, dict) or not mapping:
        raise Invalid('snapshot_missing')
    try:
        if (any(type(v) is not int or not 0 <= v < len(steps) for v in mapping.values())
                or any(not str(k).isdigit() or int(k) <= 0 for k in mapping)
                or set(mapping.values()) != set(range(len(steps)))):
            raise Invalid('snapshot_missing')
    except (ValueError, TypeError):
        raise Invalid('snapshot_missing') from None
    for step in steps:
        if (not isinstance(step, dict) or step.get('kind') not in KINDS
                or step.get('optional') not in (None, False)
                or type(step.get('retries', 0)) is not int or step.get('retries', 0) != 0):
            raise Invalid('unsupported_flow')
        args = step.get('args')
        if not isinstance(args, dict):
            raise Invalid('inputs_unknown')
        if step.get('kind') in ('wait', 'wait_gone') and args.get('on_fail') == 'skip':
            raise Invalid('unsupported_flow')
        if args.get('account') or any('account' in k.lower() and v for k, v in args.items()):
            raise Invalid('inputs_unknown')
    if (job.status != ('passed' if passed else 'failed')
            or not _finite(job.started_at) or not _finite(job.finished_at)
            or job.finished_at < job.started_at
            or type(job.step_total) is not int or job.step_total != len(steps)):
        raise Invalid('snapshot_missing')
    if (type(job.start_step) is not int or job.start_step != 0 or job.stop_step is not None
            or not _finite(job.speed) or job.speed <= 0
            or not isinstance(job.params, dict) or not isinstance(job.account_bindings, list)
            or not isinstance(job.operator_actions, list) or job.operator_actions
            or not isinstance(job.review_flags, list)
            or any(flag in job.review_flags for flag in ('retried', 'blind', 'skipped'))):
        raise Invalid('inputs_unknown')
    for binding in job.account_bindings:
        if (not isinstance(binding, dict)
                or not {'id', 'platform', 'serial'} <= set(binding)
                or set(binding) - {'id', 'platform', 'serial', 'identity_revision'}
                or any(not isinstance(value, str) or not value for value in binding.values())
                or binding['serial'] != job.serial):
            raise Invalid('inputs_unknown')
    index = _timeline(job, steps, passed)
    if job.timeline[index].get('private_screen') or job.failure_kind in PRIVATE_FAILURES:
        raise Invalid('private_evidence')
    if passed:
        data = vars(job).copy()
        data.update(execution_bundle_revision=sc.execution_bundle_revision,
                    degraded=bool(job.review_flags or any(t.get('degraded') for t in job.timeline)))
        if not _full_clean(data, sc.execution_bundle_revision, sc):
            raise Invalid('no_clean_history')
    return (job.scenario_key, job.serial, sc.execution_revision, sc.execution_bundle_revision,
            job.speed, _canonical(job.params), _canonical(job.account_bindings)), index


def _environment(job):
    if 'compatibility_environment' in job._invalid_fields:
        raise Invalid('environment_invalid')
    value = job.compatibility_environment
    if value is None:
        return None
    bound = environment.bound(value, job_id=job.id, serial=job.serial,
                              revision=job._scenario.execution_bundle_revision)
    if bound is None:
        raise Invalid('environment_invalid')
    # Detect known changes even if the capture status itself says unknown.
    for app in bound['apps']:
        if app['status'] == 'changed':
            raise Invalid('known_environment_mismatch')
        before, after = app['before'], app['after'] or {}
        if any(before.get(k) is not None and after.get(k) is not None and before[k] != after[k]
               for k in DIMENSIONS):
            raise Invalid('known_environment_mismatch')
    return bound


def _environment_pair(current, baseline, packages):
    if not packages:
        return 'reference', ['environment']
    left = {app['package']: app for app in (current or {}).get('apps', [])}
    right = {app['package']: app for app in (baseline or {}).get('apps', [])}
    unknown = set()
    if not current and not baseline:
        return 'reference', ['environment']
    for package in packages:
        apps = (left.get(package), right.get(package))
        if any(not app or app['status'] != 'verified' for app in apps):
            unknown.add('verification')
        for key in DIMENSIONS:
            observations = [[(app.get(phase) or {}).get(key) if app else None
                             for phase in ('before', 'after')] for app in apps]
            known = [value for values in observations for value in values if value is not None]
            if known and any(value != known[0] for value in known[1:]):
                raise Invalid('known_environment_mismatch')
            if any(value is None for values in observations for value in values):
                unknown.add(key)
    return ('reference' if unknown else 'trusted'), sorted(unknown)


def _directory(root, job_id):
    failure_replay.validate_id(job_id)
    directory = root / job_id
    if directory.is_symlink() or directory.resolve().parent != root:
        raise Invalid('report_invalid')
    return directory


def _report(root, job):
    directory = _directory(root, job.id)
    path = directory / 'report.json'
    if not path.exists() and not path.is_symlink():
        raise Invalid('report_missing')
    try:
        report = failure_replay._json(directory, 'report.json')
        _canonical(report, 512 * 1024)
    except (failure_replay.ReplayError, failure_replay.Unavailable, Invalid):
        raise Invalid('report_invalid') from None
    expected = dict(job=job.id, status=job.status, serial=job.serial, finished_at=job.finished_at,
                    execution_revision=job._scenario.execution_revision,
                    execution_bundle_revision=job._scenario.execution_bundle_revision,
                    operator_actions=job.operator_actions, review_flags=job.review_flags, error=job.error)
    if any(key not in report or _canonical(report[key], 512 * 1024) != _canonical(value, 512 * 1024)
           for key, value in expected.items()):
        raise Invalid('report_invalid')
    timeline = [{'layer': None, 'detail': '', 'degraded': False,
                 **{k: v for k, v in item.items() if k != 't0'}} for item in job.timeline]
    if _canonical(report.get('steps'), 512 * 1024) != _canonical(timeline, 512 * 1024):
        raise Invalid('report_invalid')
    return report


def _layer(item):
    value = item.get('layer')
    return value if isinstance(value, str) and value in LAYERS else None


def _observed_path(root, current, baseline, index):
    """Only compare the accepted, report-verified prefix. Never infer screen
    equivalence from similar timings, labels, or a missing resolver result.
    """
    states = []
    first = index
    for i in range(index):
        a, b = current.timeline[i], baseline.timeline[i]
        if a.get('private_screen') or b.get('private_screen'):
            states.append('private')
            continue
        left, right = _layer(a), _layer(b)
        if not left or not right:
            states.append('status')
        elif left == right:
            states.append('same')
        else:
            states.append('changed')
            first = min(first, i)
    states.append('failed')
    path = dict(first=first, states=states, current=None, baseline=None, paired_shots=False)
    if first < index:
        path.update(current=_layer(current.timeline[first]), baseline=_layer(baseline.timeline[first]))
        # No file lookup on private steps. Do not send prior labels, target
        # details, raw timing, arbitrary paths or additional screenshot URLs.
        if current._scenario.execution_recipe['steps'][first]['kind'] in (
                'click', 'tap', 'double_tap', 'long_tap', 'wait', 'wait_gone', 'expect'):
            path['paired_shots'] = all(_observation(root, job, first)['shot'] for job in (current, baseline))
    return path


def _observation(root, job, index, failed=False):
    item = job.timeline[index]
    name = '99_failure.jpg' if failed else f'step_{index + 1:02d}.jpg'
    shot = None
    try:
        directory = _directory(root, job.id)
        path = directory / name
        if (item.get('shot') == name and not item.get('private_screen')
                and not path.is_symlink() and path.resolve().parent == directory and path.is_file()):
            shot = name
    except (Invalid, OSError):
        pass
    return dict(status='failed' if failed else 'ok', layer=_layer(item), shot=shot)


def _target(job, root, index):
    try:
        result = failure_replay.analyze(job, root)
        if (result.get('state') in ('absent', 'unique', 'ambiguous')
                and (result.get('step') or {}).get('index') == index):
            return dict(state=result['state'], checks=[dict(target_index=i,
                **{k: check[k] for k in ('matches', 'visible_matches', 'enabled_matches')})
                for i, check in enumerate(result['checks'])])
    except (failure_replay.ReplayError, failure_replay.Unavailable, OSError):
        pass
    return None


def compare(job, retained_jobs, artifacts_root, *, truncated=False):
    failure_replay.validate_id(job.id)
    root = Path(artifacts_root).resolve()
    result = dict(schema=1, basis='saved_run_comparison', state='unknown', job_id=job.id,
                  reason=None, message='', scope=dict(jobs_scanned=0, reports_read=0,
                  truncated=bool(truncated or len(retained_jobs) > MAX_JOBS)), comparison=None)
    def unavailable(reason, state='unknown'):
        if state == 'no_comparable' and result['scope']['truncated']:
            reason = 'search_window_exhausted'
        result.update(state=state, reason=reason, message=MESSAGES[reason])
        return result
    current = snapshot(job)
    try:
        inputs, index = _inputs(current)
        current_env = _environment(current)
        result['scope']['reports_read'] += 1
        _report(root, current)
    except Invalid as exc:
        return unavailable(exc.reason, 'unsupported' if exc.reason == 'unsupported_flow' else 'unknown')
    packages = environment.packages_for(current._scenario, current.params)
    candidates, clean_count, input_count, rejected_env = [], 0, 0, []
    other_inputs = False
    for original in retained_jobs[:MAX_JOBS]:
        result['scope']['jobs_scanned'] += 1
        # Most retained jobs are unrelated. Inspect scalar identity under the
        # Job lock before copying/encoding a recipe, timeline or parameters.
        with getattr(original, '_state_lock', nullcontext()):
            if getattr(original, 'id', None) == current.id or getattr(original, 'status', None) != 'passed':
                continue
            finished = getattr(original, 'finished_at', None)
            if not _finite(finished) or finished > current.started_at:
                continue
            sc = getattr(original, '_scenario', None)
            identity = (getattr(original, 'scenario_key', None), getattr(original, 'serial', None),
                        getattr(sc, 'execution_revision', None), getattr(sc, 'execution_bundle_revision', None),
                        getattr(original, 'speed', None))
            if identity != inputs[:5]:
                other_inputs = True
                continue
        baseline = snapshot(original)
        try:
            failure_replay.validate_id(baseline.id)
            candidate_inputs, _ = _inputs(baseline, passed=True)
            if baseline.finished_at > current.started_at:
                continue
            clean_count += 1
            if candidate_inputs != inputs:
                continue
            input_count += 1
            # The exact step can be private even when the final step is public.
            if baseline.timeline[index].get('private_screen'):
                continue
            confidence, unknown = _environment_pair(current_env, _environment(baseline), packages)
            candidates.append((confidence, unknown, baseline))
        except Invalid as exc:
            if exc.reason in ('environment_invalid', 'known_environment_mismatch'):
                rejected_env.append(exc.reason)
        except failure_replay.ReplayError:
            continue
    candidates.sort(key=lambda c: (c[0] != 'trusted', len(c[1]), -c[2].finished_at, c[2].id))
    current_observation = _observation(root, current, index, failed=True)
    target = None
    target_loaded = False
    limited = None
    report_errors = []
    for confidence, unknown, baseline in candidates:
        if result['scope']['reports_read'] >= MAX_REPORTS:
            result['scope']['truncated'] = True
            break
        result['scope']['reports_read'] += 1
        try:
            _report(root, baseline)
        except Invalid as exc:
            report_errors.append(exc.reason)
            continue
        if not target_loaded:
            target = _target(current, root, index)
            target_loaded = True
        observed = _observation(root, baseline, index)
        meaningful = bool((current_observation['shot'] and observed['shot'])
                          or (target and observed['layer'])
                          or (current_observation['layer'] and observed['layer']
                              and current_observation['layer'] != observed['layer']))
        comp = dict(confidence=confidence, detail_state='available' if meaningful else 'limited',
                    baseline=dict(job_id=baseline.id, finished_at=baseline.finished_at),
                    step=dict(index=index, kind=current._scenario.execution_recipe['steps'][index]['kind'],
                              label=str(current.timeline[index].get('label') or '')[:160]),
                    inputs_equal=True, unknown_environment=unknown, current=current_observation,
                    baseline_step=observed, current_target=target)
        if meaningful:
            comp['path'] = _observed_path(root, current, baseline, index)
            result.update(state='matched', comparison=comp)
            return result
        if limited is None:
            limited = (comp, baseline)
    if limited is not None:
        comp, baseline = limited
        comp['path'] = _observed_path(root, current, baseline, index)
        result.update(state='matched', comparison=comp)
        return result
    if report_errors:
        reason = 'report_invalid' if 'report_invalid' in report_errors else 'report_missing'
        if result['scope']['truncated']:
            return unavailable('search_window_exhausted', 'no_comparable')
        return unavailable(reason)
    if rejected_env and input_count:
        return unavailable('known_environment_mismatch' if 'known_environment_mismatch' in rejected_env
                           else 'environment_invalid', 'no_comparable')
    return unavailable('no_matching_inputs' if clean_count or other_inputs else 'no_clean_history', 'no_comparable')
