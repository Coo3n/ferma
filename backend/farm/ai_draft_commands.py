"""Bounded durable draft receipts. Recovery never dispatches a model request.

Input fingerprints only; no prompts, credentials or screenshots. Identities are
never reused, including after result expiry or uncertain process termination.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager

from . import config

MAX_COMMANDS = 10000
MAX_RESULT_BYTES = 65536
RESULT_TTL = 24 * 60 * 60
PROCESS_ID = uuid.uuid4().hex


def _path():
    return config.DATA_DIR / 'ai_draft_commands.sqlite3'


def identity(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
        raise ValueError('Некорректный идентификатор черновика.')
    return value


@contextmanager
def _connect():
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    os.close(fd)
    os.chmod(path, 0o600)
    db = sqlite3.connect(path, timeout=10)
    try:
        db.execute('PRAGMA secure_delete=ON')
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS drafts '
                       '(id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, owner TEXT NOT NULL, '
                       'state TEXT NOT NULL, created REAL NOT NULL, completed REAL, result TEXT, connection TEXT)')
        yield db
    finally:
        db.close()


def _fingerprint(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':')).encode()).hexdigest()


def _expire(db):
    db.execute("UPDATE drafts SET state='expired', result=NULL WHERE state='completed' AND completed<?",
               (time.time() - RESULT_TTL,))


def _record(row):
    ident, owner, state, result = row
    if state == 'inflight' and owner != PROCESS_ID:
        state = 'unknown'
    rec = {'command_id': ident, 'state': state}
    if state == 'completed' and result:
        rec['result'] = json.loads(result)
    return rec


def claim(command_id, payload, connection=""):
    identity(command_id)
    fingerprint = _fingerprint(payload)
    with _connect() as db, db:
        db.execute('BEGIN IMMEDIATE')
        _expire(db)
        row = db.execute('SELECT id,owner,state,result,fingerprint FROM drafts WHERE id=?', (command_id,)).fetchone()
        if row:
            if row[4] != fingerprint:
                raise ValueError('Этот запрос черновика уже относится к другому описанию или контексту.')
            return _record(row[:4]), False
        if db.execute('SELECT COUNT(*) FROM drafts').fetchone()[0] >= MAX_COMMANDS:
            raise ValueError('Журнал черновиков заполнен. Новая генерация не начата.')
        db.execute('INSERT INTO drafts VALUES(?,?,?,?,?,NULL,NULL,?)',
                   (command_id, fingerprint, PROCESS_ID, 'inflight', time.time(), connection))
    return {'command_id': command_id, 'state': 'inflight'}, True


def get(command_id, connection=None):
    identity(command_id)
    if not _path().exists():
        return None
    with _connect() as db, db:
        _expire(db)
        row = db.execute('SELECT id,owner,state,result,connection FROM drafts WHERE id=?', (command_id,)).fetchone()
    if not row:
        return None
    rec = _record(row[:4])
    if connection is not None:
        rec['connection_current'] = row[4] == connection
    return rec


def complete(command_id, result):
    encoded = json.dumps(result, ensure_ascii=False, separators=(',', ':'))
    if len(encoded.encode()) > MAX_RESULT_BYTES:
        raise ValueError('Результат черновика слишком велик для восстановления.')
    with _connect() as db, db:
        db.execute("UPDATE drafts SET state='completed', completed=?, result=? WHERE id=? AND owner=? AND state='inflight'",
                   (time.time(), encoded, command_id, PROCESS_ID))


def uncertain(command_id):
    with _connect() as db, db:
        db.execute("UPDATE drafts SET state='unknown' WHERE id=? AND owner=? AND state='inflight'",
                   (command_id, PROCESS_ID))
