"""Optional local diagnostic APK. No tokens or device-originated trust verdicts."""
import hashlib
import json
from pathlib import Path
from . import adb

APK = Path(__file__).resolve().parents[1] / 'assets/device-lab/device-lab.apk'
PACKAGE = 'dev.farmlab.probe'
MAX_REPORT = 524288


def install(serial):
    if not APK.is_file() or hashlib.sha256(APK.read_bytes()).hexdigest() != APK_SHA256:
        raise ValueError('Проверенная сборка Device Lab недоступна на сервере.')
    # Android may relaunch an updated foreground app with MAIN, racing SESSION.
    # Stop only our lab before replacement; preserve app data and other packages.
    adb.shell(serial, ['am', 'force-stop', PACKAGE], timeout=10)
    output = adb.raw(['install', '-r', str(APK)], serial=serial, timeout=90)
    if 'Success' not in output.splitlines():
        raise ValueError('Установка не подтверждена. Проверьте экран телефона; старая установка не удаляется.')
    return {'status': 'installed'}


def open_app(serial):
    output = adb.shell(serial, ['am', 'start', '-W', '-n', PACKAGE+'/.MainActivity'], timeout=20)
    if 'Error:' in output or 'Status: ok' not in output:
        raise ValueError('Не удалось открыть Device Lab. Установите приложение и повторите.')
    return {'status': 'opened'}


def summarize(data):
    if not isinstance(data, dict) or data.get('schema_version') != 1:
        raise ValueError('Формат отчёта Device Lab не поддерживается.')
    rows=[]
    def add(id,title,value):
        rows.append({'id':id,'title':title,'value':value,'status':'unknown' if value is None else 'observed'})
    for id,title in [('touch_event_count','Записано событий касания'),('sensor_sample_count','Записано сэмплов датчиков')]:
        value=data.get(id)
        add(id,title,value if type(value) is int and 0<=value<=100000000 else None)
    for section,key,title in [('environment','debugger_connected','Отладчик подключён'),
                              ('environment','self_maps_readable','Доступны maps своего процесса'),
                              ('network','vpn_transport_observed','VPN виден приложению'),
                              ('keystore','inside_secure_hardware','Аппаратный ключ по данным приложения'),
                              ('keystore','attestation_extension_present','Расширение аттестации присутствует'),
                              ('keystore','key_deleted','Тестовый ключ удалён')]:
        obj=data.get(section); value=obj.get(key) if isinstance(obj,dict) else None
        add(section+'_'+key,title,value if type(value) is bool else None)
    # No coordinates, raw touches, maps, certificate data or package paths leave this boundary.
    return {'checks':rows,'source':'saved_local_report','freshness':'unknown',
            'notice':'Последний сохранённый отчёт приложения. Время сессии не подтверждено; сохраните новый отчёт на телефоне перед чтением. Это не серверная аттестация.'}


def read_report(serial):
    raw=adb.shell(serial,'run-as dev.farmlab.probe head -c 524289 files/report.json',timeout=10)
    if len(raw.encode('utf-8'))>MAX_REPORT:
        raise ValueError('Отчёт слишком большой. Очистите данные сессии в Device Lab и повторите.')
    try: data=json.loads(raw)
    except (ValueError,TypeError):
        raise ValueError('Сначала сохраните JSON-отчёт в Device Lab.') from None
    if isinstance(data,dict) and data.get('schema_version')==2:
        from .verification_sessions import parse_envelope
        _,payload=parse_envelope(raw)
        payload['schema_version']=1
        result=summarize(payload)
        result['notice']='Сохранённые данные сессии, подпись здесь не проверялась. Для проверки доверия откройте вкладку «Сессия».'
        return result
    return summarize(data)

APK_SHA256 = '40ede42dc6f26c6da05b6184a8d154e3e6670b6f16100778e11e05b64cc01a48'
