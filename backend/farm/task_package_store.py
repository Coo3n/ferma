"""Durable immutable manifests, idempotent commands and per-row attempts.

Only normalized non-secret params and account identities enter this database.
Callers serialize operations with Runner._lock; every claim is one transaction.
"""
from __future__ import annotations
import json
import os
import sqlite3
from pathlib import Path


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


MAX_PACKAGE_EVIDENCE_BYTES = 16 * 1024 * 1024


class RemainderConflict(ValueError):
    """A source row cannot be claimed by two packages."""


class TaskPackageStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        os.chmod(self.path, 0o600)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS packages (id TEXT PRIMARY KEY, manifest TEXT NOT NULL, revision TEXT NOT NULL, cancelled INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS commands (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, response TEXT NOT NULL, package_id TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS readiness_evidence (command_id TEXT PRIMARY KEY, package_id TEXT NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS remainder_claims (
                    source_package_id TEXT NOT NULL, source_row_id TEXT NOT NULL,
                    successor_package_id TEXT NOT NULL,
                    PRIMARY KEY(source_package_id,source_row_id));
                CREATE TABLE IF NOT EXISTS attempts (package_id TEXT NOT NULL, row_id TEXT NOT NULL, attempt INTEGER NOT NULL, job_id TEXT NOT NULL UNIQUE, data TEXT NOT NULL, PRIMARY KEY(package_id,row_id,attempt));
            ''')
            if 'package_id' not in {r[1] for r in db.execute('PRAGMA table_info(commands)')}:
                db.execute("ALTER TABLE commands ADD COLUMN package_id TEXT NOT NULL DEFAULT ''")
            for command_id, response in db.execute("SELECT id,response FROM commands WHERE package_id='' ").fetchall():
                db.execute('UPDATE commands SET package_id=? WHERE id=?', (json.loads(response)['package_id'],command_id))
            db.execute('CREATE INDEX IF NOT EXISTS commands_package ON commands(package_id)')
            db.execute('CREATE INDEX IF NOT EXISTS readiness_evidence_package ON readiness_evidence(package_id)')
            # No replay after restart. A queued/preparing record also cannot be
            # proved safe after a process crash; preserve it for human review.
            for job_id, raw in db.execute('SELECT job_id,data FROM attempts').fetchall():
                item = json.loads(raw)
                if item['status'] in ('queued','running','held','cancelling'):
                    item.update(status='unknown', phase='interrupted', clean_trial=False,
                                error='Сервер перезапущен: исход попытки неизвестен.', outcome_evidence='needs_review')
                    db.execute('UPDATE attempts SET data=? WHERE job_id=?', (encoded(item),job_id))

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def command(self, command_id, fingerprint):
        with self.connect() as db:
            row = db.execute('SELECT fingerprint,response FROM commands WHERE id=?',(command_id,)).fetchone()
        if row:
            if row[0] != fingerprint:
                raise ValueError('Этот command_id уже использован для другого запроса.')
            return json.loads(row[1])
        return None

    def claim(self, manifest, revision, attempts, command_id, fingerprint, response, *, create=False, cancel=False, readiness_evidence=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            # This transaction, not the process-local lock, is the final barrier:
            # either a source attempt or its successor owns the row, never both.
            transferred = dict(db.execute('SELECT source_row_id,successor_package_id FROM remainder_claims WHERE source_package_id=?', (manifest['package_id'],)))
            if any(item['row_id'] in transferred for item in attempts):
                raise RemainderConflict('Строки исходного пакета уже переданы в новый пакет. Продолжайте работу в нём.')
            lineage = manifest.get('source_lineage') if create else None
            if lineage:
                self._claim_remainder(db, manifest, lineage)
            if create:
                db.execute('INSERT INTO packages(id,manifest,revision) VALUES(?,?,?)', (manifest['package_id'], encoded(manifest), revision))
            if cancel:
                db.execute('UPDATE packages SET cancelled=1 WHERE id=?', (manifest['package_id'],))
            for item in attempts:
                db.execute('INSERT INTO attempts VALUES(?,?,?,?,?)', (manifest['package_id'],item['row_id'],item['attempt'],item['job_id'],encoded(item)))
            if readiness_evidence is not None:
                raw = encoded(readiness_evidence)
                used = db.execute('SELECT COALESCE(SUM(length(CAST(data AS BLOB))),0) FROM readiness_evidence WHERE package_id=?', (manifest['package_id'],)).fetchone()[0]
                if used + len(raw.encode()) > MAX_PACKAGE_EVIDENCE_BYTES:
                    readiness_evidence = dict(readiness_evidence, status='unavailable', reason='history_limit', devices={}, checked_serials=[], checked_at=None)
                    raw = encoded(readiness_evidence)
                db.execute('INSERT INTO readiness_evidence VALUES(?,?,?)', (command_id, manifest['package_id'], raw))
            db.execute('INSERT INTO commands(id,fingerprint,response,package_id) VALUES(?,?,?,?)', (command_id,fingerprint,encoded(response),manifest['package_id']))

    @staticmethod
    def _claim_remainder(db, manifest, lineage):
        from .package_remainder import _selection
        source_id = lineage['package_id']
        source = db.execute('SELECT manifest,revision,cancelled FROM packages WHERE id=?', (source_id,)).fetchone()
        if source is None or source[1] != lineage.get('manifest_revision') or bool(source[2]) is not lineage.get('cancelled'):
            raise RemainderConflict('Исходный пакет изменился. Подготовьте остаток заново.')
        attempts = [json.loads(r[0]) for r in db.execute('SELECT data FROM attempts WHERE package_id=? ORDER BY attempt', (source_id,))]
        transferred = dict(db.execute('SELECT source_row_id,successor_package_id FROM remainder_claims WHERE source_package_id=?', (source_id,)))
        selected, _, attempt_revision = _selection(json.loads(source[0]), attempts, transferred)
        ids = [row['row_id'] for row in selected]
        if (not ids or ids != lineage.get('row_ids') or attempt_revision != lineage.get('attempts_revision')
                or [row.get('source_row_id') for row in manifest['rows']] != ids):
            raise RemainderConflict('Строки исходного пакета уже запускались или переданы в другой пакет. Подготовьте остаток заново.')
        db.executemany('INSERT INTO remainder_claims VALUES(?,?,?)',
                       [(source_id, row_id, manifest['package_id']) for row_id in ids])

    def remainder_claims(self, package_id):
        with self.connect() as db:
            return dict(db.execute('SELECT source_row_id,successor_package_id FROM remainder_claims WHERE source_package_id=?', (package_id,)))

    def get(self, package_id):
        with self.connect() as db:
            package = db.execute('SELECT manifest,revision,cancelled FROM packages WHERE id=?',(package_id,)).fetchone()
            if package is None:
                return None
            attempts = [json.loads(row[0]) for row in db.execute('SELECT data FROM attempts WHERE package_id=? ORDER BY attempt',(package_id,))]
        return json.loads(package[0]), package[1], bool(package[2]), attempts

    def readiness_history(self, package_id):
        with self.connect() as db:
            return [json.loads(row[0]) for row in db.execute('SELECT data FROM readiness_evidence WHERE package_id=? ORDER BY rowid', (package_id,))]

    def ids(self):
        with self.connect() as db:
            return [r[0] for r in db.execute('SELECT id FROM packages ORDER BY rowid DESC LIMIT 100')]

    def package_count(self):
        with self.connect() as db:
            return db.execute('SELECT COUNT(*) FROM packages').fetchone()[0]

    def command_count(self, package_id):
        with self.connect() as db:
            return db.execute('SELECT COUNT(*) FROM commands WHERE package_id=?',(package_id,)).fetchone()[0]

    def reconcile(self, package_id, revision, row_id, job_id, resolution, command_id, fingerprint, response):
        """Record review and receipt in one transaction, without altering run evidence."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            prior = db.execute('SELECT fingerprint,response FROM commands WHERE id=?', (command_id,)).fetchone()
            if prior:
                if prior[0] != fingerprint:
                    raise ValueError('Этот command_id уже использован для другого запроса.')
                return json.loads(prior[1])
            package = db.execute('SELECT revision,cancelled FROM packages WHERE id=?', (package_id,)).fetchone()
            if package is None or package[0] != revision or package[1]:
                raise ValueError('Пакет изменён или отменён. Обновите результаты.')
            row = db.execute('SELECT data FROM attempts WHERE package_id=? AND row_id=? ORDER BY attempt DESC LIMIT 1',
                             (package_id, row_id)).fetchone()
            item = json.loads(row[0]) if row else {}
            if item.get('job_id') != job_id or item.get('status') != 'unknown' or item.get('resolution'):
                raise ValueError('Проверить можно только последнюю неизвестную попытку без прежнего подтверждения.')
            item['resolution'] = resolution
            db.execute('UPDATE attempts SET data=? WHERE job_id=?', (encoded(item), job_id))
            db.execute('INSERT INTO commands(id,fingerprint,response,package_id) VALUES(?,?,?,?)',
                       (command_id, fingerprint, encoded(response), package_id))
        return response

    def update_attempt(self, job_id, transform):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT data FROM attempts WHERE job_id=?',(job_id,)).fetchone()
            if row is None:
                raise ValueError('Нет сохранённой попытки строки: запуск заблокирован.')
            item = json.loads(row[0])
            transform(item)
            db.execute('UPDATE attempts SET data=? WHERE job_id=?',(encoded(item),job_id))
