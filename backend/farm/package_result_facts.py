"""Pure latest-attempt facts for export; delivery never implies an app outcome."""
from __future__ import annotations

from collections import Counter, defaultdict
import math
import re


RESULT_FACT_COLUMNS = ('execution_evidence', 'review_state', 'reviewed_at',
                       'files_expected', 'files_verified', 'files_failed',
                       'files_unknown', 'file_delivery_state')


def _identity(item):
    if not isinstance(item, dict):
        return None
    values = (item.get('id'), item.get('parameter'))
    return values if all(isinstance(v, str) and v.strip() for v in values) else None


def _valid_metadata(item):
    sha = item.get('sha256')
    path = item.get('remote_path')
    size = item.get('size')
    return (isinstance(sha, str) and re.fullmatch(r'[a-fA-F0-9]{64}', sha) is not None
            and type(size) is int and size >= 0
            and isinstance(path, str) and bool(path.strip()))


def _review_time(value):
    try:
        return type(value) in (int, float) and value >= 0 and math.isfinite(value)
    except OverflowError:
        return False


def row_result_facts(row):
    """Project immutable assignments and the last attempt without reading devices/files."""
    history = row.get('attempts')
    latest = history[-1] if isinstance(history, list) and history else None
    latest = latest if isinstance(latest, dict) else {}
    execution = latest.get('outcome_evidence', 'not_observed')
    if execution not in ('execution_completed', 'needs_review', 'not_observed'):
        execution = 'unknown'
    if execution == 'execution_completed' and row.get('status') != 'passed':
        execution = 'unknown'

    resolution = latest.get('resolution')
    review, reviewed_at = 'not_recorded', None
    if resolution is not None:
        review = 'unknown'
        if (row.get('status') == 'unknown' and isinstance(resolution, dict)
                and resolution.get('kind') == 'operator_confirmed_complete'
                and _review_time(resolution.get('reviewed_at'))):
            review, reviewed_at = 'operator_confirmed_complete', resolution['reviewed_at']

    files = row.get('files', [])
    valid_files = isinstance(files, list)
    files = files if valid_files else []
    assignments = Counter(_identity(item) for item in files)
    delivery = latest.get('file_delivery')
    candidates = defaultdict(list)
    if isinstance(delivery, list):
        for item in delivery:
            identity = _identity(item)
            if identity is not None:
                candidates[identity].append(item)
    verified = failed = 0
    for item in files:
        identity = _identity(item)
        matches = candidates.get(identity, [])
        if (identity is None or assignments[identity] != 1 or len(matches) != 1
                or not _valid_metadata(item) or not _valid_metadata(matches[0])):
            continue
        evidence = matches[0]
        if any(item[key] != evidence[key] for key in ('sha256', 'size', 'remote_path')):
            continue
        if evidence.get('status') == 'verified':
            verified += 1
        elif evidence.get('status') == 'failed':
            failed += 1
    expected = len(files)
    unknown = expected - verified - failed
    state = 'unknown'
    if valid_files and expected == 0:
        state = 'not_required'
    elif failed:
        state = 'failed'
    elif verified == expected and expected:
        state = 'verified'
    elif verified and unknown:
        state = 'partial'
    return {'version': 1, 'execution_evidence': execution, 'review_state': review,
            'reviewed_at': reviewed_at, 'files_expected': expected, 'files_verified': verified,
            'files_failed': failed, 'files_unknown': unknown, 'file_delivery_state': state}
