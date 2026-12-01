"""Manual, read-only diagnostic catalog. Never a human/bot or service-admission verdict."""
from datetime import datetime, timezone
import re
from . import adb, config, device_capabilities as capabilities
from .capability_history import HistoryStore

TIMEOUT = 10
MAX_OUTPUT = 65536
COMMANDS = {
    'features': ('pm list features', 12288),
    'gms': ('pm path com.google.android.gms', 1024),
    'store': ('pm path com.android.vending', 1024),
    'xposed': ('pm path de.robv.android.xposed.installer', 1024),
    'lsposed': ('pm path org.lsposed.manager', 1024),
    'frida': ('ps -A', 12288),
    'proxy': ('settings get global http_proxy', 1024),
    'private_dns': ('settings get global private_dns_mode', 1024),
    'auto_time': ('settings get global auto_time', 1024),
    'auto_zone': ('settings get global auto_time_zone', 1024),
    'encryption': ('getprop ro.crypto.state', 1024),
    'encryption_type': ('getprop ro.crypto.type', 1024),
    'battery': ('dumpsys battery', 4096),
    'secure_adb': ('getprop ro.adb.secure', 256),
    'secure_build': ('getprop ro.secure', 256),
    'verity': ('getprop ro.boot.veritymode', 256),
    'vendor_patch': ('getprop ro.vendor.build.security_patch', 256),
    'first_api': ('getprop ro.product.first_api_level', 256),
    'abi': ('getprop ro.product.cpu.abilist', 256),
    'low_ram': ('getprop ro.config.low_ram', 256),
    'accessibility': ('settings get secure accessibility_enabled', 256),
    'touch_exploration': ('settings get secure touch_exploration_enabled', 256),
    'airplane': ('settings get global airplane_mode_on', 256),
    'stay_awake': ('settings get global stay_on_while_plugged_in', 256),
    'animations': ('settings get global animator_duration_scale', 256),
    'memory': ('cat /proc/meminfo', 4096),
    'lab': ('pm path dev.farmlab.probe', 1024),
}
# Commands, package names, markers and limits are constants, never interpolated user input.
SCRIPT = '\n'.join(
    f'v=$({command} 2>/dev/null); rc=$?; printf "__farm_diag_{name}__\\n"; '
    f'printf "%s\\n" "$v" | head -c {limit}; '
    f'printf "\\n__farm_diag_{name}_rc__\\n%s\\n" "$rc"'
    for name, (command, limit) in COMMANDS.items()) + '\ntrue\n'


def history_store():
    return HistoryStore(config.DATA_DIR / 'device-diagnostics.sqlite3')


def parse(raw):
    if not isinstance(raw, str) or len(raw.encode('utf-8')) > MAX_OUTPUT:
        return {}
    chunks = re.split(r'^__farm_diag_([a-z_]+)__\r?\n', raw, flags=re.M)
    allowed = set(COMMANDS) | {k+'_rc' for k in COMMANDS}
    result = {}
    for i in range(1, len(chunks)-1, 2):
        key, value = chunks[i], chunks[i+1].strip()
        if key not in allowed:
            continue
        result[key] = None if key in result else value
    return result


def observed(fields, name):
    value = fields.get(name)
    if fields.get(name+'_rc') != '0' or value is None:
        return None
    if len(value.encode('utf-8')) >= COMMANDS[name][1]-1:
        return None
    return value


def package(fields, name):
    value = observed(fields, name)
    if value is None:
        return None
    if value == '':
        return False
    return True if all(line.startswith('package:/') for line in value.splitlines()) else None


def build(base, fields):
    checks = []
    def add(id, group, title, value=None, *, status=None, method='ADB · только чтение', detail='', action=''):
        state = status or ('unknown' if value is None else 'observed')
        checks.append(dict(id=id, group=group, title=title, value=value if state in {'observed','attention'} else None,
                           status=state, method=method, detail=detail, action=action))
    def boolean(id, group, title, value, *, attention=False, **kwargs):
        add(id, group, title, value, status='attention' if value is True and attention else None, **kwargs)

    os = base.get('os', {}); boot = base.get('boot', {}); build_info = base.get('build', {})
    add('android', 'system', 'Версия Android', os.get('release'), method='getprop ro.build.version.release')
    add('api_level', 'system', 'Уровень Android API', os.get('sdk'), method='getprop ro.build.version.sdk')
    patch = os.get('security_patch')
    add('security_patch', 'system', 'Обновление безопасности', patch, detail='Дата, объявленная ОС. Требуемую свежесть задаёт ваше приложение.')
    boolean('adb_root','system','Права root у ADB shell',base.get('adb_shell_root'),attention=True,
            detail='Права shell не подтверждают root у приложения.',action='Сверьте с требованиями тестовой среды.')
    boolean('su_present','system','Команда su в PATH',base.get('su_present'),attention=True,
            detail='Наличие команды — отдельный признак. Запрос root не выполняется.')
    boolean('debuggable','system','Отладочная сборка Android',build_info.get('debuggable'),attention=True)
    tags=build_info.get('tags')
    add('build_tags','system','Метки сборки',', '.join(tags) if isinstance(tags,list) and tags else None,
        status='attention' if isinstance(tags,list) and any(t in {'test-keys','dev-keys'} for t in tags) else None)
    for id,title in [('adb_enabled','Отладка по USB'),('development_settings_enabled','Режим разработчика')]:
        boolean(id,'system',title,base.get('settings',{}).get(id),detail='Настройка Android; не подтверждает права приложения.')
    add('selinux','system','SELinux',base.get('selinux') if base.get('selinux')!='unknown' else None,
        status='attention' if base.get('selinux') in {'permissive','disabled'} else None)
    add('verified_boot','system','Состояние загрузки',boot.get('verified_boot'),
        status='attention' if boot.get('verified_boot') in {'orange','yellow'} else None,
        detail='Свойство ОС, не криптографическое подтверждение.')
    boolean('bootloader_locked','system','Загрузчик заблокирован',boot.get('bootloader_locked'),
            detail='Не меняйте блокировку автоматически: это может удалить данные.')
    emu=base.get('emulator',{}).get('status')
    add('emulator','system','Признаки эмулятора',{'hints_found':'Обнаружены','not_observed':'Не наблюдались'}.get(emu),
        detail='Отсутствие признаков не доказывает физическое устройство.')
    encrypted=observed(fields,'encryption')
    add('encryption','system','Шифрование данных',encrypted if encrypted in {'encrypted','unencrypted'} else None,
        status='attention' if encrypted=='unencrypted' else None)
    typ=observed(fields,'encryption_type')
    add('encryption_type','system','Тип шифрования',{'file':'Файловое','block':'Блочное'}.get(typ))

    for id,title in [('xposed','Пакет Xposed Installer'),('lsposed','Пакет LSPosed Manager')]:
        boolean(id,'instrumentation',title,package(fields,id),attention=True,
            detail='Проверяется известное имя пакета. Переименованные или скрытые установки не исключены.')
    processes=observed(fields,'frida')
    frida=None if processes is None or not re.search(r'\bPID\b',processes) else any(
        re.fullmatch(r'(?:.*/)?frida-server(?:-[\w.-]+)?',line.split()[-1]) for line in processes.splitlines() if line.split())
    boolean('frida','instrumentation','Известный процесс Frida',frida,attention=True,
        detail='Ограниченная проверка имени процесса, не проверка отсутствия внедрения.')

    features=observed(fields,'features')
    features=None if features is None or not any(l.startswith('feature:') for l in features.splitlines()) else set(features.splitlines())
    for id,title in [('accelerometer','Акселерометр'),('gyroscope','Гироскоп'),('compass','Магнитометр'),('light','Датчик освещения'),('proximity','Датчик приближения'),('barometer','Барометр'),('stepcounter','Счётчик шагов')]:
        boolean('sensor_'+id,'input',title,None if features is None else 'feature:android.hardware.sensor.'+id in features,
                method='pm list features',detail='Возможность, заявленная Android; точность и согласованность показаний не измерялись.')
    for id,title,detail in [
        ('motion_events','Источник касаний MotionEvent','Нужна запись событий внутри диагностического приложения.'),
        ('sensor_fusion','Согласованность датчиков','Нужны синхронные временные ряды сенсоров и калибровка.'),
        ('behavior','Свайпы и клики','Нужна сессия взаимодействия в вашем тестовом приложении.')]:
        add(id,'input',title,status='setup_required',method='Интеграция приложения',detail=detail,action='Подключите диагностическое приложение.')

    proxy=observed(fields,'proxy')
    proxy_value=False if proxy in {'', 'null', ':0'} else True if proxy and re.fullmatch(r'[A-Za-z0-9._\[\]:-]+:\d{1,5}',proxy) else None
    boolean('http_proxy','network','Системный HTTP-прокси',proxy_value,
        detail='Сам по себе прокси не считается ошибкой. Адрес и учётные данные не сохраняются.')
    dns=observed(fields,'private_dns')
    add('private_dns','network','Частный DNS',{'off':'Выключен','opportunistic':'Автоматически','hostname':'Указан провайдер'}.get(dns))
    for id,title in [('auto_time','Автоматическое время'),('auto_zone','Автоматический часовой пояс')]:
        boolean(id,'network',title,{'0':False,'1':True}.get(observed(fields,id)))
    for id,title,detail in [
        ('vpn_location','VPN и геолокация','Для сервиса с обязательным VPN наличие VPN нормально. Сверка IP и GPS требует разрешения и тестового сервера.'),
        ('tls_tcp','TLS и TCP/IP','Нужен сетевой тестовый сервер; системный прокси не заменяет проверку трафика.')]:
        add(id,'network',title,status='setup_required',method='Приложение + сервер',detail=detail)

    boolean('google_services','google','Сервисы Google Play',package(fields,'gms'),method='pm path com.google.android.gms',
        detail='Наличие пакета не подтверждает сертификацию устройства.')
    boolean('play_store','google','Google Play Store',package(fields,'store'),method='pm path com.android.vending')
    add('play_integrity','google','Google Play Integrity',status='setup_required',method='Google Play Integrity API',
        detail='Приложение и Google Cloud проект ещё не подключены. Вердикт не получен.',action='Откройте настройку Play Integrity ниже.')
    add('keystore','google','Аппаратная аттестация Keystore',status='setup_required',method='Android Keystore + сервер',
        detail='Нужны цепочка сертификатов, серверный challenge и проверка доверия. Это отдельная проверка от Play Integrity.')
    battery=observed(fields,'battery')
    def battery_number(key, low, high, scale=1):
        match=re.search(r'^\s*'+key+r':\s*(-?\d+)\s*$',battery or '',re.M)
        n=int(match[1]) if match else None
        return n/scale if n is not None and low<=n<=high else None
    add('battery_level','health','Заряд батареи, %',battery_number('level',0,100))
    temperature=battery_number('temperature',-500,1500,10)
    add('battery_temperature','health','Температура батареи, °C',temperature,
        status='attention' if temperature is not None and temperature>=45 else None,
        detail='Показание Android. При нагреве проверьте охлаждение и нагрузку.')
    # Fixed allow-list; raw device output never becomes a stored field.
    for id,title in [('secure_adb','Аутентификация ADB'),('secure_build','Ограничение привилегий сборки'),
                     ('accessibility','Службы специальных возможностей'),('touch_exploration','Изучение касанием'),
                     ('airplane','Авиарежим')]:
        boolean(id,'system' if id in {'secure_adb','secure_build'} else 'input' if id in {'accessibility','touch_exploration'} else 'network',
                title,{'0':False,'1':True}.get(observed(fields,id)),
                detail='Настройка ОС. Специальные возможности сами по себе не являются признаком бота.' if id in {'accessibility','touch_exploration'} else '')
    add('verity','system','Режим dm-verity',{'enforcing':'Enforcing','eio':'EIO','disabled':'Выключен','logging':'Logging'}.get(observed(fields,'verity')),
        status='attention' if observed(fields,'verity') in {'disabled','logging'} else None)
    def patch_date(value):
        try: return datetime.strptime(value,'%Y-%m-%d').date() if isinstance(value,str) else None
        except ValueError: return None
    vendor=patch_date(observed(fields,'vendor_patch'))
    add('vendor_patch','system','Обновление безопасности vendor',str(vendor) if vendor else None)
    date=patch_date(patch);age=(datetime.now(timezone.utc).date()-date).days if date else None
    add('patch_age','system','Возраст обновления, дней',age if age is not None and age>=0 else None,
        detail='Расчёт по дате ОС и часам сервера. Порог допуска задаётся вашим сервисом.')
    first=observed(fields,'first_api')
    add('first_api','system','API при выпуске устройства',int(first) if first and first.isdecimal() and 1<=int(first)<=100 else None)
    abi=observed(fields,'abi')
    add('abi','system','Архитектуры CPU',abi if abi and all(x in {'arm64-v8a','armeabi-v7a','armeabi','x86','x86_64','riscv64'} for x in abi.split(',')) else None)
    boolean('low_ram','health','Режим малого объёма RAM',{'true':True,'false':False}.get(observed(fields,'low_ram')))
    awake=observed(fields,'stay_awake')
    add('stay_awake','health','Экран включён при зарядке',bool(int(awake)) if awake and awake.isdecimal() and int(awake)<=15 else None)
    scale=observed(fields,'animations')
    add('animations','input','Масштаб анимаций',float(scale) if scale and re.fullmatch(r'\d{1,2}(?:\.\d{1,2})?',scale) else None)
    memory=observed(fields,'memory') or ''
    for key,id,title in [('MemTotal','ram_total','Объём RAM, МиБ'),('MemAvailable','ram_available','Доступная RAM, МиБ')]:
        match=re.search(r'^'+key+r':\s+(\d+) kB$',memory,re.M)
        add(id,'health',title,round(int(match[1])/1024) if match and int(match[1])<2**40 else None)
    add('battery_health','health','Состояние батареи',{2:'Нормальное',3:'Перегрев',4:'Неисправна',5:'Перенапряжение',6:'Сбой',7:'Переохлаждение'}.get(battery_number('health',1,7)))
    add('battery_status','health','Режим батареи',{2:'Заряжается',3:'Разряжается',4:'Не заряжается',5:'Заряжена'}.get(battery_number('status',1,5)))
    for id,title,feature in [
        ('strongbox_feature','Поддержка StrongBox','android.hardware.strongbox_keystore'),
        ('keystore_feature','Поддержка аппаратного Keystore','android.hardware.hardware_keystore'),
        ('fingerprint_feature','Датчик отпечатка','android.hardware.fingerprint'),
        ('face_feature','Распознавание лица','android.hardware.biometrics.face'),
        ('gps_feature','Поддержка GPS','android.hardware.location.gps'),
        ('multitouch_feature','Мультитач','android.hardware.touchscreen.multitouch')]:
        present=None if features is None else any(line=='feature:'+feature or line.startswith('feature:'+feature+'=') for line in features)
        boolean(id,'google' if 'keystore' in feature else 'input',title,present,method='pm list features',detail='Заявленная возможность; не проверка доверия или качества.')
    boolean('lab_installed','lab','Device Lab установлен',package(fields,'lab'),detail='Необязательное тестовое приложение для локальных измерений.')
    for id,title in [
        ('integrity_app','Подлинность приложения'),('integrity_license','Лицензия Google Play'),
        ('integrity_device','Device Integrity'),('integrity_strong','Strong Integrity'),
        ('integrity_access','App Access Risk'),('integrity_protect','Play Protect'),
        ('integrity_activity','Recent Device Activity'),('integrity_recall','Device Recall · beta')]:
        add(id,'google',title,status='setup_required',method='Play Integrity · серверный вердикт',
            detail='Требуется подключение приложения и проверка токена на сервере. Дополнительные сигналы включаются отдельно.')
    summary={name:sum(c['status']==name for c in checks) for name in ('observed','attention','unknown','setup_required')}
    summary['measured']=summary['observed']+summary['attention'];summary['total']=len(checks)
    return dict(checked_at=datetime.now(timezone.utc).isoformat(),status='partial' if summary['unknown'] or summary['setup_required'] else 'complete',
        checks=checks,summary=summary,signals=[{'id':c['id'],'value':c['value'],
        'status':'measured' if c['status'] in {'observed','attention'} else 'unknown'} for c in checks],
        integrity_setup={'status':'not_configured','steps':[
            'Создайте или выберите Google Cloud проект и включите Play Integrity API.',
            'Свяжите проект с вашим Android-приложением и подключите Play Integrity SDK.',
            'На сервере настройте расшифровку токена через Google и проверку package name, requestHash и времени запроса.',
            'После подключения выполните запрос на конкретном телефоне. Наличие Google Play само по себе не является вердиктом.'
        ],'docs':'https://developer.android.com/google/play/integrity/setup',
           'verification_docs':'https://developer.android.com/google/play/integrity/verdicts'})


def collect(serial):
    base=capabilities.collect(serial)
    try:
        fields=parse(adb.shell(serial,SCRIPT,timeout=TIMEOUT))
    except (adb.AdbError,OSError):
        fields={}
    return build(base,fields)
