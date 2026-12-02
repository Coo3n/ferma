"""Bounded read-only failure families. A family is not permission to bulk repair."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re

from .explain import explain
from .failure_replay import ReplayError, Unavailable, _json, _targets, validate_id

MAX_JOBS = 500
MAX_REPORT = 128 * 1024


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':')).encode()).hexdigest()[:24]


def _evidence(job, root, *, expected_completion=None, unassisted=False):
    """Use accepted recipe and matching saved report, never today's scenario."""
    validate_id(job.id)
    directory = root / job.id
    if directory.is_symlink() or directory.resolve().parent != root:
        raise Unavailable('Папка отчёта недоступна для безопасного разбора.')
    report = _json(directory, 'report.json', MAX_REPORT)
    if expected_completion is not None and (type(report.get('finished_at')) not in (int, float)
            or not math.isfinite(report['finished_at']) or report['finished_at'] <= 0
            or (report.get('serial'), report.get('finished_at')) != expected_completion):
        raise Unavailable('Отчёт не совпадает с завершённой попыткой.')
    if unassisted and (report.get('operator_actions') != [] or report.get('review_flags') != []):
        raise Unavailable('Нет подтверждения выполнения без вмешательства.')
    sc = getattr(job, '_scenario', None)
    revision = getattr(sc, 'execution_revision', '')
    bundle = getattr(sc, 'execution_bundle_revision', '')
    recipe = getattr(sc, 'execution_recipe', None)
    if not revision or not bundle or not isinstance(recipe, dict):
        raise Unavailable('Нет принятого снимка сценария: случай оставлен отдельно.')
    if (report.get('job') != job.id or report.get('status') != 'failed'
            or report.get('error') != job.error
            or report.get('execution_revision') != revision
            or report.get('execution_bundle_revision') != bundle
            or recipe.get('code_sha256') != getattr(sc, 'sha256', None)):
        raise Unavailable('Отчёт не совпадает с принятым сценарием: случай оставлен отдельно.')
    steps, timeline = recipe.get('steps'), report.get('steps')
    if not isinstance(steps, list) or not isinstance(timeline, list):
        raise Unavailable('Шаг сбоя не сохранён: случай оставлен отдельно.')
    if unassisted and any(not isinstance(step, dict) or step.get('degraded') is not False
                          or step.get('status') in {'skipped', 'blind'} for step in timeline):
        raise Unavailable('Путь выполнения требует отдельной проверки.')
    failed = [s for s in timeline if isinstance(s, dict) and s.get('status') == 'failed']
    # Multiple failed roots may describe recovered earlier failures. Do not guess.
    if len(failed) != 1:
        raise Unavailable('Нельзя однозначно определить шаг сбоя: случай оставлен отдельно.')
    index = failed[0].get('i')
    if type(index) is not int or not 0 <= index < len(steps):
        raise Unavailable('Шаг сбоя не связан с рецептом: случай оставлен отдельно.')
    step = steps[index]
    targets = _targets(step)
    info = explain(job.error)
    exception = re.match(r'^([A-Za-z_][A-Za-z0-9_]{0,79}):', job.error or '')
    if not exception or info['kind'] == 'other':
        raise Unavailable('Тип ошибки не определён надёжно: случай оставлен отдельно.')
    signature = [job.scenario_key, revision, bundle, exception[1], info['kind'], index, step, targets]
    return _hash(signature), {'execution_revision': revision, 'execution_bundle_revision': bundle,
        'step_index': index, 'step_label': str(failed[0].get('label') or '')[:160],
        'target': json.dumps(targets, ensure_ascii=False, sort_keys=True)[:800],
        'error_kind': info['kind'], 'error_title': info['title'], 'evidence_note': ''}


def summarize(jobs, artifacts_root, limit=200):
    """Input is newest bounded runner jobs; no state, device or scenario writes."""
    limit = max(1, min(int(limit), MAX_JOBS))
    selected = list(jobs[:limit])
    root, groups, unknown = Path(artifacts_root).resolve(), {}, 0
    for job in sorted(selected, key=lambda j: getattr(j, 'finished_at', 0) or 0, reverse=True):
        if job.status != 'failed':
            continue
        data = {'execution_revision': '', 'execution_bundle_revision': '', 'step_index': None,
                'step_label': '', 'target': '', 'error_kind': 'unknown',
                'error_title': 'Сбой требует отдельного разбора'}
        try:
            key, data = _evidence(job, root)
        except (Unavailable, ReplayError, TypeError, ValueError, RecursionError) as error:
            key = _hash(['separate', job.id])
            data['evidence_note'] = str(error)[:240]
            unknown += 1
        if key not in groups:
            shot = '99_failure.jpg' if any(Path(a).name == '99_failure.jpg' for a in job.artifacts) else ''
            groups[key] = {'id': key, **data, 'scenario_key': job.scenario_key,
                'scenario_name': job.scenario_name, 'count': 0, 'remaining_count': 0,
                'devices': [], 'job_ids': [], 'representative': {'job_id': job.id,
                'device_name': job.device_name, 'error': str(job.error)[:500], 'shot': shot}}
        group = groups[key]
        group['count'] += 1
        group['remaining_count'] = group['count'] - 1
        group['job_ids'].append(job.id)
        if not any(d['serial'] == job.serial for d in group['devices']):
            group['devices'].append({'serial': job.serial, 'name': job.device_name})
    ordered = sorted(groups.values(), key=lambda g: g['count'], reverse=True)
    return {'groups': ordered, 'scanned': len(selected), 'failed_count': sum(g['count'] for g in ordered),
            'ungrouped_count': unknown, 'truncated': len(jobs) > limit, 'limit': limit,
            'basis': 'accepted_execution', 'read_only': True}
