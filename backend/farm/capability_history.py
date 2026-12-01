"""Bounded local snapshots; no device I/O, raw output, or identifiers in reports."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

from . import config

PER_DEVICE = 100
TOTAL = 5000
MAX_PAYLOAD = 32768


class HistoryError(RuntimeError):
    pass


def _changes(previous: dict | None, current: dict | None) -> list[dict]:
    if previous is None or current is None:
        return []
    before = {s['id']: s for s in previous['signals']}
    after = {s['id']: s for s in current['signals']}
    changes = []
    for name in sorted(before.keys() | after.keys()):
        old = before.get(name, {'value': None, 'status': 'unknown'})
        new = after.get(name, {'value': None, 'status': 'unknown'})
        if (old['value'], old['status']) != (new['value'], new['status']):
            changes.append({'signal_id': name, 'before': old['value'], 'after': new['value'],
                            'before_status': old['status'], 'after_status': new['status']})
    return changes


class HistoryStore:
    def __init__(self, path: Path, *, per_device: int = PER_DEVICE, total: int = TOTAL):
        self.path = Path(path)
        self.per_device = max(1, min(PER_DEVICE, per_device))
        self.total = max(1, min(TOTAL, total))

    @contextmanager
    def _db(self):
        db = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self.path, timeout=3)
            db.row_factory = sqlite3.Row
            # DELETE journal is bounded and does not leave a growing WAL file.
            db.execute('PRAGMA secure_delete=ON')
            db.execute('''CREATE TABLE IF NOT EXISTS snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT, device_key TEXT NOT NULL,
                checked_at TEXT NOT NULL, status TEXT NOT NULL, report TEXT,
                changes TEXT NOT NULL, previous_report_id INTEGER, error_code TEXT)''')
            db.execute('CREATE INDEX IF NOT EXISTS by_device ON snapshots(device_key, id)')
            db.commit()
            yield db
        except (sqlite3.Error, OSError, ValueError, TypeError, KeyError):
            raise HistoryError('История диагностики недоступна. Повторите позже.') from None
        finally:
            if db is not None:
                db.close()

    @staticmethod
    def _key(serial: str) -> str:
        # Stable internal lookup only. This is pseudonymization, not encryption.
        return hashlib.sha256(serial.encode('utf-8')).hexdigest()

    @staticmethod
    def _entry(row) -> dict:
        return {'id': row['id'], 'checked_at': row['checked_at'], 'status': row['status'],
                'report': json.loads(row['report']) if row['report'] else None,
                'changes': json.loads(row['changes']), 'previous_report_id': row['previous_report_id'],
                'error_code': row['error_code']}

    def append(self, serial: str, report: dict | None = None, *, error_code: str | None = None) -> dict:
        """Accept only collector output, not client request bodies or raw ADB data."""
        if (report is None) == (error_code is None) or error_code not in {None, 'offline', 'read_error'}:
            raise HistoryError('Некорректное событие диагностики.')
        # Freeze before entering the transaction; caller mutations cannot change stored data.
        payload = json.dumps(report, ensure_ascii=False, sort_keys=True) if report is not None else None
        if payload is not None and len(payload.encode('utf-8')) > MAX_PAYLOAD:
            raise HistoryError('Слишком большой отчёт диагностики.')
        current = json.loads(payload) if payload is not None else None
        key = self._key(serial)
        checked_at = current['checked_at'] if current else datetime.now(timezone.utc).isoformat()
        status = current['status'] if current else 'error'
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT id, report FROM snapshots WHERE device_key=? AND report IS NOT NULL ORDER BY id DESC LIMIT 1', (key,)).fetchone()
            previous = json.loads(row['report']) if row else None
            changes = _changes(previous, current)
            previous_id = row['id'] if row else None
            cursor = db.execute('INSERT INTO snapshots(device_key,checked_at,status,report,changes,previous_report_id,error_code) VALUES(?,?,?,?,?,?,?)',
                                (key, checked_at, status, payload, json.dumps(changes), previous_id, error_code))
            entry_id = cursor.lastrowid
            db.execute('DELETE FROM snapshots WHERE device_key=? AND id NOT IN (SELECT id FROM snapshots WHERE device_key=? ORDER BY id DESC LIMIT ?)', (key, key, self.per_device))
            db.execute('DELETE FROM snapshots WHERE id NOT IN (SELECT id FROM snapshots ORDER BY id DESC LIMIT ?)', (self.total,))
            db.commit()
        return {'id': entry_id, 'checked_at': checked_at, 'status': status, 'report': current,
                'changes': changes, 'previous_report_id': previous_id, 'error_code': error_code}

    def list(self, serial: str, limit: int = 20) -> list[dict]:
        limit = max(1, min(self.per_device, int(limit)))
        with self._db() as db:
            rows = db.execute('SELECT * FROM snapshots WHERE device_key=? ORDER BY id DESC LIMIT ?',
                              (self._key(serial), limit)).fetchall()
            return [self._entry(row) for row in rows]


def history_store() -> HistoryStore:
    return HistoryStore(config.DATA_DIR / 'device-capabilities.sqlite3')
