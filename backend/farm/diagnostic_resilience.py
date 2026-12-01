"""Bounded self-test of our validators; synthetic inputs, no phones or external calls."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import tempfile
import time

from .interaction_analysis import analyze
from .diagnostic_mutations import evaluate_mutations
from .verification_sessions import SessionStore, SessionError, parse_envelope
from .verification_network import sign, make_receipt, validate_receipt, ProbeError
from .verification_service import POLICY_VERSION

SUITE_VERSION = 2
CODE_VERSION = hashlib.sha256(b''.join((Path(__file__).parent / name).read_bytes() for name in (
    'diagnostic_resilience.py', 'diagnostic_mutations.py', 'interaction_analysis.py', 'verification_sessions.py',
    'verification_network.py', 'verification_service.py'))).hexdigest()[:16]


class ResilienceBusy(Exception): pass
class ResilienceStorageError(Exception): pass


def sample():
    touches=[]
    for start in (1100,2100):
        for offset,action in ((0,0),(50,2),(100,2),(150,2),(200,1)):
            t=start+offset
            touches.append(dict(event_time_ms=t,event_elapsed_ns=t*1000000,action=action,
                x=20+offset,y=30,pressure=.5,size=.2,source=4098,tool_type=1,flags=0,pointer_count=1))
    return dict(capture_start_elapsed_ns=1000000000,capture_end_elapsed_ns=4000000000,
        session_elapsed_ms=3000,touches=touches,sensor_samples=[
            dict(type=kind,timestamp_ns=1000000000+i*100000000,values=vec)
            for i in range(30) for kind,vec in ((1,[0,0,9.81]),(4,[0,.2,0]))])


def telemetry_case(kind):
    data=sample();check='touch_sequence';expected=False
    if kind=='compressed_elapsed':
        for r in data['touches']:r['event_elapsed_ns']=1100000000+(r['event_time_ms']-1100)*100000
        check='touch_clock_consistency'
    elif kind=='uptime_after_elapsed':
        for r in data['touches']:r['event_time_ms']+=10000
        check='touch_clock_consistency'
    elif kind=='pointer_jump':data['touches'][1]['pointer_count']=2
    elif kind=='pointer_down_one':data['touches'][1]['action']=5
    elif kind=='pointer_up_one':data['touches'][1]['action']=6
    elif kind=='up_multiple':data['touches'][4]['pointer_count']=2
    elif kind=='nested_down':data['touches'][1]['action']=0
    elif kind=='after_up':data['touches'][5]['action']=2
    elif kind=='stale_touches':
        for r in data['touches']:r['event_elapsed_ns']-=1000000000
        check='touch_capture_window'
    elif kind=='future_touches':
        for r in data['touches']:r['event_elapsed_ns']+=4000000000
        check='touch_capture_window'
    elif kind=='reverse_clock':
        data['touches'][1]['event_elapsed_ns']=1000000000;check='touch_elapsed_monotonic'
    elif kind=='missing_clock':
        data['touches'][1].pop('event_elapsed_ns');check='touch_capture_window';expected=None
    elif kind=='long_window':
        data.update(capture_end_elapsed_ns=60000000000,session_elapsed_ms=59000);check='capture_window'
    elif kind=='sensor_hole':
        data['sensor_samples']=[r for r in data['sensor_samples'] if not 1200000000<r['timestamp_ns']<2200000000];check='sensor_touch_coverage'
    elif kind=='sensor_reorder':
        data['sensor_samples'][4]['timestamp_ns']=1000000000;check='sensor_monotonic'
    elif kind=='sensor_outside':
        data['sensor_samples'][0]['timestamp_ns']=0;check='sensor_capture_window'
    elif kind=='sensor_nan':
        data['sensor_samples'][0]['values'][0]=float('nan');check='sensor_validity'
    elif kind=='sensor_overflow':
        data['sensor_samples']*=11;check='sensor_samples';expected=None
    elif kind=='touch_overflow':
        data['touches']*=25;check='touch_events';expected=None
    elif kind=='touch_type':
        data['touches'][0]['action']=True;check='touch_validity'
    elif kind=='control':check='complete_gestures';expected=2
    elif kind=='multitouch_control':
        for r in data['touches']:r['event_time_ms']-=1000
        for index,action,count in ((1,5,2),(2,2,2),(3,6,2)):data['touches'][index].update(action=action,pointer_count=count)
        check='complete_gestures';expected=2
    rows={r['id']:r for r in analyze(data,max_capture_ms=5000)}
    actual=rows.get(check)
    ok=actual is not None and type(actual['value']) is type(expected) and actual['value']==expected
    if kind.endswith('control'):
        ok=ok and not any(r['status']=='attention' for r in rows.values()) and rows.get('sensor_touch_coverage',{}).get('value') is True
    values={True:'да',False:'нет',None:'недостаточно данных'}
    value=actual['value'] if actual else None
    rendered=values[value] if type(value) is bool or value is None else str(value)
    return ok, (actual['title']+': '+rendered) if actual else 'Ожидаемая проверка отсутствует'


def malformed_case(kind):
    payload={'session_id':'local','challenge':'a'*43}
    envelope={'schema_version':2,**payload,'payload':json.dumps(payload),'certificate_chain':[],'signature':''}
    if kind=='schema_float':envelope['schema_version']=2.0
    elif kind=='numeric_overflow':envelope['payload']='{"session_id":"local","challenge":"'+('a'*43)+'","n":1e309}'
    elif kind=='duplicate':envelope['payload']='{"session_id":"local","session_id":"local","challenge":"'+('a'*43)+'"}'
    elif kind=='nan':envelope['payload']=json.dumps({**payload,'number':float('nan')})
    elif kind=='deep':envelope['payload']=json.dumps(payload)[:-1]+',"x":'+('['*1200)+'0'+(']'*1200)+'}'
    elif kind=='binding':envelope['payload']=json.dumps({**payload,'challenge':'b'*43})
    elif kind=='oversize':envelope['payload']=json.dumps({**payload,'padding':'x'*300001})
    elif kind=='chain_type':envelope['certificate_chain']={}
    try:parse_envelope(json.dumps(envelope))
    except SessionError:return kind!='control','Парсер отклонил отчёт'
    return kind=='control','Парсер принял отчёт'


def session_case(kind):
    with tempfile.TemporaryDirectory(prefix='farm-resilience-') as folder:
        store=SessionStore(Path(folder)/'sessions.sqlite3');session=store.create('synthetic-a',now=1000)
        serial='synthetic-b' if kind=='device' else 'synthetic-a'
        nonce='b'*43 if kind=='challenge' else session['challenge']
        if kind=='replay':store.claim(serial,session['id'],nonce,now=1001)
        if kind=='superseded':store.create(serial,now=1001)
        now=1300 if kind=='expired' else 999 if kind=='future' else 1002
        try:store.claim(serial,session['id'],nonce,now=now)
        except SessionError:return kind!='control','Сессия отклонена'
        return kind=='control','Сессия принята'


def network_case(kind):
    key=secrets.token_bytes(32)
    req=sign(dict(kind='request',session_id='local',nonce='a'*43,iat=1000,exp=1300),key)
    receipt=make_receipt(req,key,'192.0.2.1','TLSv1.3','TEST_CIPHER',1460,now=1001)
    token=req if kind=='reflection' else receipt
    if kind=='signature':
        raw,sig=token.split('.');token=raw+'.'+('A' if sig[0]!='A' else 'B')+sig[1:]
    if kind=='claims':
        import base64
        raw,sig=token.split('.');obj=json.loads(base64.urlsafe_b64decode(raw+'='*(-len(raw)%4)));obj['ip']='192.0.2.2'
        from .verification_sessions import b64url
        token=b64url(json.dumps(obj).encode())+'.'+sig
    try:
        validate_receipt(token,key,'other' if kind=='binding' else 'local','a'*43,1000,1300,now=1300 if kind=='expired' else 1002)
    except ProbeError:return kind!='control','Подпись, привязка или срок отклонены'
    return kind=='control','Квитанция принята'


TELEMETRY_CASES = [
 ('compressed_elapsed','Сжатое время касаний'),('uptime_after_elapsed','Uptime больше elapsedRealtime'),
 ('pointer_jump','Появление пальца без события'),('pointer_down_one','POINTER_DOWN с одним пальцем'),
 ('pointer_up_one','POINTER_UP с одним пальцем'),('up_multiple','Завершение жеста с лишним пальцем'),
 ('nested_down','Повторный DOWN внутри жеста'),('after_up','Продолжение после UP'),
 ('stale_touches','Касания до начала записи'),('future_touches','Касания после конца записи'),
 ('reverse_clock','Часы касания идут назад'),('missing_clock','Удалены часы одного события'),
 ('long_window','Запись старше серверной сессии'),('sensor_hole','Разрыв сенсоров внутри записи'),
 ('sensor_reorder','Переставлены сэмплы сенсора'),('sensor_outside','Сенсор за границей записи'),
 ('sensor_nan','Неопределённое число в сенсоре'),('sensor_overflow','Превышен буфер сенсоров'),
 ('touch_overflow','Превышен буфер касаний'),('touch_type','Булево значение вместо action'),
 ('control','Контроль: согласованная запись'),('multitouch_control','Контроль: мультитач и смещение после сна')]


def execute_cases():
    cases=[]
    def run_case(group,key,title,operation,control=False):
        expected='Корректный пример принят' if control else 'Подмена отклонена или данных недостаточно'
        try:
            ok,actual=operation(key)
            status=('control_passed' if ok else 'control_failed') if control else ('detected' if ok else 'missed')
        except Exception:
            status='error';actual='Проверяющий код завершился ошибкой; обнаружение не засчитано'
        cases.append(dict(id=group+'_'+key,group=group,title=title,status=status,expected=expected,actual=actual,
            action='Проверьте обработчик и повторите прогон.' if status in ('missed','error','control_failed') else ''))
    for key,title in TELEMETRY_CASES:run_case('telemetry',key,title,telemetry_case,key.endswith('control'))
    for key,title in [('schema_float','Дробная версия схемы'),('numeric_overflow','Число с переполнением'),('duplicate','Повтор ключа JSON'),('nan','NaN в JSON'),('deep','Чрезмерная вложенность'),('binding','Разные challenge внутри отчёта'),('oversize','Слишком большой payload'),('chain_type','Неверный тип цепочки'),('control','Контроль: корректный формат отчёта')]:
        run_case('parser',key,title,malformed_case,key=='control')
    for key,title in [('replay','Повтор уже использованной сессии'),('device','Сессия другого телефона'),('challenge','Другой challenge'),('expired','Истёкшая сессия'),('future','Сессия из будущего'),('superseded','Сессия заменена новой'),('control','Контроль: действительная сессия')]:
        run_case('session',key,title,session_case,key=='control')
    for key,title in [('signature','Повреждённая подпись квитанции'),('claims','Изменён IP без переподписи'),('reflection','Request token вместо квитанции'),('binding','Квитанция другой сессии'),('expired','Истёкшая квитанция'),('control','Контроль: действительная HMAC-квитанция')]:
        run_case('network',key,title,network_case,key=='control')
    cases.extend(evaluate_mutations(sample(),analyze))
    for key,title,detail in [
        ('google','Живая Google Play Integrity','Нужны настроенный Google Cloud и реальное приложение.'),
        ('keystore','Подлинная аппаратная аттестация','Нужен физический телефон и настоящая цепочка сертификатов.'),
        ('coherent','Подмена с действительной аттестацией и relay','Локальные мутации не проверяют создание поддельной подписи или передачу через доверенное устройство.')]:
        cases.append(dict(id='scope_'+key,group='scope',title=title,status='not_tested',expected='Отдельная проверка',actual=detail,action=''))
    return cases


def _connect(path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=0)
    try:
        db.execute('CREATE TABLE IF NOT EXISTS resilience_runs (seq INTEGER PRIMARY KEY AUTOINCREMENT, report TEXT NOT NULL)')
        db.commit()
        return db
    except Exception:
        db.close();raise


def _public(report):
    return {**report,'requires_recheck':report.get('code_version')!=CODE_VERSION or report.get('suite_version')!=SUITE_VERSION}


def history(path):
    db=None
    try:
        db=_connect(path)
        return dict(items=[_public(json.loads(row[0])) for row in db.execute('SELECT report FROM resilience_runs ORDER BY seq DESC LIMIT 20')],code_version=CODE_VERSION,suite_version=SUITE_VERSION)
    except (OSError,sqlite3.Error,ValueError):raise ResilienceStorageError() from None
    finally:
        if db:db.close()


def run(path):
    db=None
    try:
        db=_connect(path);db.execute('BEGIN IMMEDIATE')
        started=time.monotonic();cases=execute_cases();counts=Counter(c['status'] for c in cases)
        summary={key:counts[key] for key in ('detected','missed','error','control_passed','control_failed','not_tested')}
        # A missing catalog is never a successful run.
        status='attention' if counts['missed'] or counts['error'] or counts['control_failed'] or not counts['detected'] or not counts['control_passed'] else 'completed'
        report=dict(id=secrets.token_hex(12),checked_at=datetime.now(timezone.utc).isoformat(),
            code_version=CODE_VERSION,suite_version=SUITE_VERSION,policy_version=POLICY_VERSION,
            duration_ms=round((time.monotonic()-started)*1000),status=status,summary=summary,cases=cases,
            human_presence='not_established',requires_recheck=False)
        db.execute('INSERT INTO resilience_runs(report) VALUES (?)',(json.dumps(report,ensure_ascii=False,allow_nan=False),))
        db.execute('DELETE FROM resilience_runs WHERE seq NOT IN (SELECT seq FROM resilience_runs ORDER BY seq DESC LIMIT 20)')
        db.commit();return report
    except sqlite3.OperationalError as error:
        if 'locked' in str(error):raise ResilienceBusy() from None
        raise ResilienceStorageError() from None
    except (OSError,sqlite3.Error):raise ResilienceStorageError() from None
    finally:
        if db:db.close()
