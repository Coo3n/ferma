"""Server-owned, bounded diagnostic receipts; never a task admission decision."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid

from . import config
from .environment_requirements import EnvironmentRequirements, FRESH_SECONDS, _freshness, _timestamp
from .task_package_store import encoded

MAX_RECEIPTS = 64
MAX_RECEIPT_BYTES = 4 * 1024 * 1024
RETENTION_SECONDS = 3600


def _iso(now):
    return datetime.fromtimestamp(now, timezone.utc).isoformat()


def unavailable(receipt_id, revision, reason, now=None):
    return {'receipt_id':receipt_id if isinstance(receipt_id, str) and len(receipt_id) <= 100 else None,
            'status':'unavailable', 'reason':reason, 'requirements_revision':revision,
            'checked_at':None, 'decided_at':_iso(time.time() if now is None else now),
            'checked_serials':[], 'devices':{}}


class ReceiptStore:
    def __init__(self, path):
        self.path = Path(path)

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        os.chmod(self.path, 0o600)
        db = sqlite3.connect(self.path, timeout=2)
        db.execute('CREATE TABLE IF NOT EXISTS receipts (id TEXT PRIMARY KEY, created_at REAL NOT NULL, data TEXT NOT NULL)')
        return db

    def save(self, result, requirements):
        """Called exclusively with the server checker's response, never HTTP payload facts."""
        now = time.time()
        receipt_id = uuid.uuid4().hex
        data = {'checked_at':result['checked_at'], 'requirements':requirements.model_dump(by_alias=True, exclude_none=True) if requirements else None,
                'requirements_revision':requirements.revision if requirements else None,
                'devices':deepcopy(result['devices'])}
        raw = encoded(data)
        if len(data['devices']) > 200 or len(raw.encode()) > MAX_RECEIPT_BYTES:
            raise ValueError('Diagnostic receipt exceeds storage limits.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM receipts WHERE created_at <= ?', (now-RETENTION_SECONDS,))
            db.execute('INSERT INTO receipts VALUES(?,?,?)', (receipt_id, now, raw))
            db.execute('DELETE FROM receipts WHERE id IN (SELECT id FROM receipts ORDER BY created_at DESC, rowid DESC LIMIT -1 OFFSET ?)', (MAX_RECEIPTS,))
        return receipt_id

    def historical_device(self, receipt_id, serial):
        """Validated subset for a historical card; launch resolve remains exact-scope.

        Keep the original assessment and age produced by resolve, never advertise
        this old receipt as a fresh observation or accept client-provided facts.
        """
        if not isinstance(receipt_id, str) or re.fullmatch(r'[0-9a-f]{32}', receipt_id) is None:
            return None
        with self.connect() as db:
            row = db.execute('SELECT data FROM receipts WHERE id=?', (receipt_id,)).fetchone()
        if row is None:
            return None
        try:
            source = json.loads(row[0])
            rules = EnvironmentRequirements.model_validate(source['requirements'])
            if serial not in source['devices']:
                return None
            validated = self.resolve(receipt_id, list(source['devices']), rules.revision)
            if validated['status'] != 'recorded':
                return None
            return {'requirements':rules.model_dump(by_alias=True, exclude_none=True),
                    'requirements_revision':rules.revision, 'device':validated['devices'][serial]}
        except (ValueError, KeyError, TypeError):
            return None

    def resolve(self, receipt_id, serials, requirements_revision):
        now = time.time()
        fail = lambda reason: unavailable(receipt_id, requirements_revision, reason, now)
        if receipt_id is None:
            return fail('not_provided')
        if not isinstance(receipt_id, str) or re.fullmatch(r'[0-9a-f]{32}', receipt_id) is None:
            return fail('receipt_unavailable')
        try:
            with self.connect() as db:
                row = db.execute('SELECT created_at,data FROM receipts WHERE id=?', (receipt_id,)).fetchone()
        except (OSError, sqlite3.Error):
            return fail('storage_unavailable')
        if row is None:
            return fail('receipt_unavailable')
        if type(row[0]) not in (int, float) or not math.isfinite(row[0]):
            return fail('storage_unavailable')
        if now < row[0] or now-row[0] >= RETENTION_SECONDS:
            return fail('receipt_unavailable')
        try:
            source = json.loads(row[1])
            if not isinstance(source, dict) or not isinstance(source.get('devices'), dict) or not {'requirements', 'requirements_revision', 'checked_at'} <= source.keys():
                return fail('storage_unavailable')
            requirements = EnvironmentRequirements.model_validate(source['requirements']) if source['requirements'] is not None else None
            revision = requirements.revision if requirements else None
            if source['requirements_revision'] != revision:
                return fail('storage_unavailable')
            for item in source['devices'].values():
                if not isinstance(item, dict) or not isinstance(item.get('requirements_check'), dict):
                    return fail('storage_unavailable')
                assessment = item['requirements_check']
                if assessment.get('requirements_revision') != revision or not isinstance(assessment.get('checks'), list):
                    return fail('storage_unavailable')
                age = item.get('age_ms')
                if age is not None and (type(age) not in (int, float) or not math.isfinite(age) or age < 0):
                    return fail('storage_unavailable')
                _timestamp(item.get('checked_at'))
                for check in assessment['checks']:
                    if not isinstance(check, dict) or check.get('status') not in ('matched', 'mismatch', 'unknown', 'not_applicable'):
                        return fail('storage_unavailable')
                    _timestamp(check.get('observed_at'))
        except (ValueError, TypeError, OverflowError):
            return fail('storage_unavailable')
        if set(source['devices']) != set(serials):
            return fail('scope_mismatch')
        if source['requirements_revision'] != requirements_revision:
            return fail('requirements_mismatch')
        devices = source['devices']
        for item in devices.values():
            assessment = item['requirements_check']
            item['source_requirements_check'] = deepcopy(assessment)
            item['source_age_ms'] = item.get('age_ms')
            # Time passed since persistence also ages cached observations; issuance
            # never resets the original observation age or individual timestamps.
            if item.get('age_ms') is not None:
                item['age_ms'] += max(0, round((now-row[0])*1000))
            stamp = _timestamp(item.get('checked_at'))
            if stamp is None or stamp > now or now-stamp >= FRESH_SECONDS or (item.get('age_ms') or 0) >= FRESH_SECONDS*1000:
                item['observation_fresh'] = False
            else:
                item['observation_fresh'] = True
            for check in assessment['checks']:
                if check['status'] == 'not_applicable':
                    continue
                _, error = _freshness(check.get('observed_at'), now, item.get('age_ms'))
                if error:
                    check.update(status='unknown', reason=error, action='Повторите измерение: сохранённое наблюдение устарело или его время неизвестно.')
            states = [c['status'] for c in assessment['checks'] if c['status'] != 'not_applicable']
            assessment['status'] = 'mismatch' if 'mismatch' in states else 'unknown' if 'unknown' in states else 'matched' if states else 'not_configured'
        return {'receipt_id':receipt_id, 'status':'recorded', 'reason':None, 'requirements_revision':requirements_revision,
                'checked_at':source['checked_at'], 'decided_at':_iso(now), 'checked_serials':sorted(devices), 'devices':devices}


def receipt_store():
    return ReceiptStore(config.DATA_DIR / 'readiness-receipts.sqlite3')
