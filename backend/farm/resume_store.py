"""Durable facts for a future, deliberately limited linear-scenario resume flow.

This store does NOT verify device context, archive executable bytes, or execute
jobs. Trusted instrumentation supplies evidence references, never secrets.
Integration must call recover_interrupted() once at exclusive server startup,
before starting workers; constructing another store is not a server restart.
Only a fresh claim may enqueue, and only a successful begin_attempt may start.
Neither receipts nor persisted state are reusable dispatch permissions.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import uuid


class ResumeError(ValueError):
    """Continuation refused; never fall back to a fresh execution."""


_SCHEMA = {
    'sources': 'CREATE TABLE sources (id TEXT PRIMARY KEY, identity TEXT NOT NULL)',
    'actions': '''CREATE TABLE actions (source_id TEXT NOT NULL, step INTEGER NOT NULL,
        state TEXT NOT NULL, evidence TEXT NOT NULL, PRIMARY KEY(source_id,step))''',
    'checkpoints': '''CREATE TABLE checkpoints (id TEXT PRIMARY KEY, source_id TEXT NOT NULL,
        boundary INTEGER NOT NULL, context_digest TEXT NOT NULL, facts_digest TEXT NOT NULL,
        UNIQUE(source_id,boundary))''',
    'attempts': '''CREATE TABLE attempts (id TEXT PRIMARY KEY, checkpoint_id TEXT NOT NULL UNIQUE,
        state TEXT NOT NULL, evidence TEXT NOT NULL)''',
    'commands': '''CREATE TABLE commands (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
        response TEXT NOT NULL)''',
}
_APP_ID = 0x52534D45
_FIELDS = {'execution_revision', 'bundle_revision', 'serial', 'params_digest',
           'bindings_digest', 'assets_digest', 'step_count'}
_STATES = {'not_dispatched', 'dispatch_claimed', 'unknown', 'confirmed'}
_TRANSITIONS = {'not_dispatched': {'dispatch_claimed'},
                'dispatch_claimed': {'unknown', 'confirmed'},
                'unknown': {'confirmed'}, 'confirmed': set()}
log = logging.getLogger(__name__)


def _encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _digest(value):
    return hashlib.sha256(_encoded(value).encode()).hexdigest()


def _text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 512 or any(ord(c) < 32 for c in value):
        raise ResumeError('Некорректный идентификатор или ссылка на доказательство.')
    return value


def _hash(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise ResumeError('Требуется SHA-256 принятого содержимого.')
    return value


def _identity(value):
    if not isinstance(value, dict) or set(value) != _FIELDS:
        raise ResumeError('Нет полного принятого контекста исполнения.')
    _text(value['serial'])
    if type(value['step_count']) is not int or not 1 <= value['step_count'] <= 10000:
        raise ResumeError('Некорректное число шагов.')
    for key in _FIELDS - {'serial', 'step_count'}:
        _hash(value[key])
    return _encoded(value)


class ResumeStore:
    def __init__(self, path):
        self.path = Path(path)

    def _create(self):
        # Publish a fully initialized private DB without replacing any existing
        # file. In particular, an empty/corrupt existing ledger is not a new one.
        fd, name = tempfile.mkstemp(prefix='.resume-init-', dir=self.path.parent)
        try:
            with sqlite3.connect(name) as db:
                db.execute('PRAGMA synchronous=EXTRA')
                for sql in _SCHEMA.values():
                    db.execute(sql)
                db.execute(f'PRAGMA application_id={_APP_ID}')
                db.execute('PRAGMA user_version=1')
            db.close()
            os.fsync(fd)
            try:
                os.link(name, self.path)
            except FileExistsError:
                return
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            os.close(fd)
            Path(name).unlink(missing_ok=True)

    @contextmanager
    def _db(self):
        db = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.is_symlink():
                raise ResumeError('Хранилище продолжений недоступно.')
            if not self.path.exists():
                self._create()
            db = sqlite3.connect(self.path.absolute().as_uri() + '?mode=rw', uri=True,
                                 timeout=10, isolation_level=None)
            db.execute('PRAGMA synchronous=EXTRA')
            db.execute('BEGIN IMMEDIATE')
            schemas = dict(db.execute("SELECT name,sql FROM sqlite_master WHERE type='table'"))
            if (db.execute('PRAGMA application_id').fetchone()[0] != _APP_ID
                    or db.execute('PRAGMA user_version').fetchone()[0] != 1
                    or schemas != _SCHEMA):
                raise ResumeError('Схема хранилища продолжений повреждена или не поддерживается.')
            yield db
            db.commit()
        except (sqlite3.Error, OSError):
            raise ResumeError('Хранилище продолжений недоступно. Запуск запрещён.') from None
        finally:
            if db is not None:
                db.close()

    @staticmethod
    def _source(db, source_id):
        row = db.execute('SELECT identity FROM sources WHERE id=?', (source_id,)).fetchone()
        if row is None:
            raise ResumeError('Нет принятого исходного запуска.')
        return row[0]

    def register_source(self, source_job_id, identity):
        _text(source_job_id)
        raw = _identity(identity)
        with self._db() as db:
            row = db.execute('SELECT identity FROM sources WHERE id=?', (source_job_id,)).fetchone()
            if row:
                if row[0] != raw:
                    raise ResumeError('Принятый контекст исходного запуска неизменяем.')
            else:
                db.execute('INSERT INTO sources VALUES(?,?)', (source_job_id, raw))

    def record_action(self, source_job_id, step, state, evidence):
        """Store a trusted fact, not a UI timeline status; no reset to unsent."""
        _text(evidence)
        if state not in _STATES:
            raise ResumeError('Неизвестный факт действия.')
        with self._db() as db:
            identity = json.loads(self._source(db, source_job_id))
            if type(step) is not int or not 0 <= step < identity['step_count']:
                raise ResumeError('Шаг вне принятого сценария.')
            prior = db.execute('SELECT state,evidence FROM actions WHERE source_id=? AND step=?',
                               (source_job_id, step)).fetchone()
            if prior == (state, evidence):
                return
            if prior and state not in _TRANSITIONS[prior[0]]:
                raise ResumeError('Факт действия нельзя сбросить или переписать.')
            # Facts may advance after a preview, but never after ownership has
            # transferred to a continuation attempt.
            if db.execute('''SELECT 1 FROM attempts a JOIN checkpoints c ON a.checkpoint_id=c.id
                             WHERE c.source_id=?''', (source_job_id,)).fetchone():
                raise ResumeError('Исходные действия уже переданы продолжению.')
            db.execute('INSERT OR REPLACE INTO actions VALUES(?,?,?,?)',
                       (source_job_id, step, state, evidence))

    @staticmethod
    def _facts(db, source_id, boundary):
        facts = db.execute('SELECT step,state,evidence FROM actions WHERE source_id=? ORDER BY step',
                           (source_id,)).fetchall()
        if (len(facts) != boundary + 1 or [r[0] for r in facts] != list(range(boundary + 1))
                or any(r[1] != 'confirmed' for r in facts[:-1])
                or facts[-1][1] != 'not_dispatched'):
            raise ResumeError('Нет подтверждённого префикса и доказательства отсутствия отправки шага.')
        return _digest(facts)

    def save_checkpoint(self, source_job_id, boundary, context_digest):
        """Seal evidence references; this does not assert live context is valid."""
        _hash(context_digest)
        with self._db() as db:
            identity = json.loads(self._source(db, source_job_id))
            if type(boundary) is not int or not 0 <= boundary < identity['step_count']:
                raise ResumeError('Некорректная граница продолжения.')
            facts = self._facts(db, source_job_id, boundary)
            prior = db.execute('SELECT id,context_digest,facts_digest FROM checkpoints WHERE source_id=? AND boundary=?',
                               (source_job_id, boundary)).fetchone()
            if prior:
                if prior[1:] != (context_digest, facts):
                    raise ResumeError('Checkpoint неизменяем.')
                return prior[0]
            checkpoint_id = uuid.uuid4().hex
            db.execute('INSERT INTO checkpoints VALUES(?,?,?,?,?)',
                       (checkpoint_id, source_job_id, boundary, context_digest, facts))
            return checkpoint_id

    def claim(self, checkpoint_id, command_id, identity):
        """Return (durable receipt, newly_claimed). Replays never grant enqueue."""
        _text(checkpoint_id)
        _text(command_id)
        raw = _identity(identity)
        fingerprint = _digest([checkpoint_id, json.loads(raw)])
        with self._db() as db:
            prior = db.execute('SELECT fingerprint,response FROM commands WHERE id=?', (command_id,)).fetchone()
            if prior:
                if prior[0] != fingerprint:
                    raise ResumeError('Команда уже использована для другого запроса.')
                return json.loads(prior[1]), False
            cp = db.execute('SELECT source_id,boundary,facts_digest FROM checkpoints WHERE id=?', (checkpoint_id,)).fetchone()
            if cp is None or self._source(db, cp[0]) != raw:
                raise ResumeError('Checkpoint или принятый контекст не совпадает.')
            if self._facts(db, cp[0], cp[1]) != cp[2]:
                raise ResumeError('Факты исходного запуска изменились.')
            # Unique checkpoint_id remains consumed even for failed/unknown
            # attempts. A different command cannot turn unknown into a retry.
            if db.execute('SELECT 1 FROM attempts WHERE checkpoint_id=?', (checkpoint_id,)).fetchone():
                raise ResumeError('Для checkpoint уже создана попытка.')
            attempt_id = uuid.uuid4().hex
            response = dict(attempt_id=attempt_id, checkpoint_id=checkpoint_id,
                            source_job_id=cp[0], boundary=cp[1])
            db.execute('INSERT INTO attempts VALUES(?,?,?,?)', (attempt_id, checkpoint_id, 'claimed', ''))
            db.execute('INSERT INTO commands VALUES(?,?,?)', (command_id, fingerprint, _encoded(response)))
            return response, True

    def claim_many(self, items, command_id):
        """Claim an ordered, nonempty checkpoint group in one durable transaction.

        Return (receipts, newly_claimed). A command replay is a receipt only:
        callers must never enqueue work when newly_claimed is false.
        """
        _text(command_id)
        if not isinstance(items, list) or not 1 <= len(items) <= 100:
            raise ResumeError('Нужна непустая группа checkpoint (не более 100).')
        normalized = []
        for item in items:
            if not isinstance(item, dict) or set(item) != {'checkpoint_id', 'identity'}:
                raise ResumeError('Некорректный элемент группы продолжения.')
            checkpoint_id = _text(item['checkpoint_id'])
            normalized.append((checkpoint_id, _identity(item['identity'])))
        if len({cp for cp, _ in normalized}) != len(normalized):
            raise ResumeError('Checkpoint повторяется в группе.')
        fingerprint = _digest(['group', [(cp, json.loads(raw)) for cp, raw in normalized]])
        with self._db() as db:
            prior = db.execute('SELECT fingerprint,response FROM commands WHERE id=?', (command_id,)).fetchone()
            if prior:
                if prior[0] != fingerprint:
                    raise ResumeError('Команда уже использована для другого запроса.')
                return json.loads(prior[1]), False
            receipts = []
            for checkpoint_id, raw in normalized:
                cp = db.execute('SELECT source_id,boundary,facts_digest FROM checkpoints WHERE id=?',
                                (checkpoint_id,)).fetchone()
                if cp is None or self._source(db, cp[0]) != raw:
                    raise ResumeError('Checkpoint или принятый контекст не совпадает.')
                if self._facts(db, cp[0], cp[1]) != cp[2]:
                    raise ResumeError('Факты исходного запуска изменились.')
                if db.execute('SELECT 1 FROM attempts WHERE checkpoint_id=?', (checkpoint_id,)).fetchone():
                    raise ResumeError('Для checkpoint уже создана попытка.')
                receipts.append(dict(attempt_id=uuid.uuid4().hex, checkpoint_id=checkpoint_id,
                                     source_job_id=cp[0], boundary=cp[1]))
            for receipt in receipts:
                db.execute('INSERT INTO attempts VALUES(?,?,?,?)',
                           (receipt['attempt_id'], receipt['checkpoint_id'], 'claimed', ''))
            db.execute('INSERT INTO commands VALUES(?,?,?)', (command_id, fingerprint, _encoded(receipts)))
            return receipts, True

    def begin_attempt(self, attempt_id):
        """One-shot worker ownership; live context checks are still required."""
        with self._db() as db:
            return db.execute("UPDATE attempts SET state='running' WHERE id=? AND state='claimed'",
                              (attempt_id,)).rowcount == 1

    def finish_attempt(self, attempt_id, state, evidence):
        _text(evidence)
        if state not in {'confirmed', 'failed', 'unknown'}:
            raise ResumeError('Некорректный исход продолжения.')
        with self._db() as db:
            prior = db.execute('SELECT state,evidence FROM attempts WHERE id=?', (attempt_id,)).fetchone()
            if prior == (state, evidence):
                return
            if prior is None or prior[0] != 'running':
                raise ResumeError('Попытка не исполняется или уже закрыта.')
            db.execute('UPDATE attempts SET state=?,evidence=? WHERE id=?', (state, evidence, attempt_id))

    def attempt(self, attempt_id):
        with self._db() as db:
            row = db.execute('SELECT checkpoint_id,state,evidence FROM attempts WHERE id=?', (attempt_id,)).fetchone()
            return dict(attempt_id=attempt_id, checkpoint_id=row[0], state=row[1], evidence=row[2]) if row else None

    def command_receipt(self, command_id):
        _text(command_id)
        with self._db() as db:
            row = db.execute("SELECT response FROM commands WHERE id=?", (command_id,)).fetchone()
            return json.loads(row[0]) if row else None

    def source(self, source_id):
        with self._db() as db:
            return json.loads(self._source(db, source_id))

    def checkpoint(self, source_id):
        with self._db() as db:
            row = db.execute("SELECT id,boundary FROM checkpoints WHERE source_id=? ORDER BY boundary DESC LIMIT 1",
                             (source_id,)).fetchone()
            if row is None:
                return None
            self._facts(db, source_id, row[1])
            consumed = bool(db.execute("SELECT 1 FROM attempts WHERE checkpoint_id=?", (row[0],)).fetchone())
            return dict(id=row[0], boundary=row[1], consumed=consumed)

    def recover_interrupted(self):
        """Exclusive startup only, before workers; unknown can never redispatch."""
        with self._db() as db:
            return db.execute("UPDATE attempts SET state='unknown',evidence='server-restarted' WHERE state IN ('claimed','running')").rowcount

    def recover_delivery(self):
        """Exclusive startup: return only group attempts never begun by a worker.

        Existing single-resume semantics remain fail-closed. A running attempt
        may already have dispatched an action, so it always becomes unknown.
        """
        with self._db() as db:
            db.execute("UPDATE attempts SET state='unknown',evidence='server-restarted' WHERE state='running'")
            attempts = {row[0]: (row[1], row[2]) for row in
                        db.execute('SELECT id,checkpoint_id,state FROM attempts')}
            group_ids = set()
            conflicted = set()
            pending = {}
            for command_id, raw in db.execute('SELECT id,response FROM commands'):
                try:
                    response = json.loads(raw)
                except (TypeError, ValueError):
                    log.error('Повреждена квитанция продолжения %s; её попытки останутся неизвестными', command_id)
                    continue
                if not isinstance(response, list):
                    continue
                ids = [receipt.get('attempt_id') for receipt in response
                       if isinstance(receipt, dict) and isinstance(receipt.get('attempt_id'), str)]
                if (not response or len(ids) != len(response) or len(set(ids)) != len(ids)
                        or any(attempts.get(receipt['attempt_id'], (None,))[0] != receipt.get('checkpoint_id')
                               for receipt in response)):
                    conflicted.update(attempt_id for attempt_id in ids if attempt_id in attempts)
                    log.error('Повреждена группа продолжений %s; её попытки останутся неизвестными', command_id)
                    continue
                for receipt in response:
                    attempt_id = receipt['attempt_id']
                    if attempt_id in group_ids:
                        conflicted.add(attempt_id)
                        log.error('Повторяется попытка продолжения %s; запуск заблокирован', attempt_id)
                        continue
                    group_ids.add(attempt_id)
                    if attempts[attempt_id][1] == 'claimed':
                        pending[attempt_id] = receipt
            for attempt_id in conflicted:
                pending.pop(attempt_id, None)
            for attempt_id, (_, state) in attempts.items():
                if state == 'claimed' and attempt_id not in pending:
                    db.execute("UPDATE attempts SET state='unknown',evidence='server-restarted' WHERE id=?",
                               (attempt_id,))
            return list(pending.values())

    def fail_claimed(self, attempt_id, evidence):
        """Terminal failure before worker ownership, for an unrestorable archive."""
        _text(evidence)
        with self._db() as db:
            return db.execute("UPDATE attempts SET state='failed',evidence=? WHERE id=? AND state='claimed'",
                              (evidence, attempt_id)).rowcount == 1
