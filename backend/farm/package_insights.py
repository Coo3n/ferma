"""Pure, bounded summaries of durable execution evidence, never external outcomes."""
from __future__ import annotations

import csv
import io
import math
import unicodedata

from .package_result_facts import RESULT_FACT_COLUMNS, row_result_facts


ACTIVE_STATUSES = frozenset(('queued', 'running', 'preparing', 'executing', 'cancelling'))
KNOWN_STATUSES = ACTIVE_STATUSES | {'pending', 'passed', 'failed', 'cancelled', 'held', 'parked'}
CSV_COLUMNS = ('package_id', 'manifest_revision', 'row', 'line', 'serial', 'status',
               'attempts', 'clean', 'first_pass_clean', 'latest_job_id', 'measured_attempts',
               'execution_seconds', 'known_assistance_attempts', 'operator_actions') + RESULT_FACT_COLUMNS


def _nonnegative_number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def capture_measurement(job):
    """Use actual execution timestamps; queued/cancelled-before-start time is unknown."""
    start, end = getattr(job, 'started_at', None), getattr(job, 'finished_at', None)
    seconds = None
    if _nonnegative_number(start) and _nonnegative_number(end) and end >= start:
        duration = end - start
        if _nonnegative_number(duration):
            seconds = duration
    actions = getattr(job, 'operator_actions', None)
    return {'version': 1, 'duration_seconds': seconds,
            'operator_actions_count': len(actions) if isinstance(actions, list) else None}


def _attempts(row):
    value = row.get('attempts')
    return value if isinstance(value, list) else []


def _clean(row):
    history = _attempts(row)
    latest = history[-1] if history and isinstance(history[-1], dict) else {}
    return row.get('status') == 'passed' and latest.get('clean_trial') is True


def _measurements(attempts):
    durations, actions = [], []
    for attempt in attempts:
        measurement = attempt.get('measurement') if isinstance(attempt, dict) else None
        if not isinstance(measurement, dict) or type(measurement.get('version')) is not int or measurement['version'] != 1:
            continue
        duration = measurement.get('duration_seconds')
        count = measurement.get('operator_actions_count')
        if _nonnegative_number(duration):
            durations.append(duration)
        if type(count) is int and count >= 0:
            actions.append(count)
    # Even corrupt but individually finite legacy values must not produce JSON Infinity.
    try:
        seconds = sum(durations) if durations else None
        if seconds is not None and not _nonnegative_number(seconds):
            seconds = None
    except OverflowError:
        seconds = None
    return ({'known_attempts': len(durations), 'total_attempts': len(attempts), 'seconds': seconds},
            {'known_attempts': len(actions), 'total_attempts': len(attempts),
             'actions': sum(actions) if actions else None})


def execution_summary(rows):
    """Count first-pass and retry outcomes independently of measurement coverage."""
    histories = [_attempts(row) for row in rows]
    attempts = [attempt for history in histories for attempt in history]
    timing, assistance = _measurements(attempts)
    clean = sum(_clean(row) for row in rows)
    pending = sum(row.get('status') == 'pending' for row in rows)
    active = sum(row.get('status') in ACTIVE_STATUSES for row in rows)
    return {'version': 1, 'total_rows': len(rows), 'attempted_rows': sum(bool(h) for h in histories),
            'clean_rows': clean, 'first_pass_clean_rows': sum(_clean(r) and len(_attempts(r)) == 1 for r in rows),
            'attention_rows': len(rows) - clean - pending - active, 'pending_rows': pending,
            'active_rows': active, 'unknown_rows': sum(r.get('status') not in KNOWN_STATUSES for r in rows),
            'total_attempts': len(attempts), 'retry_attempts': sum(max(0, len(h) - 1) for h in histories),
            'timing': timing, 'assistance': assistance}


def _csv_cell(value):
    if value is None:
        return ''
    if type(value) is bool:
        return 'true' if value else 'false'
    text = str(value)
    # Quoting alone does not prevent spreadsheet formulas. Guard control prefixes,
    # including invisible Unicode format characters, before checking formula markers.
    prefix = 0
    while prefix < len(text) and (text[prefix].isspace() or unicodedata.category(text[prefix]).startswith('C')):
        prefix += 1
    if (text[prefix:prefix + 1] in ('=', '+', '-', '@')
            or any(unicodedata.category(c).startswith('C') for c in text[:prefix])):
        return "'" + text
    return text


def results_csv(package):
    """Export only whitelisted scalar evidence; never imported params or freeform logs."""
    output = io.StringIO(newline='')
    output.write('\ufeff')
    writer = csv.writer(output)
    writer.writerow(CSV_COLUMNS)
    for row in package['rows']:
        history = _attempts(row)
        latest = history[-1] if history and isinstance(history[-1], dict) else {}
        timing, assistance = _measurements(history)
        clean = _clean(row)
        values = (package['package_id'], package['manifest_revision'], row.get('row_id'),
                  row.get('line'), row.get('serial'), row.get('status'), len(history), clean,
                  clean and len(history) == 1, latest.get('job_id'), timing['known_attempts'],
                  timing['seconds'], assistance['known_attempts'], assistance['actions'])
        facts = row_result_facts(row)
        values += tuple(facts[key] for key in RESULT_FACT_COLUMNS)
        writer.writerow([_csv_cell(value) for value in values])
    return output.getvalue()
