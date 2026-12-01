"""Orchestrate fresh device sessions and independent evidence layers."""
from datetime import datetime,timezone
import importlib.util
import os
import re
import shlex
import time
from . import adb,config,diagnostic_lab
from .verification_sessions import SessionStore,SessionError,parse_envelope,MAX_ENVELOPE
from .interaction_analysis import analyze
from .verification_network import configuration as network_configuration,request_token,analyze_network
from .attestation_verifier import verify_keystore,_ADAPTER
from .play_integrity_verifier import verify_play_integrity

POLICY_VERSION=3
SIGNING_CERT_SHA256='3d1741547fc1f87e334bb08d7e03fab27a3323adbc58b93a0ccf56d81461dc28'


def store():return SessionStore(config.DATA_DIR/'verification-sessions.sqlite3')


def public_session(session):
    if session is None:return None
    public={k:session[k] for k in ('id','issued_at','expires_at','state','result')}
    result=session['result']
    if isinstance(result,dict):
        current=type(result.get('policy_version')) is int and result['policy_version']==POLICY_VERSION
        public['result']={**result,'requires_recheck':not current}
        if not current:
            # Invalidate the public conclusion without rewriting stored history or its checks.
            coverage=result.get('coverage') if isinstance(result.get('coverage'),dict) else {}
            public['result'].update(
                decision='insufficient_evidence',authenticated_telemetry=False,
                historical_decision=result.get('historical_decision',result.get('decision')),
                coverage={**coverage,'completed_layers':0})
    return public


def settings():
    package=os.getenv('FARM_INTEGRITY_PACKAGE','');project=os.getenv('FARM_INTEGRITY_CLOUD_PROJECT','');digest=os.getenv('FARM_INTEGRITY_CERT_SHA256','')
    play=package==diagnostic_lab.PACKAGE and bool(re.fullmatch(r'\d{1,20}',project)) and bool(re.fullmatch(r'[A-Fa-f0-9]{64}',digest))
    net=network_configuration()
    return {'play_configured':play,'play_package_matches':package==diagnostic_lab.PACKAGE,
        'keystore_verifier_installed':_ADAPTER.is_file() or bool(os.getenv('FARM_ATTESTATION_VERIFIER')),
        'network_configured':net['configured'],'network_url':net['url'],'geoip_configured':net['geoip_configured'],
        'setup_steps':[
            {'title':'Google Play Integrity','configured':play,'detail':'Для Device Lab: FARM_INTEGRITY_PACKAGE=dev.farmlab.probe, FARM_INTEGRITY_CLOUD_PROJECT, FARM_INTEGRITY_CERT_SHA256 и серверные Google credentials. Также нужны включённый API и настройки Google Cloud/Play. Наличие конфигурации не означает успешный запрос.'},
            {'title':'Внешний HTTPS-зонд','configured':net['configured'],'detail':'На вашем сервере запустите backend/tools/diagnostic_probe.py с доверенным TLS-сертификатом. Укажите FARM_DIAGNOSTICS_PROBE_URL=https://ваш-домен/probe и FARM_DIAGNOSTICS_PROBE_SECRET_FILE на ферме. Один случайный секрет — в файлах на ферме и зонде; в браузер его вводить не нужно.'},
            {'title':'Сопоставление IP и GPS','configured':net['geoip_configured'],'detail':'Укажите FARM_DIAGNOSTICS_GEOIP_DB: локальную GeoIP/GeoLite2 City .mmdb базу, установите requirements-network-verification.txt. Координаты запрашиваются отдельно на телефоне. VPN может объяснять расхождение.'}]}


def latest(serial):return {'session':public_session(store().latest(serial)),'configuration':settings()}


def start(serial):
    session=store().create(serial);args=['am','start','-W','-n',diagnostic_lab.PACKAGE+'/.MainActivity','-a','dev.farmlab.probe.SESSION']
    extras={'session_id':session['id'],'challenge':session['challenge'],'request_hash':session['request_hash']}
    if settings()['play_configured']:extras['cloud_project']=os.environ['FARM_INTEGRITY_CLOUD_PROJECT']
    token=request_token(session)
    if token:extras.update(network_url=network_configuration()['url'],network_token=token)
    for key,value in extras.items():args.extend(['--es',key,value])
    try:
        output=adb.shell(serial,shlex.join(args),timeout=20)
        if 'Status: ok' not in output or 'Error:' in output:raise adb.AdbError('launch failed')
    except (adb.AdbError,OSError):
        store().fail(serial,session['id'])
        raise SessionError('Не удалось начать сессию. Установите Device Lab 0.2, проверьте подключение и повторите.') from None
    return {'session':public_session(session),'configuration':settings()}


def layer(id,title,result):
    return {'id':id,'title':title,'status':result['status'],'reason':result.get('reason',''),'checks':result.get('checks',[])}


def finish(serial,id):
    expected=store().get(serial,id)
    if expected['state']!='pending':raise SessionError('Эта сессия уже использована или просрочена. Начните новую.')
    try:raw=adb.shell(serial,'run-as dev.farmlab.probe head -c 524289 files/report.json',timeout=10)
    except (adb.AdbError,OSError):raise SessionError('Отчёт ещё не готов. Дождитесь подготовки в Device Lab и нажмите «Сохранить отчёт», затем повторите чтение.') from None
    envelope,payload=parse_envelope(raw)
    if envelope['session_id']!=id or payload.get('request_hash')!=expected['request_hash']:
        raise SessionError('На телефоне сохранён отчёт другой сессии. Начните новую сессию и сохраните её отчёт.')
    expected=store().claim(serial,id,envelope['challenge'])
    try:
        keystore=verify_keystore(envelope,expected['challenge'],diagnostic_lab.PACKAGE,SIGNING_CERT_SHA256)
        google=verify_play_integrity(payload.get('integrity_token'),expected['request_hash'],expected['issued_at']*1000,int(time.time()*1000))
        network=analyze_network(payload,expected)
        geo_checks=[c for c in network.get('checks',[]) if c['id'].startswith('geo_') or c['id']=='location_mock']
        network={**network,'checks':[c for c in network.get('checks',[]) if c not in geo_checks]}
        geo_observed=any(c['id']=='geo_distance' and c['value'] is not None for c in geo_checks)
        interaction=analyze(payload,max_capture_ms=max(0,(time.time()-expected['issued_at'])*1000));by_id={c['id']:c for c in interaction}
        gestures=by_id['complete_gestures']['value'];events=by_id['touch_events']['value']
        authenticated=keystore['status']=='verified'
        enough_input=authenticated and by_id['capture_window']['value'] is True and by_id['touch_capture_window']['value'] is True and gestures is not None and gestures>=2 and events is not None and events>=10 and by_id['touch_monotonic']['value'] is True
        enough_sensors=authenticated and by_id['capture_window']['value'] is True and by_id['sensor_capture_window']['value'] is True and by_id['sensor_touch_coverage']['value'] is True and by_id['gyro_gravity_residual']['value'] is not None and (by_id['sensor_overlap']['value'] or 0)>0
        if not authenticated:
            # Keep diagnostics visible, but do not promote device claims into trusted evidence.
            for check in interaction+geo_checks:
                if check['status']=='observed':check['status']='unknown'
                check['detail']='Источник телеметрии не подтверждён. '+check.get('detail','')
        geo_observed=authenticated and geo_observed
        parts=[layer('keystore','Подлинность ключа и отчёта',keystore),layer('play','Вердикт Google Play',google),layer('network','Сетевое соединение',network),
            layer('interaction','Касания и поведение',{'status':'observed' if enough_input else 'unavailable','reason':'' if authenticated else 'TELEMETRY_NOT_AUTHENTICATED','checks':[c for c in interaction if not c['id'].startswith(('sensor_','gyro_'))]}),
            layer('sensors','Согласованность сенсоров',{'status':'observed' if enough_sensors else 'unavailable','reason':'' if authenticated else 'TELEMETRY_NOT_AUTHENTICATED','checks':[c for c in interaction if c['id'].startswith(('sensor_','gyro_'))]})]
        parts.append(layer('geo','Сопоставление IP и GPS',{'status':'observed' if geo_observed else 'setup_required' if not network_configuration()['geoip_configured'] else 'unavailable','reason':'' if authenticated else 'TELEMETRY_NOT_AUTHENTICATED','checks':geo_checks}))
        complete=all(p['status'] in {'verified','observed'} for p in parts)
        attention=sum(c['status']=='attention' for p in parts for c in p['checks'])
        rejected=any(p['status']=='rejected' for p in parts)
        expired=time.time()>=expected['expires_at']
        decision='risks_observed' if attention or rejected else 'insufficient_evidence' if not complete or expired else 'no_obvious_anomalies'
        result={'policy_version':POLICY_VERSION,'requires_recheck':False,'checked_at':datetime.now(timezone.utc).isoformat(),'human_presence':'not_established','decision':decision,
            'authenticated_telemetry':keystore['status']=='verified','layers':parts,
            'coverage':{'completed_layers':sum(p['status'] in {'verified','observed'} for p in parts),'total_layers':len(parts),'attention':attention,'expired_during_check':expired},
            'limitations':['Подлинное устройство и действительная аттестация не доказывают участие человека.',
                'Техническая сессия не заменяет проверку конкретных операций, аккаунтов и ограничений на backend вашего сервиса.',
                'Поведенческие показатели являются эвристиками без обученного и откалиброванного классификатора.',
                'Серверный challenge ограничивает повторное использование, но сам по себе не исключает relay через другое устройство.']}
        store().finish(serial,id,result)
        return {'session':public_session(store().get(serial,id)),'result':result,'configuration':settings()}
    except Exception:
        store().fail(serial,id)
        raise
