"""Atomic pause/continue transitions in the task-package database.

No scenario import, device access or queue publication belongs here. The caller
holds Runner._lock while projecting these durable changes into live Jobs.
"""
from __future__ import annotations

import json
import re


TERMINAL = frozenset(('passed', 'failed', 'cancelled', 'unknown'))
INFLIGHT = frozenset(('queued', 'running', 'held', 'cancelling'))
SCOPE_KEYS = ('package_id', 'batch', 'serial', 'bundle_revision')
POLICY = {'version': 1, 'same_failure_limit': 3}


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _scope(value):
    result = {key: value.get(key) for key in SCOPE_KEYS}
    if (any(not isinstance(v, str) or not v or len(v) > 256 for v in result.values())
            or not re.fullmatch('[0-9a-f]{64}', result['bundle_revision'])):
        raise ValueError('Некорректная сохранённая группа паузы.')
    return result


def _never_started(item):
    return (item.get('status') in ('queued', 'parked')
            and item.get('phase') == item.get('status')
            and item.get('scenario_entered') is False)


def _failure(value):
    if not isinstance(value, dict):
        return None
    signature, step, kind = (value.get(k) for k in ('signature', 'step_index', 'error_kind'))
    if (not isinstance(signature, str) or not re.fullmatch('[0-9a-f]{24}', signature)
            or type(step) is not int or step < 0
            or not isinstance(kind, str) or not re.fullmatch('[a-zA-Z0-9_-]{1,64}', kind)):
        return None
    return {'signature': signature, 'step_index': step, 'error_kind': kind}


class PackageSeriesStore:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def initialize(db):
        db.execute('''CREATE TABLE IF NOT EXISTS series_guards (
            package_id TEXT NOT NULL, batch TEXT NOT NULL, serial TEXT NOT NULL,
            bundle_revision TEXT NOT NULL, data TEXT NOT NULL,
            PRIMARY KEY(package_id,batch,serial,bundle_revision))''')
        db.execute('''CREATE TABLE IF NOT EXISTS series_commands (
            command_id TEXT PRIMARY KEY, package_id TEXT NOT NULL, scope TEXT NOT NULL)''')

    @staticmethod
    def _write_attempt(db, item):
        db.execute('UPDATE attempts SET data=? WHERE job_id=?', (_encoded(item), item['job_id']))

    @staticmethod
    def _write_guard(db, guard):
        scope = _scope(guard)
        db.execute('INSERT OR REPLACE INTO series_guards VALUES(?,?,?,?,?)',
                   (*scope.values(), _encoded(guard)))

    @staticmethod
    def _guard(db, scope):
        scope = _scope(scope)
        row = db.execute('SELECT data FROM series_guards WHERE package_id=? AND batch=? AND serial=? AND bundle_revision=?',
                         tuple(scope.values())).fetchone()
        if row is None:
            raise ValueError('Нет сохранённого ограничителя серии: запуск заблокирован.')
        guard = json.loads(row[0])
        if (_scope(guard) != scope or guard.get('state') not in ('armed', 'paused')
                or type(guard.get('generation')) is not int or guard['generation'] < 0
                or type(guard.get('count')) is not int or not 0 <= guard['count'] <= 3):
            raise ValueError('Повреждён ограничитель серии: запуск заблокирован.')
        return guard

    @staticmethod
    def _attempt(db, job_id):
        row = db.execute('SELECT package_id,data FROM attempts WHERE job_id=?', (job_id,)).fetchone()
        if row is None:
            raise ValueError('Нет сохранённой попытки строки: запуск заблокирован.')
        return row[0], json.loads(row[1])

    @staticmethod
    def _item_scope(db, package_id, item):
        if 'series_protocol' not in item:
            return None
        row = db.execute('SELECT manifest FROM packages WHERE id=?', (package_id,)).fetchone()
        manifest = json.loads(row[0]) if row else {}
        accepted = next((r for r in manifest.get('rows', []) if r.get('row_id') == item.get('row_id')), {})
        scope = _scope(dict(item, package_id=package_id))
        if (type(item.get('series_protocol')) is not int or item['series_protocol'] != 1
                or manifest.get('failure_pause') != POLICY
                or scope['serial'] != accepted.get('serial')
                or scope['bundle_revision'] != manifest.get('execution_bundle_revision')
                or type(item.get('queue_ordinal')) is not int or item['queue_ordinal'] < 0):
            raise ValueError('Нельзя подтвердить сохранённую очередь серии.')
        return scope

    def register(self, db, manifest, attempts):
        """Called by claim in its existing transaction, before attempt INSERTs."""
        policy = manifest.get('failure_pause')
        if policy is None:
            if any('series_protocol' in item for item in attempts):
                raise ValueError('Протокол серии требует принятой настройки пакета.')
            return
        if policy != POLICY or type(policy.get('version')) is not int or type(policy.get('same_failure_limit')) is not int:
            raise ValueError('Неподдерживаемая настройка паузы серии.')
        rows = {r['row_id']: r for r in manifest['rows']}
        batch_next = {}
        for raw, in db.execute('SELECT data FROM attempts WHERE package_id=?', (manifest['package_id'],)):
            old = json.loads(raw)
            if type(old.get('queue_ordinal')) is int:
                batch_next[old['batch']] = max(batch_next.get(old['batch'], 0), old['queue_ordinal'] + 1)
        for item in attempts:
            row = rows.get(item['row_id'], {})
            scope = _scope({'package_id': manifest['package_id'], 'batch': item['batch'],
                            'serial': row.get('serial'), 'bundle_revision': manifest.get('execution_bundle_revision')})
            if (not _never_started(item) or item['status'] != 'queued'
                    or any(key in item and item[key] != scope[key] for key in ('serial', 'bundle_revision'))):
                raise ValueError('Попытка не соответствует принятой строке пакета.')
            ordinal = batch_next.get(item['batch'], 0)
            batch_next[item['batch']] = ordinal + 1
            item.update(series_protocol=1, serial=scope['serial'], bundle_revision=scope['bundle_revision'], queue_ordinal=ordinal)
            found = db.execute('SELECT 1 FROM series_guards WHERE package_id=? AND batch=? AND serial=? AND bundle_revision=?', tuple(scope.values())).fetchone()
            if not found:
                self._write_guard(db, dict(scope, state='armed', reason='', generation=0,
                                          signature='', count=0, step_index=None, error_kind='', last_job_id=''))
            elif self._guard(db, scope)['state'] != 'armed':
                raise ValueError('Нельзя добавлять новые попытки в приостановленную серию.')

    def _items(self, db, scope):
        items = []
        for raw, in db.execute('SELECT data FROM attempts WHERE package_id=?', (scope['package_id'],)):
            item = json.loads(raw)
            if all(item.get(k) == scope[k] for k in ('batch', 'serial', 'bundle_revision')):
                if self._item_scope(db, scope['package_id'], item) != scope:
                    raise ValueError('Повреждена принадлежность попытки серии.')
                items.append(item)
        return sorted(items, key=lambda item: item['queue_ordinal'])

    def _park(self, db, scope, reason):
        guard = self._guard(db, scope)
        if guard['state'] != 'paused':
            guard.update(state='paused', reason=reason, generation=guard['generation'] + 1)
        parked = []
        for item in self._items(db, scope):
            if _never_started(item):
                item.update(status='parked', phase='parked')
                self._write_attempt(db, item)
                parked.append(item['job_id'])
        self._write_guard(db, guard)
        return {'parked_job_ids': parked, 'guard': guard}

    def park_scope(self, scope, reason):
        if reason not in ('delivery_failed', 'storage_error', 'restart', 'repeat_failure'):
            raise ValueError('Некорректная причина паузы.')
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            return self._park(db, _scope(scope), reason)

    def begin_attempt(self, job_id):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            pid, item = self._attempt(db, job_id)
            scope = self._item_scope(db, pid, item)
            guard = self._guard(db, scope) if scope else None
            cancelled = db.execute('SELECT cancelled FROM packages WHERE id=?', (pid,)).fetchone()[0]
            if cancelled or item.get('status') in TERMINAL or not _never_started(item):
                return {'decision': 'closed', 'attempt': item, 'guard': guard}
            if item['status'] == 'parked' or (guard and guard['state'] == 'paused'):
                item.update(status='parked', phase='parked')
                self._write_attempt(db, item)
                return {'decision': 'parked', 'attempt': item, 'guard': guard}
            item.update(status='running', phase='preparing')
            self._write_attempt(db, item)
            return {'decision': 'start', 'attempt': item, 'guard': guard}

    def finish_attempt(self, job_id, transform, failure=None):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            pid, item = self._attempt(db, job_id)
            scope = self._item_scope(db, pid, item)
            guard = self._guard(db, scope) if scope else None
            if item.get('status') in TERMINAL:
                return {'changed': False, 'parked_job_ids': [], 'guard': guard}
            started = not _never_started(item)
            entered = item.get('scenario_entered') is True
            identity = {key: item.get(key) for key in ('job_id', 'row_id', 'attempt', 'batch', 'series_protocol', 'serial', 'bundle_revision', 'queue_ordinal')}
            transform(item)
            if item.get('status') not in TERMINAL or any(item.get(k) != v for k, v in identity.items()):
                raise ValueError('Некорректное завершение сохранённой попытки.')
            self._write_attempt(db, item)
            parked = []
            if guard and started and guard['state'] == 'armed':
                proof = _failure(failure) if item['status'] == 'failed' and entered else None
                if proof:
                    count = guard['count'] + 1 if guard['signature'] == proof['signature'] else 1
                    guard.update(proof, count=count, last_job_id=job_id)
                else:
                    guard.update(signature='', count=0, step_index=None, error_kind='', last_job_id=job_id)
                self._write_guard(db, guard)
                if guard['count'] >= 3:
                    result = self._park(db, scope, 'repeat_failure')
                    guard, parked = result['guard'], result['parked_job_ids']
            return {'changed': True, 'parked_job_ids': parked, 'guard': guard}

    def continue_scope(self, scope, revision, expected_generation, command_id, fingerprint, response):
        scope = _scope(scope)
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            prior = db.execute('SELECT fingerprint,response,package_id FROM commands WHERE id=?', (command_id,)).fetchone()
            if prior:
                marker = db.execute('SELECT package_id,scope FROM series_commands WHERE command_id=?', (command_id,)).fetchone()
                if (prior[0] != fingerprint or prior[2] != scope['package_id'] or not marker
                        or marker[0] != scope['package_id'] or json.loads(marker[1]) != scope):
                    raise ValueError('Этот command_id уже использован для другого запроса.')
                return {'replayed': True, 'response': json.loads(prior[1]), 'job_ids': [], 'guard': self._guard(db, scope)}
            package = db.execute('SELECT revision,cancelled FROM packages WHERE id=?', (scope['package_id'],)).fetchone()
            guard = self._guard(db, scope)
            if (not package or package[0] != revision or package[1]
                    or type(expected_generation) is not int or guard['generation'] != expected_generation or guard['state'] != 'paused'):
                raise ValueError('Пауза изменилась или пакет отменён. Обновите результаты.')
            items = [item for item in self._items(db, scope) if _never_started(item) and item['status'] == 'parked']
            if not items:
                raise ValueError('Нет не начатых заданий для продолжения.')
            for item in items:
                item.update(status='queued', phase='queued')
                self._write_attempt(db, item)
            guard.update(state='armed', reason='', signature='', count=0, step_index=None, error_kind='', last_job_id='')
            self._write_guard(db, guard)
            db.execute('INSERT INTO commands(id,fingerprint,response,package_id) VALUES(?,?,?,?)',
                       (command_id, fingerprint, _encoded(response), scope['package_id']))
            db.execute('INSERT INTO series_commands VALUES(?,?,?)', (command_id, scope['package_id'], _encoded(scope)))
            return {'replayed': False, 'response': response, 'job_ids': [item['job_id'] for item in items], 'guard': guard}

    def receipt(self, package_id, command_id):
        """Only a Continue receipt, never an accept/cancel/reconcile command."""
        with self.store.connect() as db:
            row = db.execute('''SELECT c.response FROM commands c JOIN series_commands s ON s.command_id=c.id
                WHERE c.id=? AND c.package_id=? AND s.package_id=?''', (command_id, package_id, package_id)).fetchone()
            return json.loads(row[0]) if row else None

    def cancel_pending(self, db, package_id):
        for raw, in db.execute('SELECT data FROM attempts WHERE package_id=?', (package_id,)).fetchall():
            item = json.loads(raw)
            if 'series_protocol' in item and _never_started(item):
                self._item_scope(db, package_id, item)
                item.update(status='cancelled', phase='terminal', clean_trial=False, error='', outcome_evidence='not_observed')
                self._write_attempt(db, item)

    def recover(self, db):
        """Startup only: never imports code, returns or publishes runnable jobs."""
        scopes = {}
        for pid, raw in db.execute('SELECT package_id,data FROM attempts').fetchall():
            item = json.loads(raw)
            if item.get('status') not in INFLIGHT and item.get('status') != 'parked':
                continue
            scope = self._item_scope(db, pid, item)
            if scope:
                self._guard(db, scope)
            cancelled = db.execute('SELECT cancelled FROM packages WHERE id=?', (pid,)).fetchone()[0]
            if scope and _never_started(item):
                if cancelled:
                    item.update(status='cancelled', phase='terminal', clean_trial=False, error='', outcome_evidence='not_observed')
                    self._write_attempt(db, item)
                else:
                    scopes[tuple(scope.values())] = scope
                continue
            item.update(status='unknown', phase='interrupted', clean_trial=False,
                        error='Сервер перезапущен: исход попытки неизвестен.', outcome_evidence='needs_review')
            self._write_attempt(db, item)
        for scope in scopes.values():
            self._park(db, scope, 'restart')

    def guards(self, package_id):
        with self.store.connect() as db:
            return [self._guard(db, dict(zip(SCOPE_KEYS, row))) for row in db.execute(
                'SELECT package_id,batch,serial,bundle_revision FROM series_guards WHERE package_id=? ORDER BY rowid', (package_id,)).fetchall()]

    def inventory(self):
        with self.store.connect() as db:
            result = []
            for pid, revision, raw in db.execute('SELECT a.package_id,p.revision,a.data FROM attempts a JOIN packages p ON p.id=a.package_id ORDER BY a.rowid'):
                item = json.loads(raw)
                if item.get('status') != 'parked':
                    continue
                scope = self._item_scope(db, pid, item)
                if not scope or not _never_started(item) or self._guard(db, scope)['state'] != 'paused':
                    raise ValueError('Нельзя подтвердить сохранённый остаток серии.')
                result.append({'package_id': pid, 'manifest_revision': revision, 'attempt': item})
            return sorted(result, key=lambda row: (row['package_id'], row['attempt']['batch'], row['attempt']['queue_ordinal']))
