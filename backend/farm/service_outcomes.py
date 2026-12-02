"""Local evidence from authorized service tests; never predicts admission or evasion."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
import sqlite3
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import config

PER_DEVICE = 100
TOTAL = 5000
MAX_SNAPSHOT_AGE = timedelta(hours=24)


class OutcomeError(RuntimeError):
    pass


class OutcomeEvent(BaseModel):
    model_config = ConfigDict(extra='forbid')

    outcome: Literal['allow', 'challenge', 'deny']
    decided_at: datetime
    job_id: str | None = Field(default=None, pattern=r'^[A-Za-z0-9_-]{1,128}$')

    @field_validator('decided_at')
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('Укажите часовой пояс решения.')
        return value.astimezone(timezone.utc)


class OutcomeBatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    events: list[OutcomeEvent] = Field(min_length=1, max_length=100)


class OutcomeStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    @contextmanager
    def _db(self):
        db = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self.path, timeout=3)
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA secure_delete=ON')
            db.execute('''CREATE TABLE IF NOT EXISTS outcomes (
                id TEXT PRIMARY KEY, device_key TEXT NOT NULL, job_key TEXT,
                decided_at TEXT NOT NULL, outcome TEXT NOT NULL,
                imported_at TEXT NOT NULL)''')
            db.execute('CREATE INDEX IF NOT EXISTS outcomes_by_device ON outcomes(device_key, decided_at)')
            db.commit()
            yield db
        except (sqlite3.Error, OSError):
            raise OutcomeError('Локальный журнал исходов недоступен.') from None
        finally:
            if db is not None:
                db.close()

    @staticmethod
    def _key(value: str) -> str:
        return hashlib.sha256(value.encode('utf-8')).hexdigest()

    def add(self, serial: str, events: list[OutcomeEvent], *, now: datetime | None = None) -> dict:
        if not isinstance(serial, str) or not serial or len(serial) > 256 or not 1 <= len(events) <= 100:
            raise OutcomeError('Некорректный телефон или список исходов.')
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None or now.utcoffset() is None:
            raise OutcomeError('Время импорта должно содержать часовой пояс.')
        now = now.astimezone(timezone.utc)
        rows = []
        for event in events:
            if not isinstance(event, OutcomeEvent):
                raise OutcomeError('Некорректный исход теста.')
            if event.decided_at > now + timedelta(minutes=5):
                raise OutcomeError('Время решения находится в будущем.')
            at = event.decided_at.isoformat()
            event_id = self._key('\n'.join((serial, event.job_id or '', at, event.outcome)))
            rows.append((event_id, self._key(serial), self._key(event.job_id) if event.job_id else None,
                         at, event.outcome, now.isoformat()))
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            before = db.total_changes
            db.executemany('INSERT OR IGNORE INTO outcomes VALUES (?,?,?,?,?,?)', rows)
            inserted = db.total_changes - before
            device_key = self._key(serial)
            db.execute('DELETE FROM outcomes WHERE device_key=? AND id NOT IN '
                       '(SELECT id FROM outcomes WHERE device_key=? ORDER BY decided_at DESC, id DESC LIMIT ?)',
                       (device_key, device_key, PER_DEVICE))
            db.execute('DELETE FROM outcomes WHERE id NOT IN '
                       '(SELECT id FROM outcomes ORDER BY imported_at DESC, id DESC LIMIT ?)', (TOTAL,))
            db.commit()
        return {'inserted': inserted, 'duplicates': len(events) - inserted}

    def list(self, serial: str, limit: int = PER_DEVICE) -> list[dict]:
        if not isinstance(serial, str) or not serial or len(serial) > 256:
            raise OutcomeError('Некорректный телефон.')
        limit = max(1, min(PER_DEVICE, int(limit)))
        with self._db() as db:
            rows = db.execute('SELECT id, decided_at, outcome, job_key FROM outcomes WHERE device_key=? '
                              'ORDER BY decided_at DESC, id DESC LIMIT ?', (self._key(serial), limit)).fetchall()
            return [{'id': row['id'], 'decided_at': row['decided_at'], 'outcome': row['outcome'],
                     'job_id_provided': row['job_key'] is not None} for row in rows]


def correlate(outcomes: list[dict], snapshots: list[dict], *, now: datetime | None = None) -> dict:
    """Report temporal facts only. A matching snapshot does not explain a decision."""
    del now  # Reserved for deterministic callers; matching depends only on event and snapshot times.
    candidates = []
    for snapshot in snapshots:
        if not isinstance(snapshot.get('report'), dict):
            continue
        try:
            at = datetime.fromisoformat(snapshot['checked_at'].replace('Z', '+00:00'))
            if at.tzinfo is None or at.utcoffset() is None:
                continue
            candidates.append((at.astimezone(timezone.utc), snapshot))
        except (KeyError, TypeError, ValueError):
            continue
    facts = []
    for outcome in outcomes:
        try:
            decided_at = datetime.fromisoformat(outcome['decided_at'].replace('Z', '+00:00'))
        except (KeyError, TypeError, ValueError):
            continue
        prior = [(at, row) for at, row in candidates if at <= decided_at and decided_at - at <= MAX_SNAPSHOT_AGE]
        match = max(prior, key=lambda pair: pair[0]) if prior else None
        diagnostic = None
        if match:
            at, row = match
            summary = row['report'].get('summary', {})
            diagnostic = {
                'report_id': row['id'], 'checked_at': row['checked_at'],
                'age_seconds': int((decided_at - at).total_seconds()),
                'status': row['status'],
                'summary': {key: summary.get(key) for key in ('measured', 'attention', 'unknown')},
            }
        facts.append({'id': outcome['id'], 'outcome': outcome['outcome'],
                      'decided_at': outcome['decided_at'], 'job_id_provided': outcome['job_id_provided'],
                      'match_status': 'fresh_prior_snapshot' if match else 'no_fresh_prior_snapshot',
                      'diagnostic': diagnostic})
    return {'facts': facts, 'hypotheses': [],
            'coverage': {'outcomes': len(facts), 'matched': sum(row['diagnostic'] is not None for row in facts)},
            'interpretation': 'Совпадение по времени не устанавливает причину решения сервиса.'}


def outcome_store() -> OutcomeStore:
    return OutcomeStore(config.DATA_DIR / 'service-outcomes.sqlite3')
