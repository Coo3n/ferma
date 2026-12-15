"""Read-only estimates from retained runs, never an admission or scheduling rule."""
from __future__ import annotations

from collections import defaultdict
import json
import math
import statistics
import time

MIN_SAMPLES = 3
MAX_SAMPLES = 30
FINISHED = {'passed', 'failed', 'cancelled'}
ACTIVE = {'queued', 'running', 'held', 'cancelling'}


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _identity(job):
    # Keep parameters/account values strictly inside the estimator. Never return
    # this key (or even its hash): params may contain credentials.
    if not job.get('scenario_key') or not job.get('execution_bundle_revision'):
        return None
    if job.get('start_step', 0) != 0 or job.get('stop_step') is not None:
        return None
    try:
        settings = json.dumps([job.get('params', {}), job.get('speed', 1),
                               job.get('step_shots', False), job.get('account_bindings')],
                              sort_keys=True, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        return None
    return (job.get('serial'), job['scenario_key'], job['execution_bundle_revision'],
            job.get('execution_revision', ''), settings)


def _clean_sample(job):
    if (job.get('status') != 'passed' or job.get('operator_actions') != []
            or job.get('review_flags') != [] or job.get('degraded')):
        return False
    total, timeline = job.get('step_total'), job.get('timeline')
    if not isinstance(total, int) or total < 0 or not isinstance(timeline, list):
        return False
    if any(not isinstance(t, dict) or t.get('degraded') or t.get('status') != 'ok' for t in timeline):
        return False
    if job.get('recorded') not in (True, False) or (job.get('recorded') and total == 0):
        return False
    if total and {t.get('i') for t in timeline} != set(range(total)):
        return False
    return True


def _range(values):
    return dict(seconds=round(statistics.median(values), 1),
                low_seconds=round(min(values), 1), high_seconds=round(max(values), 1))


def _aggregate(estimates, operation):
    return {key: round(operation(e[key] for e in estimates), 1)
            for key in ('seconds', 'low_seconds', 'high_seconds')}


def _recent(jobs, now):
    samples = defaultdict(list)
    for job in jobs:
        if not _clean_sample(job):
            continue
        key = _identity(job)
        start, finish = job.get('started_at'), job.get('finished_at')
        if key and _number(start) and _number(finish) and 0 < start < finish <= now:
            samples[key].append((finish, finish - start))
    return {key: [v for _, v in sorted(values, reverse=True)[:MAX_SAMPLES]]
              for key, values in samples.items()}


def forecast(jobs: list[dict], devices: list[dict], *, now: float | None = None,
             preview: dict | None = None) -> dict:
    """Sum remaining durations per phone; phones operate in parallel.

    Successful full runs without manual/degraded execution are comparable only
    on the same phone, immutable bundle, inputs and execution settings. Bounds
    are observed min/max, NOT a confidence interval or promised finish time.
    """
    now = time.time() if now is None else now
    recent = _recent(jobs, now)
    pending = defaultdict(list)
    for job in jobs:
        if job.get('status') not in FINISHED:
            pending[job.get('serial', '')].append(job)
    by_serial = {d['serial']: d for d in devices}
    rows = []
    for serial in sorted(set(by_serial) | set(pending)):
        device = by_serial.get(serial, {})
        work = pending.get(serial, [])
        dispatchable = [j for j in work if j.get('status') != 'parked']
        parked = len(work) - len(dispatchable)
        running = [j for j in dispatchable if j.get('status') != 'queued']
        reason = ''
        state = 'busy' if running else 'queued' if dispatchable else 'parked' if parked else 'idle'
        if not device or device.get('state') not in ('device', 'offline', 'unauthorized'):
            state, reason = 'unknown', 'Состояние телефона неизвестно'
        elif device.get('state') != 'device':
            state, reason = 'offline', 'Телефон недоступен'
        elif not device.get('enabled', True) or device.get('rest'):
            state, reason = 'blocked', 'Телефон выведен из работы или отдыхает'
        elif device.get('power_observation_error'):
            state, reason = 'blocked', 'Не удалось проверить заряд и температуру'
        elif device.get('busy_action'):
            state, reason = 'blocked', 'Телефон занят другим действием'
        elif any(j.get('status') == 'held' for j in work):
            state, reason = 'held', 'Запуск ждёт решения оператора'
        elif any(j.get('status') == 'cancelling' for j in work):
            state, reason = 'cancelling', 'Остановка ещё не завершена'
        elif (any(j.get('status') not in ACTIVE for j in dispatchable) or len(running) > 1
              or (device.get('busy_job') and not any(j.get('id') == device['busy_job'] for j in running))):
            state, reason = 'unknown', 'Нет согласованных данных о текущем запуске'
        details = []
        for job in work:
            values = recent.get(_identity(job), [])
            estimate = _range(values) if len(values) >= MIN_SAMPLES else None
            job_reason = 'Недостаточно сопоставимых завершённых запусков' if estimate is None else ''
            if estimate and job.get('status') == 'running':
                start = job.get('started_at')
                elapsed = now - start if _number(start) else -1
                if elapsed < 0 or elapsed >= estimate['seconds']:
                    estimate, job_reason = None, 'Запуск длится дольше типичного по истории или время начала неизвестно'
                else:
                    estimate = {k: round(max(0, v - elapsed), 1) for k, v in estimate.items()}
            if job.get('operator_actions') or job.get('review_flags'):
                estimate, job_reason = None, 'Ход запуска изменён вручную или содержит предупреждения'
            if reason:
                estimate, job_reason = None, reason
            if job.get('status') == 'parked':
                estimate, job_reason = None, 'Серия на паузе; запуск ещё не начинался'
            details.append({'id': job.get('id', ''), 'scenario_name': job.get('scenario_name') or job.get('scenario_key', ''),
                            'status': job.get('status', 'unknown'), 'sample_count': len(values),
                            'observed_duration': _range(values) if values else None,
                            'eta': estimate, 'reason': job_reason})
        estimates = [j['eta'] for j in details if j['status'] != 'parked']
        eta = _aggregate(estimates, sum) if estimates and all(estimates) and not reason else None
        rows.append({'serial': serial, 'name': device.get('name') or serial, 'state': state,
                     'blocked': bool(reason), 'reason': reason, 'waiting': sum(j.get('status') == 'queued' for j in work),
                     'active': len(running), 'parked': parked, 'eta': eta, 'jobs': details})
    if preview is not None:
        # The existing queue drains independently of the unsubmitted run.
        # Return neither historical job titles nor the comparison key.
        estimates = []
        for row in rows:
            serial = row['serial']
            candidate = preview.get(serial)
            values = recent.get(_identity(candidate), []) if candidate else []
            clear = row['state'] in ('idle', 'parked')
            waiting = 0 if clear else (row['eta'] or {}).get('seconds')
            estimates.append(dict(serial=serial, state=row['state'], waiting_seconds=waiting,
                                  seconds=_range(values)['seconds'] if len(values) >= MIN_SAMPLES else None,
                                  sample_count=len(values), reason=row['reason']))
        return dict(checked_at=now, minimum_samples=MIN_SAMPLES, devices=estimates)
    relevant = [r for r in rows if any(j['status'] != 'parked' for j in r['jobs']) or by_serial.get(r['serial'], {}).get('busy_job')
                or by_serial.get(r['serial'], {}).get('busy_action')]
    estimates = [r['eta'] for r in relevant]
    return {'basis': 'retained_clean_runs', 'checked_at': now, 'minimum_samples': MIN_SAMPLES,
            'maximum_samples': MAX_SAMPLES, 'waiting': sum(r['waiting'] for r in rows),
            'active': sum(r['active'] for r in rows), 'parked': sum(r['parked'] for r in rows),
            'blocked_devices': sum(r['blocked'] for r in rows),
            'eta': _aggregate(estimates, max) if estimates and all(estimates) else None,
            'devices': rows}
