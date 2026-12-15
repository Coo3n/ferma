"""Small, read-only alert projection. QA reports never modify Device Lab evidence."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
import hashlib
import sqlite3
import time

from . import config, service_outcomes, verification_service
from .devices import registry
from .verification_sessions import SessionStore, strict_json

QA_CHECKS = frozenset({
    'login', 'upload', 'publish', 'sync', 'web_challenge', 'app_token',
    'request_signature', 'purchase_signature', 'app_integrity', 'device_policy', 'photo_signature',
})
PRIORITY = {'rejected': 0, 'unavailable': 1, 'passed': 2, 'expired': 3}
SESSION_LAYERS = frozenset({'keystore','play','network','interaction','sensors','geo'})
TTL = 15 * 60
MAX_ITEMS = 500
MAX_STORED = 2500
MAX_INPUT = 512
BAD_INPUT = ('Принимаются только телефон фермы, тип проверки и итог QA. '
             'Не отправляйте токены, ключи, подписи или данные пользователей.')


class LimitReached(Exception):
    pass


class UnknownPhone(Exception):
    pass


def _path():
    return config.DATA_DIR / 'qa-check-status.sqlite3'


def _item(serial, source, check, status, checked, expiry, now, revision):
    if expiry <= now:
        status = 'expired'
    key = f'{serial}\n{source}\n{check}\n{status}\n{checked}\n{revision}'
    return {'id': hashlib.sha256(key.encode()).hexdigest()[:32],
            'serial': serial, 'source': source, 'check': check, 'status': status,
            'checked_at': checked, 'expires_at': expiry}


def _validate(serial, check, status):
    if (not all(isinstance(s, str) for s in (serial, check, status))
            or not 1 <= len(serial) <= 256 or not serial.isprintable()
            or check not in QA_CHECKS or status not in ('rejected', 'unavailable', 'passed')):
        raise ValueError(BAD_INPUT)


def parse_payload(raw):
    try:
        if len(raw) > MAX_INPUT:
            raise ValueError
        data = strict_json(raw.decode('utf-8'))
        if not isinstance(data, dict) or set(data) != {'serial', 'check', 'status'}:
            raise ValueError
        _validate(**data)
        return data
    except (ValueError, RecursionError, UnicodeError):
        raise ValueError(BAD_INPUT) from None


def submit(serial, check, status):
    """Deduplicate live state without refreshing its lifetime. Clock and source are server-owned."""
    _validate(serial, check, status)
    if registry.get(serial) is None:
        raise UnknownPhone
    now = int(time.time())
    device = SessionStore.device(serial)
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('''CREATE TABLE IF NOT EXISTS reports (
            device TEXT, kind TEXT, status TEXT, stamp INTEGER, revision INTEGER,
            PRIMARY KEY(device,kind))''')
        db.execute('CREATE TABLE IF NOT EXISTS rate (device TEXT, kind TEXT, stamp INTEGER)')
        old = db.execute('SELECT status,stamp,revision FROM reports WHERE device=? AND kind=?',
                         (device, check)).fetchone()
        duplicate = bool(old and old[0] == status and old[1] <= now < old[1] + TTL)
        if duplicate:
            _, checked, revision = old
        else:
            db.execute('DELETE FROM rate WHERE stamp<=?', (now - 60,))
            total, recent = db.execute('SELECT count(*),sum(device=? AND kind=?) FROM rate',
                                       (device, check)).fetchone()
            if total >= 120 or (recent or 0) >= 6:
                raise LimitReached
            db.execute('INSERT INTO rate VALUES(?,?,?)', (device, check, now))
            checked, revision = now, old[2]+1 if old else 1
            db.execute('INSERT OR REPLACE INTO reports VALUES(?,?,?,?,?)',
                       (device, check, status, checked, revision))
            db.execute('DELETE FROM reports WHERE stamp<=?', (now - 86400,))
            db.execute('DELETE FROM reports WHERE rowid IN (SELECT rowid FROM reports '
                       'ORDER BY stamp DESC,rowid DESC LIMIT -1 OFFSET ?)', (MAX_STORED,))
    return {'item': _item(serial, 'qa', check, status, checked, checked+TTL, now, revision),
            'duplicate': duplicate}


def _rows(path, sql, args=()):
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=1)) as db:
        yield from db.execute(sql, args)


def _seconds(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            return int(stamp.timestamp())
    except (ValueError, OverflowError, OSError):
        pass
    return None


def _session_status(result):
    if not isinstance(result, dict) or result.get('requires_recheck') is not False:
        return 'unavailable'
    layers = result.get('layers')
    if not isinstance(layers, list) or not all(isinstance(layer, dict) and isinstance(layer.get('id'), str)
                                               and isinstance(layer.get('status'), str) for layer in layers):
        return 'unavailable'
    if any(layer.get('status') == 'rejected' and layer.get('id') in SESSION_LAYERS for layer in layers):
        return 'rejected'
    # Warnings and incomplete evidence are not service refusals.
    if (result.get('decision') == 'no_obvious_anomalies'
            and result.get('authenticated_telemetry') is True and len(layers) == len(SESSION_LAYERS)
            and {layer['id'] for layer in layers} == SESSION_LAYERS
            and all(layer.get('status') in ('verified', 'observed') for layer in layers)):
        return 'passed'
    return 'unavailable'


def _devices(phones, now):
    # Reuse the current policy projection and load only the latest settled result per device.
    # A pending retry does not remove a previous failure.
    sql = '''SELECT device, issued_at, expires_at, state, result, rowid FROM sessions WHERE rowid IN
             (SELECT max(rowid) FROM sessions WHERE state IN ('completed','failed')
              OR (state IN ('processing','pending') AND expires_at<=?) GROUP BY device) LIMIT 1000'''
    for key, issued, expiry, state, raw, revision in _rows(verification_service.store().path, sql, (now,)):
        if key not in phones:
            continue
        checked, status = issued, 'unavailable'
        if state == 'completed' and raw and now < expiry:
            try:
                result = verification_service.public_session({
                    'id': '', 'issued_at': issued, 'expires_at': expiry,
                    'state': state, 'result': strict_json(raw)})['result']
                status = _session_status(result)
                if isinstance(result, dict):
                    stamp = _seconds(result.get('checked_at'))
                    if stamp is not None and issued <= stamp <= now:
                        checked = stamp
            except (ValueError, RecursionError, TypeError):
                pass
        yield _item(phones[key], 'device_lab', 'device_session', status, checked, expiry, now, revision)


def _service(phones, now):
    decisions = {'deny': 'rejected', 'allow': 'passed', 'challenge': 'unavailable'}
    latest = {}
    sql = '''SELECT device_key,decided_at,outcome FROM outcomes
             ORDER BY decided_at DESC,rowid DESC LIMIT ?'''
    for key, at, outcome in _rows(service_outcomes.outcome_store().path, sql, (service_outcomes.TOTAL,)):
        stamp = _seconds(at)
        if key not in phones or stamp is None or stamp > now or outcome not in decisions:
            continue
        status = decisions[outcome]
        current = latest.get(key)
        if not current or (stamp, -PRIORITY[status]) > (current[0], -PRIORITY[current[1]]):
            latest[key] = (stamp, status)
    for key, (stamp, status) in latest.items():
        yield _item(phones[key], 'service_qa', 'service_decision', status, stamp, stamp+TTL, now, 0)


def overview():
    now = int(time.time())
    phones = {SessionStore.device(d.serial): d.serial for d in registry.all()}
    items = list(_devices(phones, now))
    items.extend(_service(phones, now))
    for key, check, status, stamp, revision in _rows(
            _path(), 'SELECT device,kind,status,stamp,revision FROM reports '
                     'WHERE stamp>? AND stamp<=? LIMIT ?', (now-86400, now, MAX_STORED)):
        if key in phones and check in QA_CHECKS and status in PRIORITY:
            items.append(_item(phones[key], 'qa', check, status, stamp, stamp+TTL, now, revision))
    counts = dict.fromkeys(PRIORITY, 0)
    for item in items:
        counts[item['status']] += 1
    items.sort(key=lambda i: (PRIORITY[i['status']], -i['checked_at'], i['id']))
    return {'items': items[:MAX_ITEMS], 'counts': counts, 'truncated': len(items)>MAX_ITEMS}
