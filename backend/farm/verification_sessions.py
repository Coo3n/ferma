"""Bounded, one-use diagnostic sessions. A device ID never proves a human."""
import base64
import hashlib
import hmac
import json
import math
from pathlib import Path
import secrets
import re
import sqlite3
import time
from contextlib import contextmanager

TTL=300
MAX_ENVELOPE=524288

class SessionError(ValueError):
    pass


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def valid_challenge(value):
    return isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9_-]{43}",value) is not None


def strict_json(raw):
    def pairs(items):
        out={}
        for k,v in items:
            if k in out: raise ValueError('duplicate key')
            out[k]=v
        return out
    def constant(value):raise ValueError('nonfinite value')
    def finite_float(value):
        result=float(value)
        if not math.isfinite(result):raise ValueError('nonfinite value')
        return result
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=constant,parse_float=finite_float)


def parse_envelope(raw):
    try:
        if not isinstance(raw,str) or len(raw.encode('utf-8'))>MAX_ENVELOPE: raise ValueError()
        obj=strict_json(raw)
        if not isinstance(obj,dict) or type(obj.get('schema_version')) is not int or obj.get('schema_version')!=2: raise ValueError()
        for name in ('session_id','challenge'):
            if not isinstance(obj.get(name),str) or not 1<=len(obj[name])<=128: raise ValueError()
        if not valid_challenge(obj['challenge']):raise ValueError()
        if not isinstance(obj.get('payload'),str) or len(obj['payload'].encode())>300000:raise ValueError()
        payload=strict_json(obj['payload'])
        if not isinstance(payload,dict) or any(payload.get(k)!=obj[k] for k in ('session_id','challenge')):raise ValueError()
        if not isinstance(obj.get('certificate_chain'),list) or len(obj['certificate_chain'])>8:raise ValueError()
        if any(not isinstance(x,str) or len(x)>20000 for x in obj['certificate_chain']):raise ValueError()
        if not isinstance(obj.get('signature'),str) or len(obj['signature'])>2048:raise ValueError()
        return obj,payload
    except (ValueError,TypeError,RecursionError,UnicodeError):
        raise SessionError('Нет корректного отчёта новой сессии. Начните сессию и сохраните отчёт в Device Lab.') from None


class SessionStore:
    def __init__(self,path):self.path=Path(path)

    @contextmanager
    def db(self):
        conn=None
        try:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            conn=sqlite3.connect(self.path,timeout=3);conn.row_factory=sqlite3.Row
            conn.execute('PRAGMA secure_delete=ON')
            conn.execute('CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, device TEXT NOT NULL, challenge TEXT NOT NULL, request_hash TEXT NOT NULL, issued_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, state TEXT NOT NULL, result TEXT)')
            conn.execute('CREATE INDEX IF NOT EXISTS sessions_device ON sessions(device,issued_at)');conn.commit()
            yield conn
        except (sqlite3.Error,OSError):
            raise SessionError('Хранилище сессий недоступно. Повторите позже.') from None
        finally:
            if conn:conn.close()

    @staticmethod
    def device(serial):return hashlib.sha256(serial.encode()).hexdigest()
    @staticmethod
    def record(row,now):
        if row is None:return None
        result=dict(row);result.pop('device',None)
        result['result']=json.loads(result['result']) if result['result'] else None
        if result['state'] in {'pending','processing'} and now>=result['expires_at']:result['state']='expired'
        return result

    def create(self,serial,now=None):
        now=int(time.time() if now is None else now);id=secrets.token_urlsafe(24);challenge=b64url(secrets.token_bytes(32));device=self.device(serial)
        request_hash=b64url(hashlib.sha256(('farm-diagnostics-v2\n'+id+'\n'+challenge+'\n'+device).encode()).digest())
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute("UPDATE sessions SET state='superseded' WHERE device=? AND state='pending'",(device,))
            db.execute('INSERT INTO sessions VALUES (?,?,?,?,?,?,?,NULL)',(id,device,challenge,request_hash,now,now+TTL,'pending'))
            db.execute('DELETE FROM sessions WHERE device=? AND id NOT IN (SELECT id FROM sessions WHERE device=? ORDER BY issued_at DESC,rowid DESC LIMIT 20)',(device,device))
            db.execute('DELETE FROM sessions WHERE id NOT IN (SELECT id FROM sessions ORDER BY issued_at DESC,rowid DESC LIMIT 1000)')
            db.commit();return self.record(db.execute('SELECT * FROM sessions WHERE id=?',(id,)).fetchone(),now)

    def get(self,serial,id,now=None):
        now=int(time.time() if now is None else now)
        with self.db() as db:r=db.execute('SELECT * FROM sessions WHERE id=? AND device=?',(id,self.device(serial))).fetchone()
        if r is None:raise SessionError('Сессия этого телефона не найдена.')
        return self.record(r,now)

    def latest(self,serial,now=None):
        now=int(time.time() if now is None else now)
        with self.db() as db:return self.record(db.execute('SELECT * FROM sessions WHERE device=? ORDER BY issued_at DESC,rowid DESC LIMIT 1',(self.device(serial),)).fetchone(),now)

    def claim(self,serial,id,challenge,now=None):
        now=int(time.time() if now is None else now)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE');r=db.execute('SELECT * FROM sessions WHERE id=? AND device=?',(id,self.device(serial))).fetchone()
            if not valid_challenge(challenge) or r is None or r['state']!='pending' or not r['issued_at']<=now<r['expires_at'] or not hmac.compare_digest(r['challenge'],challenge):
                raise SessionError('Сессия просрочена, уже использована или относится к другому телефону. Начните новую.')
            db.execute("UPDATE sessions SET state='processing' WHERE id=?",(id,));db.commit()
            out=self.record(r,now);out['state']='processing';return out

    def finish(self,serial,id,result,now=None):
        payload=json.dumps(result,ensure_ascii=False,allow_nan=False)
        if len(payload.encode())>65536:raise SessionError('Слишком большой итог сессии.')
        with self.db() as db:
            n=db.execute("UPDATE sessions SET state='completed',result=? WHERE id=? AND device=? AND state='processing'",(payload,id,self.device(serial))).rowcount
            if n!=1:raise SessionError('Сессия уже завершена или недоступна.')
            db.commit()

    def fail(self,serial,id):
        with self.db() as db:
            db.execute("UPDATE sessions SET state='failed' WHERE id=? AND device=? AND state IN ('pending','processing')",(id,self.device(serial)));db.commit()
