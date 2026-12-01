"""One read-only fleet queue per process; individual reports use existing history.

The queue is ephemeral (last three batches, at most 500 phones each). It never
installs or opens an app. The injected single-device runner owns ADB limits and
persistence, so manual and fleet checks share the same two collection slots.
"""
from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timezone
from threading import RLock, Thread
from uuid import uuid4

from fastapi import HTTPException

MAX_DEVICES = 500
MAX_JOBS = 3
ACTIVE = {'running', 'cancelling'}
ROW_STATES = ('queued', 'running', 'completed', 'error', 'skipped', 'cancelled')
ERRORS = {
    'offline': 'Телефон не в сети.',
    'not_found': 'Телефон удалён из списка устройств.',
    'busy': 'Другие проверки заняли доступные слоты. Повторите пакет позже.',
    'read_error': 'Не удалось прочитать данные телефона.',
}


def now():
    return datetime.now(timezone.utc).isoformat()


class FleetDiagnostics:
    def __init__(self, devices, diagnose):
        self._devices = devices
        self._diagnose = diagnose
        self._lock = RLock()
        self._jobs = OrderedDict()

    def _snapshot(self, job):
        data = deepcopy(job)
        data['counts'] = {state: sum(row['status'] == state for row in data['devices'])
                          for state in ROW_STATES}
        data['total'] = len(data['devices'])
        data['finished'] = sum(data['counts'][s] for s in ('completed', 'error', 'skipped', 'cancelled'))
        return data

    def overview(self):
        with self._lock:
            devices = self._devices()
            latest = next(reversed(self._jobs.values()), None)
            return {'scope': {'total': len(devices), 'online': sum(bool(d.online) for d in devices),
                              'offline': sum(not d.online for d in devices), 'limit': MAX_DEVICES},
                    'job': self._snapshot(latest) if latest else None,
                    'history_retention': 'Последние 3 пакета до перезапуска сервера. Отчёты телефонов сохраняются отдельно.'}

    def start(self):
        with self._lock:
            if any(j['status'] in ACTIVE for j in self._jobs.values()):
                raise HTTPException(409, 'Массовая проверка уже выполняется. Откройте её прогресс.')
            devices = self._devices()
            if len(devices) > MAX_DEVICES:
                raise HTTPException(422, f'В списке больше {MAX_DEVICES} телефонов. Пакет не запущен.')
            job = {'id': uuid4().hex, 'status': 'running', 'created_at': now(), 'finished_at': None,
                   'devices': [{'serial': d.serial, 'name': str(d.name), 'online_at_start': bool(d.online),
                                'status': 'queued' if d.online else 'skipped', 'summary': None,
                                'error_code': None if d.online else 'offline',
                                'error': None if d.online else ERRORS['offline'],
                                'report_id': None, 'history_saved': None, 'checked_at': None}
                               for d in devices]}
            self._jobs[job['id']] = job
            while len(self._jobs) > MAX_JOBS:
                self._jobs.popitem(last=False)
            try:
                Thread(target=self._run, args=(job['id'],), daemon=True,
                       name='fleet-diagnostics').start()
            except RuntimeError:
                del self._jobs[job['id']]
                raise HTTPException(503, 'Не удалось запустить очередь проверок.') from None
            return self._snapshot(job)

    def get(self, job_id):
        with self._lock:
            if job_id not in self._jobs:
                raise HTTPException(404, 'Пакет не найден или уже удалён из памяти. Отчёты доступны в истории телефонов.')
            return self._snapshot(self._jobs[job_id])

    def cancel(self, job_id):
        with self._lock:
            self.get(job_id)
            job = self._jobs[job_id]
            if job['status'] in ACTIVE:
                job['status'] = 'cancelling'
                for row in job['devices']:
                    if row['status'] == 'queued':
                        row['status'] = 'cancelled'
            return self._snapshot(job)

    def _run(self, job_id):
        job = self._jobs[job_id]
        # Exactly one worker: at most one read from this queue is in flight.
        for row in job['devices']:
            with self._lock:
                if row['status'] != 'queued':
                    continue
                row['status'] = 'running'
            try:
                report = self._diagnose(row['serial'])
                history = report.get('history', {})
                result = {'status': 'completed', 'summary': deepcopy(report.get('summary', {})),
                          'checked_at': report.get('checked_at'), 'history_saved': bool(history.get('saved')),
                          'report_id': history.get('report_id') if history.get('saved') else None}
            except Exception as exc:
                # No raw ADB/server exception text in progress or HTML.
                code = {404: 'not_found', 409: 'offline', 429: 'busy'}.get(
                    exc.status_code if isinstance(exc, HTTPException) else None, 'read_error')
                result = {'status': 'error', 'error_code': code, 'error': ERRORS[code]}
            with self._lock:
                row.update(result)
        with self._lock:
            job['status'] = 'cancelled' if job['status'] == 'cancelling' else 'completed'
            job['finished_at'] = now()
