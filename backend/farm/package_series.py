"""Package series orchestration; durable transitions live in series_store.

Reading/hydrating/continuing uses accepted data only. Executable imports happen
after the individual attempt's durable preparing barrier, never in Continue.
"""
from __future__ import annotations

import copy
import hashlib
import logging
import re
import time

from .devices.registry import registry
from .devices.runner import Job, PARKED
from .package_series_preflight import check_row
from .package_series_store import POLICY, SCOPE_KEYS, TERMINAL
from .task_assets import AssetError
from .task_package_store import encoded


log = logging.getLogger(__name__)


class SeriesRejected(ValueError):
    def __init__(self, message, status=409, *, command_consumed=False):
        super().__init__(message)
        self.status = status
        self.command_consumed = command_consumed


class PackageSeries:
    def __init__(self, service):
        self.service = service
        self.blocked = set()
        self.enabled_packages = set()

    @staticmethod
    def policy(value):
        if value is None:
            return None
        if (not isinstance(value, dict) or value != POLICY
                or type(value.get('version')) is not int or type(value.get('same_failure_limit')) is not int):
            raise ValueError('Поддерживается пауза после 3 одинаковых ошибок подряд.')
        return dict(POLICY)

    @staticmethod
    def scope(job):
        return {'package_id': job.task_package_id, 'batch': job.batch, 'serial': job.serial,
                'bundle_revision': getattr(job._scenario, 'execution_bundle_revision', job._package_bundle_revision)}

    @staticmethod
    def key(scope):
        return tuple(scope[k] for k in SCOPE_KEYS)

    def make_job(self, manifest, attempt):
        row = next(r for r in manifest['rows'] if r['row_id'] == attempt['row_id'])
        if row['serial'] != attempt['serial'] or manifest['execution_bundle_revision'] != attempt['bundle_revision']:
            raise ValueError('Сохранённое задание не соответствует принятому пакету.')
        dev = registry.get(row['serial'])
        return Job(id=attempt['job_id'], scenario_key=manifest['scenario'],
                   scenario_name=manifest.get('scenario_name', manifest['scenario']), serial=row['serial'],
                   device_name=getattr(dev, 'name', row['serial']), params=copy.deepcopy(row['params']),
                   status=PARKED, created_at=manifest['created_at'], batch=attempt['batch'],
                   account_bindings=copy.deepcopy(row['account_bindings']),
                   account_platforms=copy.deepcopy(manifest.get('series_contract', {}).get('account_platforms')),
                   task_package_id=manifest['package_id'], task_row_id=row['row_id'], task_attempt=attempt['attempt'],
                   _package_execution_revision=manifest['execution_revision'],
                   _package_bundle_revision=manifest['execution_bundle_revision'], _package_service=self.service)

    def hydrate(self):
        service = self.service
        with service.lock:
            manifests, jobs = {}, []
            for entry in service.store.series.inventory():
                pid = entry['package_id']
                if pid not in manifests:
                    manifests[pid] = service.store.get(pid)[0]
                    self.enabled_packages.add(pid)
                jobs.append(self.make_job(manifests[pid], entry['attempt']))
            if jobs:
                service.runner.restore_parked(jobs)

    def project_parked(self, job_ids):
        for jid in job_ids:
            live = self.service.runner.get(jid)
            if live is not None and live.status == 'queued':
                live.status = PARKED

    def block(self, job):
        """Latch before returning from a failed terminal write to the worker."""
        scope = self.scope(job)
        self.blocked.add(self.key(scope))
        self.project_parked([other.id for other in self.service.runner.jobs.values()
                            if self.scope(other) == scope and other.status == 'queued'])
        try:
            self.service.store.series.park_scope(scope, 'storage_error')
        except Exception:
            # The in-memory gate is authoritative while storage is unavailable;
            # restart converts accepted never-started work to parked again.
            log.exception('Could not persist blocked package series')

    def before_job(self, job):
        if self.key(self.scope(job)) in self.blocked:
            job.status = PARKED
            return 'parked'
        result = self.service.store.series.begin_attempt(job.id)
        if result['decision'] != 'start':
            if result['decision'] == 'parked':
                job.status = PARKED
            elif (result['attempt'].get('job_id') == job.id
                  and result['attempt'].get('status') in TERMINAL):
                # Cancellation may have committed before its live projection.
                # Preserve the exact durable outcome and release admission;
                # do not deliver another terminal callback or execute this ID.
                job.status = result['attempt']['status']
                job.error = result['attempt'].get('error', '')
            return result['decision']
        if job._scenario is None:
            # Arbitrary accepted Python can have top-level effects on import.
            # The durable preparing barrier above owns this exact attempt first.
            try:
                manifest = self.service.store.get(job.task_package_id)[0]
                job._scenario = self.service._execution_snapshot(manifest)
            except Exception:
                job.status = 'unknown'
                job.finished_at = time.time()
                job.error = 'Не удалось восстановить принятую версию. Исход подготовки неизвестен; попытка не будет повторена.'
                try:
                    self.service.job_done(job)
                except Exception:
                    log.exception('Could not persist unknown package preparation')
                return 'closed'
        return 'start'

    @staticmethod
    def selected(attempts, scope):
        return sorted([a for a in attempts if all(a.get(k) == scope[k] for k in ('batch', 'serial', 'bundle_revision'))
                       and a.get('status') == 'parked' and a.get('phase') == 'parked' and a.get('scenario_entered') is False],
                      key=lambda a: a['queue_ordinal'])

    def blocked_reason(self, manifest, scope, selected, cancelled, snapshot_available, snapshot_error):
        if cancelled:
            return 'Пакет отменён.'
        if self.key(scope) in self.blocked:
            return 'Не удалось сохранить результат. Перезапустите сервер и проверьте неизвестную попытку.'
        if not selected:
            return 'Нет не начатых заданий для продолжения.'
        if not snapshot_available:
            return snapshot_error or 'Принятая версия сценария недоступна.'
        if (not self.service._descriptor_matches(manifest)
                or not self.service.bundle_store.available(manifest['package_id'], manifest['execution_snapshot'])):
            return 'Сохранённая версия сценария отсутствует или повреждена. Продолжение заблокировано.'
        rows = {r['row_id']: r for r in manifest['rows']}
        for attempt in selected:
            errors, _ = check_row(manifest.get('series_contract'), rows[attempt['row_id']])
            if errors:
                return errors[0]['message']
        return ''

    def projection(self, manifest, attempts, cancelled, snapshot_available, snapshot_error):
        result = []
        for guard in self.service.store.series.guards(manifest['package_id']):
            scope = {k: guard[k] for k in SCOPE_KEYS}
            selected = self.selected(attempts, scope)
            latched = self.key(scope) in self.blocked
            # A failed durable write can leave queued rows while their live
            # reservations are parked. Do not describe those as runnable work.
            live_parked = {j.id for j in self.service.runner.jobs.values()
                           if j.status == PARKED and self.scope(j) == scope}
            count = len(live_parked | {a['job_id'] for a in selected})
            reason = self.blocked_reason(manifest, scope, selected, cancelled, snapshot_available, snapshot_error)
            dev = registry.get(scope['serial'])
            result.append({'scope': scope, 'generation': guard['generation'],
                           'state': 'paused' if latched else guard['state'],
                           'reason': 'storage_error' if latched else guard['reason'],
                           'confirmed_failure_count': guard['count'], 'parked_count': count,
                           'last_job_id': guard['last_job_id'], 'device_name': getattr(dev, 'name', scope['serial']),
                           'can_continue': guard['state'] == 'paused' and not reason, 'blocked_reason': reason})
        return result

    def continue_(self, pid, payload):
        service = self.service
        with service.lock:
            cid = payload.get('command_id')
            if not isinstance(cid, str) or not re.fullmatch('[A-Za-z0-9_-]{1,100}', cid):
                raise SeriesRejected('Нужен уникальный command_id (до 100 символов).', 400)
            fingerprint = hashlib.sha256(encoded({'scope': pid + '/series-continue', 'payload': payload}).encode()).hexdigest()
            try:
                prior = service.store.command(cid, fingerprint)
            except ValueError:
                raise SeriesRejected('Этот command_id уже использован для другого запроса.', command_consumed=True) from None
            if prior is not None:
                receipt = service.store.series.receipt(pid, cid)
                if receipt is None:
                    raise SeriesRejected('Этот command_id относится к другой команде.', command_consumed=True)
                return receipt
            scope = payload.get('scope')
            if (not isinstance(scope, dict) or set(scope) != set(SCOPE_KEYS) or scope.get('package_id') != pid
                    or any(not isinstance(scope.get(k), str) or not scope[k] or len(scope[k]) > 256 for k in SCOPE_KEYS)
                    or not re.fullmatch('[0-9a-f]{64}', scope['bundle_revision'])
                    or type(payload.get('expected_generation')) is not int):
                raise SeriesRejected('Некорректная группа или поколение паузы.', 400)
            stored = service.store.get(pid)
            if stored is None:
                raise SeriesRejected('Пакет не найден.', 404)
            manifest, revision, cancelled, attempts = stored
            if payload.get('manifest_revision') != revision or manifest.get('failure_pause') != POLICY:
                raise SeriesRejected('Версия пакета изменилась или пауза серии не подключена.')
            guard = next((g for g in service.store.series.guards(pid) if all(g[k] == scope[k] for k in SCOPE_KEYS)), None)
            if guard is None or guard['state'] != 'paused' or guard['generation'] != payload['expected_generation']:
                raise SeriesRejected('Пауза изменилась. Обновите результаты.')
            selected = self.selected(attempts, scope)
            state, error = service._snapshot_status(manifest)
            reason = self.blocked_reason(manifest, scope, selected, cancelled, state in ('available', 'restorable'), error)
            if reason:
                raise SeriesRejected(reason)
            from .task_packages import MAX_PACKAGE_COMMANDS
            if service.store.command_count(pid) >= MAX_PACKAGE_COMMANDS - 1:
                raise SeriesRejected('Достигнут лимит команд пакета; доступна отмена.')
            rows = {r['row_id']: r for r in manifest['rows']}
            checked_files = set()
            for attempt in selected:
                for attachment in rows[attempt['row_id']].get('files', []):
                    if attachment['id'] not in checked_files:
                        try:
                            with service.assets.verified(attachment):
                                pass
                        except AssetError as exc:
                            raise SeriesRejected(str(exc)) from None
                        checked_files.add(attachment['id'])
            jobs = [self.make_job(manifest, attempt) for attempt in selected]
            response = {'package_id': pid, 'manifest_revision': revision, 'scope': dict(scope),
                        'generation': payload['expected_generation'], 'job_ids': [j.id for j in jobs]}
            result = None
            def claim():
                nonlocal result
                result = service.store.series.continue_scope(scope, revision, payload['expected_generation'], cid, fingerprint, response)
                return not result['replayed']
            def delivery_error():
                try:
                    service.store.series.park_scope(scope, 'delivery_failed')
                except Exception:
                    self.blocked.add(self.key(scope))
                    raise
            try:
                service.runner.continue_parked(jobs, claim, delivery_error)
            except ValueError as exc:
                if result is None:
                    raise SeriesRejected(str(exc)) from None
                raise OSError('Команда принята, результат доставки требует проверки квитанции.') from exc
            return result['response']
