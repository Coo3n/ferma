"""Authenticated external network observations. No device-declared network pass."""
import base64
import hashlib
import hmac
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit
from .verification_sessions import b64url, strict_json

class ProbeError(ValueError):pass


def valid_probe_url(value):
    try:
        url=urlsplit(value)
        if url.scheme!='https' or not url.hostname or url.username or url.password or url.query or url.fragment or url.path!='/probe':return None
        if url.hostname.lower()=='localhost' or url.hostname.endswith(('.localhost','.local')):return None
        try:
            if not ipaddress.ip_address(url.hostname).is_global:return None
        except ValueError:
            if not re.fullmatch(r'[A-Za-z0-9.-]+',url.hostname) or '.' not in url.hostname:return None
        if url.port is not None and not 1<=url.port<=65535:return None
        return value
    except (ValueError,TypeError):return None


def secret_key():
    path=os.getenv('FARM_DIAGNOSTICS_PROBE_SECRET_FILE','')
    try:
        if not path:return None
        with Path(path).expanduser().open('rb') as f:key=f.read(4097).strip()
        return key if 32<=len(key)<=4096 else None
    except OSError:return None


def configuration():
    url=valid_probe_url(os.getenv('FARM_DIAGNOSTICS_PROBE_URL',''))
    return {'configured':bool(url and secret_key()),'url':url,'geoip_configured':bool(os.getenv('FARM_DIAGNOSTICS_GEOIP_DB'))}


def sign(payload,secret):
    raw=b64url(json.dumps(payload,separators=(',',':'),sort_keys=True,allow_nan=False).encode())
    return raw+'.'+b64url(hmac.new(secret,raw.encode(),hashlib.sha256).digest())


def unpack(token,secret,*,now=None,kind):
    now=int(time.time() if now is None else now)
    try:
        if not isinstance(token,str) or len(token)>8192:raise ValueError()
        raw,sig=token.split('.')
        if not re.fullmatch(r'[A-Za-z0-9_-]+',raw) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',sig):raise ValueError()
        expected=b64url(hmac.new(secret,raw.encode(),hashlib.sha256).digest())
        if not hmac.compare_digest(sig,expected):raise ValueError()
        data=strict_json(base64.urlsafe_b64decode(raw+'='*(-len(raw)%4)))
        if not isinstance(data,dict) or data.get('kind')!=kind:raise ValueError()
        if type(data.get('iat')) is not int or type(data.get('exp')) is not int:raise ValueError()
        if not data['iat']<=now<data['exp'] or not 1<=data['exp']-data['iat']<=300:raise ValueError()
        if not all(isinstance(data.get(k),str) and 1<=len(data[k])<=128 for k in ('session_id','nonce')):raise ValueError()
        return data
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
        raise ProbeError('Сетевая квитанция не прошла проверку подписи, срока или привязки.') from None


def request_token(session):
    key=secret_key();cfg=configuration()
    if not cfg['configured']:return None
    return sign({'kind':'request','session_id':session['id'],'nonce':session['challenge'],'iat':session['issued_at'],'exp':session['expires_at']},key)


def make_receipt(token,secret,peer_ip,tls_version,cipher,tcp_mss,*,now=None):
    now=int(time.time() if now is None else now);request=unpack(token,secret,now=now,kind='request')
    ip=str(ipaddress.ip_address(peer_ip))
    return sign({**request,'kind':'receipt','observed_at':now,'ip':ip,'tls_version':tls_version,'cipher':cipher,'tcp_mss':tcp_mss},secret)


def validate_receipt(token,secret,session_id,nonce,issued_at,expires_at,*,now=None):
    data=unpack(token,secret,now=now,kind='receipt')
    if not hmac.compare_digest(data['session_id'],session_id) or not hmac.compare_digest(data['nonce'],nonce) or data['iat']!=issued_at or data['exp']!=expires_at:
        raise ProbeError('Сетевая квитанция относится к другой сессии.')
    current=int(time.time() if now is None else now)
    if type(data.get('observed_at')) is not int or not issued_at<=data['observed_at']<=current or data['observed_at']>=expires_at:raise ProbeError('Неверное время сетевой проверки.')
    try:ipaddress.ip_address(data['ip'])
    except (ValueError,KeyError,TypeError):raise ProbeError('Некорректный адрес в сетевой квитанции.') from None
    return data


def finite(v,lo,hi):return type(v) in (float,int) and lo<=v<=hi and math.isfinite(v)


def geo_distance(gps,geo):
    if not isinstance(gps,dict) or not isinstance(geo,dict):return None
    for obj in [gps,geo]:
        if not finite(obj.get('latitude'),-90,90) or not finite(obj.get('longitude'),-180,180):return None
    if not finite(gps.get('age_ms'),0,120000) or not finite(gps.get('accuracy_m'),0,100000) or not finite(geo.get('accuracy_radius'),0,10000):return None
    a,b=map(math.radians,[gps['latitude'],geo['latitude']]);dl=math.radians(geo['longitude']-gps['longitude'])
    hav=math.sin((b-a)/2)**2+math.cos(a)*math.cos(b)*math.sin(dl/2)**2
    km=6371*2*math.asin(math.sqrt(max(0,min(1,hav))))
    return {'distance_km':round(km,1),'ip_accuracy_km':geo['accuracy_radius'],'gps_accuracy_km':round(gps['accuracy_m']/1000,1)}


def analyze_network(payload,session):
    checks=[]
    def add(id,title,value=None,*,status=None,detail=''):
        checks.append(dict(id=id,title=title,value=value,status=status or ('unknown' if value is None else 'observed'),detail=detail,method='Подписанное наблюдение внешнего HTTPS-зонда'))
    cfg=configuration();key=secret_key();net=payload.get('network') if isinstance(payload.get('network'),dict) else {}
    result={'status':'setup_required' if not cfg['configured'] else 'unavailable','checks':checks}
    receipt=None
    if cfg['configured'] and net.get('probe_receipt'):
        try:receipt=validate_receipt(net['probe_receipt'],key,session['id'],session['challenge'],session['issued_at'],session['expires_at'])
        except ProbeError:
            result['status']='rejected';add('network_receipt','Подлинность сетевого измерения',False,status='attention',detail='Подпись, срок или привязка квитанции не подтверждены.')
    if receipt is None:
        if not checks:add('network_receipt','Подлинность сетевого измерения',status='setup_required' if not cfg['configured'] else 'unknown',detail='Настройте внешний HTTPS-зонд и общий секрет на сервере фермы и зонде; затем выполните новую сессию.')
        for id,title in [('network_scope','Наблюдаемый исходящий адрес'),('network_tls','Версия TLS'),('network_cipher','Шифр TLS'),('network_mss','TCP MSS'),('geo_distance','Расстояние IP ↔ GPS, км')]:add(id,title)
        return result
    result['status']='verified';add('network_receipt','Подлинность сетевого измерения',True,detail='Подпись зонда и одноразовая привязка подтверждены. Это подтверждает соединение, а не физический телефон или человека.')
    ip=ipaddress.ip_address(receipt['ip']);add('network_scope','Наблюдаемый исходящий адрес','Публичный IPv'+str(ip.version) if ip.is_global else 'Непубличный адрес',detail='Полный IP не сохраняется. Адрес получен из TCP-соединения, заголовки X-Forwarded-For не используются.')
    tls=receipt.get('tls_version');add('network_tls','Версия TLS',tls if tls in {'TLSv1.2','TLSv1.3'} else None)
    cipher=receipt.get('cipher');add('network_cipher','Шифр TLS',cipher if isinstance(cipher,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,100}',cipher) else None)
    mss=receipt.get('tcp_mss');add('network_mss','TCP MSS',mss if type(mss) is int and 1<=mss<=65535 else None,detail='Параметр TCP-сокета зонда. Это не полный TCP fingerprint и не определение ОС.')
    geo=None;age=None;dbfile=os.getenv('FARM_DIAGNOSTICS_GEOIP_DB','')
    if dbfile:
        try:
            import maxminddb
            with maxminddb.open_database(dbfile) as reader:
                item=reader.get(receipt['ip']);geo=item.get('location') if isinstance(item,dict) else None
                age=max(0,int((time.time()-reader.metadata().build_epoch)/86400))
        except (ImportError,OSError,ValueError,TypeError):pass
    comparison=geo_distance(payload.get('location'),geo)
    add('geo_distance','Расстояние IP ↔ GPS, км',round(comparison['distance_km']/10)*10 if comparison else None,
        status='setup_required' if not dbfile else None,detail='Округление до 10 км. Нужны разрешённый свежий GPS и локальная GeoIP-база. Расхождение с VPN допустимо и само по себе не означает автоматизацию.')
    add('geo_ip_accuracy','Погрешность GeoIP, км',comparison['ip_accuracy_km'] if comparison else None)
    add('geo_database_age','Возраст GeoIP-базы, дней',age)
    loc=payload.get('location');mock=loc.get('mock_flag') if isinstance(loc,dict) else None
    add('location_mock','Метка тестовой геолокации',mock if type(mock) is bool else None,status='attention' if mock is True else None,detail='Самодекларация Android; отсутствие метки не подтверждает подлинность координат.')
    return result
