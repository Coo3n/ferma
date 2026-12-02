"""Run-bound evidence for an accepted recipe's final screen assertion.

This never proves a backend/business operation. Legacy/mutable recipes are not
consulted; successful job status alone is not evidence that the wait returned.
"""
from __future__ import annotations

import json
import re

_SELECTOR = re.compile(r'^(text|packageName)=("(?:[^"\\]|\\.)*"), (text|packageName)=("(?:[^"\\]|\\.)*")$')
_PACKAGE = re.compile(r'[A-Za-z]\w*(\.[A-Za-z]\w*)+', re.ASCII)


def capture(sc, line_map: dict) -> dict | None:
    recipe = getattr(sc, 'execution_recipe', None)
    if (not getattr(sc, 'recorded', False) or not isinstance(recipe, dict)
            or not getattr(sc, 'execution_revision', '') or not line_map):
        return None
    items = recipe.get('steps') or []
    if not items or not all(isinstance(s, dict) for s in items):
        return None
    step, index = items[-1], len(items) - 1
    args = step.get('args') or {}
    result = {'state': 'not_requested', 'scope': 'screen'}
    if (step.get('kind') != 'wait' or args.get('timeout') != 20
            or args.get('on_fail') != 'fail' or step.get('optional')
            or step.get('retries') or step.get('param') or len(step.get('any') or []) != 1):
        return result
    for i, previous in enumerate(items[:-1]):
        span = (previous.get('args') or {}).get('span')
        if isinstance(span, int) and not isinstance(span, bool) and i + span >= index:
            return result
    selector = step['any'][0]
    match = _SELECTOR.fullmatch(selector) if isinstance(selector, str) else None
    if not match or match[1] == match[3]:
        return result
    try:
        value = {match[1]: json.loads(match[2]), match[3]: json.loads(match[4])}
    except ValueError:
        return result
    if not value['text'].strip() or not _PACKAGE.fullmatch(value['packageName']):
        return result
    if index not in line_map.values():
        return None
    return {'state': 'not_confirmed', 'scope': 'screen', 'text': value['text'],
            'package': value['packageName'], 'step_index': index,
            'execution_revision': sc.execution_revision}


def observe_wait(job, wait):
    """Record only normal return from this job's exact full recorded wait."""
    def observed(features, timeout=20, on_fail='fail'):
        contract = job._expected_outcome
        matches = (contract is not None and contract.get('state') == 'not_confirmed'
                   and job.step_index == contract['step_index'] and timeout == 20
                   and on_fail == 'fail' and features == [
                       {'text': contract['text'], 'packageName': contract['package']}])
        result = wait(features, timeout=timeout, on_fail=on_fail)
        if matches:
            job._expected_wait_returned = True
        return result
    return observed


def for_job(job) -> dict:
    contract = job._expected_outcome
    if contract is None:
        return {'state': 'unknown', 'scope': 'screen'}
    result = dict(contract)
    if result['state'] == 'not_requested':
        return result
    expected_index = result['step_index']
    full = {t.get('i') for t in job.timeline} == set(range(expected_index + 1))
    clean = all(t.get('status') in ('ok', 'retried') and not t.get('degraded')
                for t in job.timeline)
    if (job._expected_wait_returned and job._execution_returned
            and job.status == 'passed' and job.finished_at is not None and not job.error
            and not job.start_step and job.stop_step is None and not job.operator_actions
            and not job.review_flags and full and clean):
        result['state'] = 'confirmed'
    return result
