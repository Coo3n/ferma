"""Durable AI trial receipts, separate from the legacy best-effort run history.

A claim is committed BEFORE runner.submit. The runner queue is not transactional:
an interrupted claim stays unknown and is never automatically enqueued again.
Command identities are never evicted/reused; a hard bound fails closed.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

from . import config

MAX_COMMANDS = 10000
# Only successful submit() returns enter this cache. It bridges receipt IO
# failure within this process, never infers enqueue from runner job registration.
_accepted = {}


def _path():
    return config.DATA_DIR / 'ai_trial_commands.sqlite3'


@contextmanager
def _connect():
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    try:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS commands '
                       '(id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, record TEXT NOT NULL)')
            yield db
    finally:
        db.close()


def fingerprint(payload):
    return json.dumps({k: payload[k] for k in ('scenario_key', 'version', 'serial', 'confirm_risky')},
                      sort_keys=True, separators=(',', ':'))


def lookup(command_id, payload):
    if not _path().exists():
        return None
    with _connect() as db:
        row = db.execute('SELECT fingerprint,record FROM commands WHERE id=?', (command_id,)).fetchone()
    if not row:
        return None
    if row[0] != fingerprint(payload):
        raise ValueError('Эта команда уже относится к другой версии, телефону или подтверждению риска.')
    return json.loads(row[1])


def claim(command_id, payload):
    with _connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT fingerprint,record FROM commands WHERE id=?', (command_id,)).fetchone()
        if row:
            if row[0] != fingerprint(payload):
                raise ValueError('Эта команда уже относится к другому запросу.')
            return json.loads(row[1]), False
        if db.execute('SELECT COUNT(*) FROM commands').fetchone()[0] >= MAX_COMMANDS:
            raise ValueError('Журнал AI-проверок заполнен. Новый запуск не создан.')
        rec = {**payload, 'command_id': command_id, 'run_id': uuid.uuid4().hex,
               'job_id': None, 'state': 'unknown', 'started_at': time.time()}
        db.execute('INSERT INTO commands VALUES(?,?,?)', (command_id, fingerprint(payload), json.dumps(rec)))
    return rec, True


def accept(rec, job_id):
    accepted = {**rec, 'state': 'accepted', 'job_id': job_id}
    with _connect() as db:
        db.execute('UPDATE commands SET record=? WHERE id=?', (json.dumps(accepted), rec['command_id']))
    _accepted.pop((str(_path()), rec['command_id']), None)
    return accepted


def reject_capacity(rec):
    """Only a typed, pre-publication refusal can close an unknown claim."""
    rejected = {**rec, 'state': 'rejected_capacity', 'job_id': None}
    with _connect() as db:
        db.execute('UPDATE commands SET record=? WHERE id=?', (json.dumps(rejected), rec['command_id']))
    return rejected


def remember_accepted(rec, job_id):
    accepted = {**rec, 'state': 'accepted', 'job_id': job_id}
    _accepted[(str(_path()), rec['command_id'])] = accepted
    return accepted


def accepted_in_process(rec):
    return _accepted.get((str(_path()), rec['command_id']))


def all_runs():
    if not _path().exists():
        return []
    with _connect() as db:
        return [json.loads(row[0]) for row in db.execute('SELECT record FROM commands ORDER BY rowid')]


def get_run(run_id):
    return next((rec for rec in all_runs() if rec['run_id'] == run_id), None)
