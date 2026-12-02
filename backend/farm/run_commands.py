"""Durable submission receipts; uncertain claims are never automatically replayed.

Only a payload digest and job identities are persisted, never run parameters.
A committed claim precedes enqueue; interruption afterwards requires review.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path


class CommandError(ValueError):
    def __init__(self, status, detail):
        super().__init__(detail.get('message', '') if isinstance(detail, dict) else detail)
        self.status, self.detail = status, detail


def command_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', value):
        raise CommandError(400, 'Нужен уникальный command_id (до 100 символов).')
    return value


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def uncertain(cid, batch, status=409):
    return CommandError(status, {'code': 'run_command_unknown', 'command_id': cid, 'batch': batch,
        'message': 'Исход отправки неизвестен. Проверьте этот запуск; повторная постановка заблокирована.'})


class RunCommands:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        os.chmod(self.path, 0o600)
        with self.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS commands (
                id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, batch TEXT NOT NULL,
                response TEXT, rejection TEXT)''')

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @staticmethod
    def _reply(cid, row):
        _, batch, response, rejection = row
        if rejection:
            failure = json.loads(rejection)
            raise CommandError(failure['status'], failure['detail'])
        if response:
            return json.loads(response)
        raise uncertain(cid, batch)

    def claim(self, payload, batch):
        cid = command_id(payload.get('command_id'))
        try:
            fingerprint = hashlib.sha256(encoded(payload).encode()).hexdigest()
        except (ValueError, TypeError):
            raise CommandError(400, 'Параметры запуска должны быть допустимым JSON.') from None
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT fingerprint,batch,response,rejection FROM commands WHERE id=?', (cid,)).fetchone()
            if row:
                if row[0] != fingerprint:
                    raise CommandError(409, {'code': 'run_command_conflict', 'command_id': cid,
                        'batch': row[1], 'message': 'Этот command_id уже использован для другого запроса.'})
                return self._reply(cid, row)
            db.execute('INSERT INTO commands(id,fingerprint,batch) VALUES(?,?,?)', (cid, fingerprint, batch))
        return None

    def get(self, cid):
        command_id(cid)
        with self.connect() as db:
            row = db.execute('SELECT fingerprint,batch,response,rejection FROM commands WHERE id=?', (cid,)).fetchone()
        if row is None:
            raise CommandError(404, 'Команда запуска не найдена.')
        return self._reply(cid, row)

    def accept(self, cid, response):
        receipt = {'ok': True, 'command_id': cid, 'batch': response['batch'],
                   'jobs': [{k: job[k] for k in ('id', 'batch', 'serial')} for job in response['jobs']]}
        with self.connect() as db:
            db.execute('UPDATE commands SET response=? WHERE id=?', (encoded(receipt), cid))

    def reject(self, cid, status, *, capacity=False):
        # Validation before any job registration is safe to correct with a new
        # command ID. Reusing the rejected ID still describes the old request.
        # Exception messages may echo raw parameters (e.g. int conversion).
        # Persist only a fixed rejection category, never the original detail.
        detail = {'code': 'run_command_rejected',
                  'message': 'Запуск отклонён до постановки задач. Исправьте параметры и отправьте новую команду.'}
        if capacity:
            from .devices.runner import QueueCapacityError
            detail = QueueCapacityError().detail()
        with self.connect() as db:
            db.execute('UPDATE commands SET rejection=? WHERE id=?', (encoded({'status': status, 'detail': detail}), cid))
