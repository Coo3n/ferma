"""Bounded, server-owned diagnostic follow-ups. Never dispatches a task."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid

from . import config
from .environment_requirements import EnvironmentRequirements, _freshness, _timestamp, evaluate_requirements
from .readiness_receipts import receipt_store
from .task_package_store import encoded

MAX_CARDS = 100
MAX_RECHECKS = 20
MAX_CARD_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 16 * 1024 * 1024
EVENT_RESERVE = 64 * 1024
PENDING_SECONDS = 45  # exceeds the checker's 20 second batch deadline


class FollowupError(ValueError):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def _iso():
    return datetime.now(timezone.utc).isoformat()


def _unavailable():
    return FollowupError('Исходная проверка недоступна или её условия повреждены. Выполните новое измерение.')


def _rules(value, revision):
    try:
        rules = EnvironmentRequirements.model_validate(value)
        if rules.revision != revision or not (rules.min_api or rules.apps or rules.emulator_policy == 'physical_only'):
            raise ValueError()
        return rules
    except (ValueError, TypeError):
        raise _unavailable() from None


def _expected(rules):
    values = {}
    if rules.min_api is not None:
        values['min_api'] = rules.min_api
    values.update({'app:'+app.package: app.version_code for app in rules.apps})
    if rules.emulator_policy != 'unspecified':
        values['emulator_policy'] = rules.emulator_policy
    return values


def _assessment(item, rules, *, historical=False, started=None):
    source = item.get('source_requirements_check', item.get('requirements_check')) if historical else item.get('requirements_check')
    if not isinstance(source, dict) or source.get('requirements_revision') != rules.revision:
        raise _unavailable()
    checks = source.get('checks')
    expected = _expected(rules)
    if not isinstance(checks, list) or len(checks) != len(expected):
        raise _unavailable()
    selected, seen = [], set()
    for check in checks:
        if not isinstance(check, dict):
            raise _unavailable()
        key = check.get('id')
        if not isinstance(key, str) or key not in expected or key in seen or check.get('expected') != expected[key]:
            raise _unavailable()
        seen.add(key)
        if check.get('status') not in ('matched','mismatch','unknown','not_applicable'):
            raise _unavailable()
        if check['status'] == 'not_applicable' and not (key == 'emulator_policy' and rules.emulator_policy == 'allow'):
            raise _unavailable()
        observed = check.get('observed')
        if observed is not None and (type(observed) not in (str,int) or isinstance(observed,str) and len(observed)>500):
            raise _unavailable()
        # Only the existing evaluator's comparison fields are retained.
        clean = {'id':key,'status':check['status'],'expected':expected[key],'observed':observed,
                 'observed_at':check.get('observed_at') if _timestamp(check.get('observed_at')) is not None else None}
        for field, limit in [('method',256),('reason',128),('action',500)]:
            value = check.get(field)
            if not isinstance(value, str) or len(value)>limit:
                raise _unavailable()
            clean[field] = value
        if not historical and clean['status'] != 'not_applicable':
            _, reason = _freshness(clean['observed_at'], time.time(), item.get('age_ms'))
            observation_start = _timestamp(item.get('observation_started_at'))
            if started is not None and (observation_start is None or observation_start < started or observation_start > time.time()):
                reason = 'observation_predates_recheck'
            if item.get('status') in ('error','offline'):
                reason = 'read_error'
            if reason:
                clean.update(status='unknown', reason=reason,
                    action='Измерение начато раньше перепроверки или его время неизвестно. Выполните новую проверку.' if reason=='observation_predates_recheck'
                    else 'Не удалось получить свежее измерение. Повторите проверку.')
        selected.append(clean)
    states = [check['status'] for check in selected if check['status'] != 'not_applicable']
    status = 'mismatch' if 'mismatch' in states else 'unknown' if 'unknown' in states else 'matched' if states else 'not_configured'
    if historical and source.get('status') != status:
        raise _unavailable()
    return {'status':status,'requirements_revision':rules.revision,'checks':selected}


def _observation(serial, item, rules, *, historical=False, started=None):
    if not isinstance(item, dict) or item.get('status') not in ('measured','partial','offline','error'):
        raise _unavailable()
    age = item.get('source_age_ms', item.get('age_ms')) if historical else item.get('age_ms')
    if age is not None and (type(age) not in (int,float) or not math.isfinite(age) or age<0):
        raise _unavailable()
    observation = {'serial':serial,'status':item['status'],
        'checked_at':item.get('checked_at') if _timestamp(item.get('checked_at')) is not None else None,
        'age_ms':age,'requirements_check':_assessment(item, rules, historical=historical, started=started)}
    if item['status'] in ('offline','error'):
        observation['error'] = {'code':item['status'],'message':'Телефон не подключён.' if item['status']=='offline' else 'Измерение недоступно. Повторите проверку.'}
    return observation


def _unknown(serial, rules):
    return {'serial':serial,'status':'error','checked_at':None,'age_ms':None,
            'requirements_check':evaluate_requirements(rules, now=time.time()),
            'error':{'code':'read_error','message':'Измерение не подтверждено. Повторите проверку отдельным действием.'}}


class Followups:
    def __init__(self, path, *, receipts=None, packages_path=None, checker=None, device_name=None):
        self.path = Path(path)
        self.receipts = receipts if receipts is not None else receipt_store()
        self.packages_path = Path(packages_path) if packages_path is not None else config.DATA_DIR/'task-packages.sqlite3'
        self.checker = checker
        self.device_name = device_name or (lambda serial: serial)

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        os.chmod(self.path, 0o600)
        db = sqlite3.connect(self.path, timeout=2)
        try:
            db.execute('CREATE TABLE IF NOT EXISTS cards (id TEXT PRIMARY KEY, source_key TEXT UNIQUE NOT NULL, data TEXT NOT NULL, pending_request TEXT, pending_at REAL)')
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _row(db, card_id):
        row = db.execute('SELECT data,pending_request,pending_at FROM cards WHERE id=?',(card_id,)).fetchone()
        if row is None:
            raise FollowupError('Сохранённая проверка не найдена.',404)
        return json.loads(row[0]), row[1], row[2]

    @staticmethod
    def _limits(db, data, *, card_id=None, reserve=0):
        size = len(encoded(data).encode())
        if size+reserve > MAX_CARD_BYTES:
            raise FollowupError('Достигнут предел размера проверки. Создайте новую карточку после нового измерения.')
        total = db.execute('SELECT COALESCE(SUM(length(CAST(data AS BLOB))),0) + COUNT(pending_request)*? FROM cards WHERE id != ?',
                           (EVENT_RESERVE, card_id or '')).fetchone()[0]
        if total+size+reserve > MAX_TOTAL_BYTES:
            raise FollowupError('Достигнут предел хранилища сохранённых проверок.')

    def _source(self, body):
        serial = body['serial']
        if 'receipt_id' in body:
            source = self.receipts.historical_device(body['receipt_id'], serial)
            if source is None:
                raise _unavailable()
            return source['requirements'], source['requirements_revision'], source['device']
        # Read the saved package evidence directly; constructing TaskPackageStore
        # or TaskPackages here could recover/mutate attempts or register runner hooks.
        if not self.packages_path.is_file():
            raise _unavailable()
        with sqlite3.connect(self.packages_path.resolve().as_uri()+'?mode=ro', uri=True) as db:
            row = db.execute('SELECT e.data,p.manifest,p.revision FROM readiness_evidence e JOIN packages p ON p.id=e.package_id JOIN commands c ON c.id=e.command_id AND c.package_id=e.package_id WHERE e.package_id=? AND e.command_id=?',
                             (body['package_id'],body['command_id'])).fetchone()
        if row is None:
            raise _unavailable()
        try:
            evidence, manifest = json.loads(row[0]), json.loads(row[1])
            if (evidence['status'] != 'recorded' or evidence['command_id'] != body['command_id']
                or evidence['manifest_revision'] != row[2] or manifest['package_id'] != body['package_id']
                or evidence['requirements_revision'] != manifest['requirements_revision']
                or serial not in evidence['checked_serials'] or serial not in {r['serial'] for r in manifest['rows']}):
                raise _unavailable()
            return manifest['requirements'], manifest['requirements_revision'], evidence['devices'][serial]
        except (KeyError, TypeError, ValueError):
            raise _unavailable() from None

    def create(self, body):
        if not isinstance(body,dict) or set(body) not in ({'receipt_id','serial'},{'package_id','command_id','serial'}) or any(not isinstance(v,str) or not v.strip() or len(v)>256 or any(ord(c)<32 for c in v) for v in body.values()):
            raise FollowupError('Укажите ровно один источник проверки и телефон.',422)
        source_key = hashlib.sha256(encoded(body).encode()).hexdigest()
        with self.connect() as db:
            existing = db.execute('SELECT data FROM cards WHERE source_key=?',(source_key,)).fetchone()
            if existing:
                return json.loads(existing[0])
        values, revision, item = self._source(body)
        rules = _rules(values, revision)
        baseline = _observation(body['serial'], item, rules, historical=True)
        if baseline['requirements_check']['status'] not in ('mismatch','unknown'):
            raise FollowupError('В исходной проверке нет расхождений или неизвестных условий.')
        now = _iso()
        card = {'id':uuid.uuid4().hex,'serial':body['serial'],'device_name':str(self.device_name(body['serial']))[:256],
                'created_at':now,'updated_at':now,'requirements':rules.model_dump(by_alias=True, exclude_none=True),
                'requirements_revision':revision,'source':{k:v for k,v in body.items() if k!='serial'},
                'baseline':baseline,'rechecks':[]}
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT data FROM cards WHERE source_key=?',(source_key,)).fetchone()
            if existing:
                return json.loads(existing[0])
            if db.execute('SELECT COUNT(*) FROM cards').fetchone()[0] >= MAX_CARDS:
                raise FollowupError('Сохранено максимальное число проверок: 100.')
            self._limits(db, card)
            db.execute('INSERT INTO cards(id,source_key,data) VALUES(?,?,?)',(card['id'],source_key,encoded(card)))
        return card

    def _finish(self, db, card, request_id, observation):
        before = {check['id']:check for check in card['baseline']['requirements_check']['checks']}
        changes = []
        for check in observation['requirements_check']['checks']:
            prior = before[check['id']]
            status = ('unknown' if check['status']=='unknown' else 'remaining' if check['status']=='mismatch'
                      else 'resolved' if check['status']=='matched' and prior['status']=='mismatch'
                      else 'confirmed' if check['status']=='matched' and prior['status']=='unknown' else 'unchanged')
            changes.append({'id':check['id'],'before':deepcopy(prior),'after':deepcopy(check),'status':status})
        now = _iso()
        event = {'id':uuid.uuid4().hex,'request_id':request_id,'checked_at':now,'observation':observation,'changes':changes}
        if len(encoded(event).encode())>EVENT_RESERVE:
            raise FollowupError('Результат превышает предел размера проверки.')
        card['rechecks'].append(event)
        card['updated_at'] = now
        self._limits(db,card,card_id=card['id'])
        db.execute('UPDATE cards SET data=?,pending_request=NULL,pending_at=NULL WHERE id=?',(encoded(card),card['id']))
        return card

    def _recover(self, db, card, pending, at):
        if pending and (not isinstance(at,(int,float)) or not math.isfinite(at) or time.time()-at>=PENDING_SECONDS or time.time()<at):
            rules = _rules(card['requirements'],card['requirements_revision'])
            card = self._finish(db,card,pending,_unknown(card['serial'],rules))
            return card, None, None
        return card,pending,at

    def get(self, card_id):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            card, pending, at = self._row(db,card_id)
            return self._recover(db,card,pending,at)[0]

    def list(self):
        with self.connect() as db:
            ids = [row[0] for row in db.execute('SELECT id FROM cards')]
        items = []
        for card_id in ids:
            card = self.get(card_id)
            latest = card['rechecks'][-1]['observation'] if card['rechecks'] else card['baseline']
            items.append({**{k:card[k] for k in ('id','serial','device_name','created_at','updated_at','requirements_revision')},
                          'baseline_status':card['baseline']['requirements_check']['status'],
                          'latest_status':latest['requirements_check']['status'],'recheck_count':len(card['rechecks'])})
        return {'items':sorted(items,key=lambda item:item['updated_at'],reverse=True),'limits':{'cards':MAX_CARDS,'rechecks':MAX_RECHECKS}}

    def _claim(self, card_id, request_id):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            card,pending,at = self._recover(db,*self._row(db,card_id))
            if any(item['request_id']==request_id for item in card['rechecks']):
                return card, None
            if pending:
                raise FollowupError('Этот телефон уже перепроверяется. Получите сохранённый результат позже.')
            if len(card['rechecks'])>=MAX_RECHECKS:
                raise FollowupError('Достигнут предел: 20 перепроверок карточки.')
            self._limits(db,card,card_id=card_id,reserve=EVENT_RESERVE)
            started = time.time()
            db.execute('UPDATE cards SET pending_request=?,pending_at=? WHERE id=?',(request_id,started,card_id))
            return card,started

    def recheck(self, card_id, request_id):
        if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}',request_id):
            raise FollowupError('Укажите идентификатор запроса длиной до 64 символов.',422)
        card, started = self._claim(card_id,request_id)
        if started is None:
            return card
        rules = _rules(card['requirements'],card['requirements_revision'])
        try:
            result = self.checker.check([card['serial']],force=True,requirements=rules,
                                       save=lambda *a, **k: {'saved':False,'error_code':'not_collected'})
            observation = _observation(card['serial'],result['devices'][card['serial']],rules,started=started)
        except Exception:
            # Never persist raw transport exception text or fabricate observations.
            observation = _unknown(card['serial'],rules)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            current,pending,at = self._recover(db,*self._row(db,card_id))
            if pending != request_id:
                return current
            return self._finish(db,current,request_id,observation)


def get_service():
    from .api.device_capabilities import readiness_checker
    from .devices import registry
    def name(serial):
        device = registry.get(serial)
        return (device.label or device.model or serial) if device else serial
    return Followups(config.DATA_DIR/'diagnostic-followups.sqlite3', checker=readiness_checker, device_name=name)
