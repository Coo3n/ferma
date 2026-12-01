"""Read-only comparison of durable/retained evidence and historical profiles.

A profile is not tied to a run: no environment compatibility or server admission
is inferred. Only exact scenario + execution bundle + device identities match.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3

from .block_catalog import _full_clean
from .capability_history import HistoryError, HistoryStore
from . import device_run_evidence, compatibility_environment as environment

_FIELDS = {'android': 'os.release', 'api': 'os.sdk', 'security_patch': 'os.security_patch',
           'build_type': 'build.type', 'build_tags': 'build.tags'}
_EVIDENCE_FIELDS = ('operator_actions', 'review_flags', 'degraded', 'start_step',
                    'stop_step', 'timeline', 'step_total')
_TERMINAL = {'passed', 'failed', 'cancelled'}


def read_profiles(path: Path, serials: list[str]) -> dict:
    """Read the bounded history once, without creating a DB or contacting devices."""
    path = Path(path)
    if not path.exists() or not serials:
        return {}
    serial_by_key = {HistoryStore._key(serial): serial for serial in serials}
    out = {}
    db = None
    try:
        db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=3)
        db.row_factory = sqlite3.Row
        for row in db.execute('SELECT device_key, checked_at, report, error_code FROM snapshots ORDER BY id DESC'):
            serial = serial_by_key.get(row['device_key'])
            if serial is None:
                continue
            profile = out.setdefault(serial, {'report': None, 'last_error': None})
            if profile['report'] is not None:
                continue
            if row['report'] is not None:
                report = json.loads(row['report'])
                if not isinstance(report, dict):
                    raise ValueError('invalid profile')
                profile['report'] = report
            elif profile['last_error'] is None:
                profile['last_error'] = {'code': row['error_code'], 'checked_at': row['checked_at']}
        return out
    except (sqlite3.Error, OSError, ValueError, TypeError):
        raise HistoryError('История диагностики недоступна. Повторите позже.') from None
    finally:
        if db is not None:
            db.close()


def _profile(saved: dict | None) -> dict:
    saved = saved or {}
    report = saved.get('report')
    values = dict.fromkeys(_FIELDS)
    if report is not None:
        signals = {s.get('id'): s for s in report.get('signals', []) if isinstance(s, dict)}
        for key, signal_id in _FIELDS.items():
            signal = signals.get(signal_id, {})
            if signal.get('status') == 'measured':
                values[key] = signal.get('value')
    return {'status': report.get('status', 'partial') if report is not None else 'missing',
            'historical': True, 'checked_at': report.get('checked_at') if report else None,
            'values': values, 'last_error': saved.get('last_error')}


def _timestamp(job: dict) -> float:
    value = job.get('finished_at')
    return value if type(value) in (int, float) and math.isfinite(value) and value > 0 else 0


def _state(job: dict, revision: str, scenario) -> str:
    if job['status'] == 'cancelled':
        return 'partial'
    if job['status'] == 'failed':
        return 'failed'
    if any(key not in job for key in _EVIDENCE_FIELDS):
        return 'unknown'
    return 'clean' if _full_clean(job, revision, scenario) else 'partial'


def build_matrix(scenario, revision: str, devices, jobs, snapshots: dict, *,
                 durable_records=(), storage_status='missing') -> dict:
    """Expose only selected fields; never params, account bindings, logs or errors."""
    by_serial = {}
    for job in jobs:
        if job.get('scenario_key') == scenario.key and job.get('status') in _TERMINAL and _timestamp(job):
            by_serial.setdefault(job.get('serial'), []).append(job)
    for record in durable_records:
        if record['scenario_key'] == scenario.key:
            by_serial.setdefault(record['serial'], []).append({
                **record, 'id': record['job_id'], '_durable_state': device_run_evidence.state(record)})
    rows = []
    for device in devices:
        history = by_serial.get(device.serial, [])
        exact = [j for j in history if revision and j.get('execution_bundle_revision') == revision]
        candidates = exact or history
        last = max(candidates, key=_timestamp, default=None)
        if last is not None:
            # Equal clocks cannot prove ordering: prefer the conservative outcome.
            tied = [j for j in candidates if _timestamp(j) == _timestamp(last)]
            last = max(tied, key=lambda j: device_run_evidence.STATE_PRIORITY[
                j['_durable_state'] if '_durable_state' in j else _state(j, revision, scenario)])
        state = 'untested'
        if exact:
            state = last['_durable_state'] if '_durable_state' in last else _state(last, revision, scenario)
        elif last is not None:
            state = 'needs_recheck' if last.get('execution_bundle_revision') else 'unknown'
        context = _environment_context(last, exact, device.serial, revision, scenario)
        review = _app_version_review(last if exact and state == 'clean' else None,
                                     context['current'], device.serial, revision)
        rows.append({'app_version_review': review, 'environment': context, 'serial': device.serial, 'name': device.name, 'online': device.online,
                     'state': state, 'tested_current': bool(exact),
                     'profile': _profile(snapshots.get(device.serial)),
                     'evidence': {'job_id': last.get('id'), 'finished_at': last['finished_at'],
                                  'status': last['status']} if last else None})
    counts = Counter(row['state'] for row in rows)
    tested = sum(row['tested_current'] for row in rows)
    return {'scenario_key': scenario.key, 'scenario_name': scenario.name,
            'execution_bundle_revision': revision,
            'checked_at': datetime.now(timezone.utc).isoformat(),
            'evidence_scope': 'durable_and_retained_completed_jobs',
            'evidence_storage': storage_status,
            'summary': {'total': len(rows), 'tested': tested, 'untested': len(rows) - tested,
                        'states': dict(counts),
                        'app_updates': sum(row['app_version_review']['state'] == 'changed' for row in rows)}, 'rows': rows}


def _environment_context(last, exact, serial, revision, scenario):
    latest = environment.current(serial)
    combinations = []
    seen = set()
    for job in sorted(exact, key=lambda j: (_timestamp(j), device_run_evidence.STATE_PRIORITY[
            j['_durable_state'] if '_durable_state' in j else _state(j, revision, scenario)]), reverse=True):
        saved = environment.bound(job.get('compatibility_environment'),
                                  job_id=job.get('id'), serial=serial, revision=revision)
        if not saved:
            continue
        for app in saved['apps']:
            before = app['before']
            signature = (app['package'], *(before.get(k) for k in
                         ('android', 'api', 'version_name', 'version_code', 'language', 'system_locale')))
            if signature in seen:
                continue
            seen.add(signature)
            comparison = environment.comparison(app, latest.get(app['package']))
            combinations.append({'package': app['package'], 'tested': before,
                                 'after': app['after'], 'measurement_state': app['status'],
                                 'current_state': comparison, 'job_id': job.get('id'),
                                 'finished_at': job.get('finished_at'),
                                 'run_state': job['_durable_state'] if '_durable_state' in job else _state(job, revision, scenario)})
    return {'current': latest, 'combinations': combinations[:64],
            'state': 'unknown' if not combinations else combinations[0]['current_state']}


def _app_version_review(last, latest, serial, revision):
    """Review the selected clean run only; never borrow older successful evidence."""
    saved = environment.bound(last.get('compatibility_environment'), job_id=last.get('id'),
                              serial=serial, revision=revision) if last else None
    if not saved:
        return {'state': 'unknown', 'apps': []}
    apps = []
    for app in saved['apps']:
        current = latest.get(app['package'])
        state = environment.version_comparison(app, current, finished_at=last['finished_at'])
        fields = ('version_name', 'version_code', 'observed_at')
        apps.append({'package': app['package'], 'state': state,
                     'tested': {key: app['after'].get(key) for key in fields} if app['after'] else None,
                     'current': {key: current.get(key) for key in fields} if current else None})
    states = {app['state'] for app in apps}
    state = next((value for value in ('changed', 'unknown', 'stale', 'same') if value in states), 'unknown')
    return {'state': state, 'apps': apps}
