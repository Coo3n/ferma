"""Local evidence from authorized service tests; never predicts admission or evasion."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
import re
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

    def list(self, serial: str, limit: int = PER_DEVICE, *, include_binding: bool = False) -> list[dict]:
        """The private binding is for server-side enrichment, never an API field."""
        if not isinstance(serial, str) or not serial or len(serial) > 256:
            raise OutcomeError('Некорректный телефон.')
        limit = max(1, min(PER_DEVICE, int(limit)))
        with self._db() as db:
            rows = db.execute('SELECT id, decided_at, outcome, job_key FROM outcomes WHERE device_key=? '
                              'ORDER BY decided_at DESC, id DESC LIMIT ?', (self._key(serial), limit)).fetchall()
            return [{'id': row['id'], 'decided_at': row['decided_at'], 'outcome': row['outcome'],
                     'job_id_provided': row['job_key'] is not None,
                     **({'_job_key': row['job_key']} if include_binding else {})} for row in rows]


def _attempt_index(history):
    """One bounded ledger read belongs to the caller; never consult latest records."""
    index = {}
    if not isinstance(history, dict) or history.get('storage_status') != 'available':
        return index
    for attempt in history.get('attempts', []):
        # OutcomeEvent cannot reference non-ASCII legacy IDs. In particular an
        # unrelated lone surrogate must not make hashing break every fact.
        if (isinstance(attempt, dict) and isinstance(attempt.get('job_id'), str)
                and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', attempt['job_id'])):
            key = OutcomeStore._key(attempt['job_id'])
            index.setdefault(key, []).append(attempt)
    return index


def _run_binding(outcome, serial, history, index):
    result = {'state': 'not_provided', 'evidence': None}
    if not outcome.get('job_id_provided'):
        return result
    result['state'] = 'unavailable'
    if (not serial or not outcome.get('_job_key') or not isinstance(history, dict)
            or history.get('storage_status') not in {'available', 'missing'}):
        return result
    candidates = index.get(outcome['_job_key'], [])
    if not candidates:
        result['state'] = 'not_retained'
        return result
    if len(candidates) != 1:
        result['state'] = 'ambiguous'
        return result
    attempt = candidates[0]
    if attempt.get('serial') != serial:
        result['state'] = 'device_mismatch'
        return result
    if attempt.get('conflicting_delivery'):
        result['state'] = 'conflicting'
        return result
    revision = attempt.get('execution_bundle_revision')
    if not isinstance(revision, str) or re.fullmatch(r'[0-9a-f]{64}', revision) is None:
        result['state'] = 'unversioned'
        return result
    # The ledger validates snapshot job/serial/bundle binding. environment_key
    # exists only for complete, unchanged observations closed before completion.
    environment = {'state': 'unknown', 'apps': []}
    if attempt.get('environment_key'):
        apps = []
        for app in attempt.get('compatibility_environment', {}).get('apps', []):
            before, after = app['before'], app['after']
            apps.append({'package': app['package'],
                **{field: before[field] for field in ('android', 'api', 'version_name', 'version_code',
                    'system_locale', 'app_locale_override', 'language', 'language_source')},
                'observed_before': before['observed_at'], 'observed_after': after['observed_at']})
        if apps:
            environment = {'state': 'observed', 'apps': apps}
    return {'state': 'matched', 'evidence': {'scenario_key': attempt['scenario_key'],
        'bundle_revision': revision, 'finished_at': attempt['finished_at'],
        'outcome': attempt['outcome'], 'environment': environment}}


def correlate(outcomes: list[dict], snapshots: list[dict], *, now: datetime | None = None,
              serial: str | None = None, attempt_history: dict | None = None) -> dict:
    """Keep exact execution references separate from temporal diagnostic context.

The service decision and its supplied job reference remain imported claims.
Neither a matching job nor a snapshot explains or authenticates that decision.
"""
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
    attempt_index = _attempt_index(attempt_history)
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
                      'source': 'imported_claim',
                      'decided_at': outcome['decided_at'], 'job_id_provided': outcome['job_id_provided'],
                      'match_status': 'fresh_prior_snapshot' if match else 'no_fresh_prior_snapshot',
                      'diagnostic': diagnostic,
                      'run_binding': _run_binding(outcome, serial, attempt_history, attempt_index)})
    retention = (attempt_history or {}).get('retention', {})
    storage = (attempt_history or {}).get('storage_status', 'not_requested')
    if storage not in {'available', 'missing', 'unavailable', 'not_requested'}:
        storage = 'unavailable'
    return {'facts': facts, 'hypotheses': [],
            'coverage': {'outcomes': len(facts), 'matched': sum(row['diagnostic'] is not None for row in facts),
                         'exact_runs': sum(row['run_binding']['state'] == 'matched' for row in facts)},
            'attempt_history': {'storage_status': storage, 'truncated': retention.get('truncated') is True,
                                'history_reset': retention.get('history_reset') is True},
            'interpretation': 'Исход и ссылка на запуск импортированы, их подлинность не проверена. '
                              'Точная связь с запуском и близость замера по времени не устанавливают причину решения сервиса.'}


def outcome_store() -> OutcomeStore:
    return OutcomeStore(config.DATA_DIR / 'service-outcomes.sqlite3')
