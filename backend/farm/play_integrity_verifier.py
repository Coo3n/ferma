"""Google-authenticated Play Integrity standard-token decoding and request binding.

The caller atomically consumes a five-minute session before this call. No client
JSON verdict, local token decryption, retries or token/credential logging.
"""
from __future__ import annotations

import base64
import binascii
import hmac
import os
import re
from urllib.parse import quote

_SCOPE = 'https://www.googleapis.com/auth/playintegrity'


class DecodeUnavailable(Exception):
    pass


class DecodeRejected(Exception):
    pass


def _decode_google(token: str, package: str) -> dict:
    try:
        import google.auth
        from google.auth.transport.requests import AuthorizedSession
        from google.auth.exceptions import DefaultCredentialsError
    except ImportError:
        raise DecodeUnavailable('GOOGLE_AUTH_NOT_INSTALLED') from None
    try:
        credentials, _ = google.auth.default(scopes=[_SCOPE])
    except DefaultCredentialsError:
        raise DecodeUnavailable('GOOGLE_CREDENTIALS_NOT_CONFIGURED') from None
    except Exception:
        raise DecodeUnavailable('GOOGLE_CREDENTIALS_UNAVAILABLE') from None
    try:
        # No retry: decoding a standard token repeatedly clears its verdicts.
        with AuthorizedSession(credentials, max_refresh_attempts=0, refresh_timeout=15) as session:
            response = session.post(
                'https://playintegrity.googleapis.com/v1/' + quote(package, safe='') + ':decodeIntegrityToken',
                json={'integrity_token': token}, timeout=(5, 15), allow_redirects=False)
            if response.status_code in (400, 422):
                raise DecodeRejected('GOOGLE_TOKEN_REJECTED')
            if response.status_code in (401, 403, 404):
                raise DecodeUnavailable('GOOGLE_AUTH_OR_PROJECT_UNAVAILABLE')
            if response.status_code != 200:
                raise DecodeUnavailable('GOOGLE_SERVICE_UNAVAILABLE')
            if len(response.content) > 256 * 1024:
                raise DecodeUnavailable('GOOGLE_RESPONSE_INVALID')
            data = response.json()
            if not isinstance(data, dict):
                raise DecodeUnavailable('GOOGLE_RESPONSE_INVALID')
            return data
    except (DecodeUnavailable, DecodeRejected):
        raise
    except Exception:
        # Transport/auth exceptions may contain credentials, URLs or token bodies.
        raise DecodeUnavailable('GOOGLE_NETWORK_UNAVAILABLE') from None


def _row(id, title, status, value, detail=''):
    return {'id': id, 'title': title, 'status': status, 'value': value,
            'detail': detail, 'method': 'Google Play Integrity server decode'}


def verify_play_integrity(token: str | None, request_hash: str, issued_at_ms: int, now_ms: int) -> dict:
    def result(status, reason, checks=None):
        return {'status': status, 'reason': reason, 'checks': checks or []}
    package = os.environ.get('FARM_INTEGRITY_PACKAGE', '')
    digest = os.environ.get('FARM_INTEGRITY_CERT_SHA256', '').lower()
    project = os.environ.get('FARM_INTEGRITY_CLOUD_PROJECT', '')
    if not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+', package) or not re.fullmatch('[a-f0-9]{64}', digest) or not project.isdigit():
        return result('setup_required', 'PLAY_INTEGRITY_NOT_CONFIGURED')
    if token is None or token == '':
        return result('unavailable', 'INTEGRITY_TOKEN_MISSING')
    if not isinstance(token, str) or len(token) > 100000 or token.lstrip().startswith(('{', '[')):
        return result('rejected', 'INTEGRITY_TOKEN_INVALID')
    if not isinstance(request_hash, str) or not request_hash or type(issued_at_ms) is not int or type(now_ms) is not int or not 0 <= now_ms-issued_at_ms <= 300000:
        return result('rejected', 'SESSION_TIME_INVALID')
    try:
        decoded = _decode_google(token, package)
    except DecodeRejected as error:
        return result('rejected', str(error))
    except DecodeUnavailable as error:
        code = str(error)
        return result('setup_required' if code in ('GOOGLE_AUTH_NOT_INSTALLED', 'GOOGLE_CREDENTIALS_NOT_CONFIGURED') else 'unavailable', code)
    payload = decoded.get('tokenPayloadExternal') if isinstance(decoded, dict) else None
    if not isinstance(payload, dict):
        return result('unavailable', 'GOOGLE_RESPONSE_INVALID')
    details = payload.get('requestDetails')
    if not isinstance(details, dict) or details.get('requestPackageName') != package or details.get('requestHash') != request_hash:
        return result('rejected', 'REQUEST_MISMATCH')
    timestamp = details.get('timestampMillis')
    if (type(timestamp) not in (int, str) or not re.fullmatch(r'[0-9]{1,16}', str(timestamp))
            or not issued_at_ms <= int(timestamp) <= now_ms or now_ms-int(timestamp) > 300000):
        return result('rejected', 'TOKEN_TIME_INVALID')
    app = payload.get('appIntegrity') or {}
    device = payload.get('deviceIntegrity') or {}
    account = payload.get('accountDetails') or {}
    environment = payload.get('environmentDetails') or {}
    if not all(isinstance(obj, dict) for obj in (app, device, account, environment)):
        return result('unavailable', 'GOOGLE_RESPONSE_INVALID')
    recognition = app.get('appRecognitionVerdict')
    licensing = account.get('appLicensingVerdict')
    verdicts = device.get('deviceRecognitionVerdict')
    if not isinstance(verdicts, list):
        verdicts = []
    rows = [_row('play_request', 'Привязка ответа Google', 'observed', 'Подтверждена'),
            _row('play_app', 'Распознавание приложения', 'observed' if recognition == 'PLAY_RECOGNIZED' else 'unknown' if recognition in (None, 'UNEVALUATED') else 'attention', recognition if recognition in ('PLAY_RECOGNIZED','UNRECOGNIZED_VERSION','UNEVALUATED') else 'Неизвестно'),
            _row('play_license', 'Лицензия Google Play', 'observed' if licensing == 'LICENSED' else 'attention' if licensing == 'UNLICENSED' else 'unknown', licensing if licensing in ('LICENSED','UNLICENSED','UNEVALUATED') else 'Неизвестно'),
            _row('play_device', 'Целостность устройства', 'observed' if 'MEETS_DEVICE_INTEGRITY' in verdicts else 'attention' if verdicts else 'unknown', ', '.join(v for v in verdicts if v in ('MEETS_BASIC_INTEGRITY','MEETS_DEVICE_INTEGRITY','MEETS_STRONG_INTEGRITY','MEETS_VIRTUAL_INTEGRITY')) or 'Нет подтверждения'),
            _row('play_strong', 'Strong integrity', 'observed' if 'MEETS_STRONG_INTEGRITY' in verdicts else 'unknown', 'MEETS_STRONG_INTEGRITY' if 'MEETS_STRONG_INTEGRITY' in verdicts else 'Не подтверждено; необязательный сигнал')]
    rows.extend(_optional_rows(environment, device))
    if recognition in (None, 'UNEVALUATED'):
        return result('unavailable', 'APP_VERDICT_UNEVALUATED', rows)
    if recognition != 'PLAY_RECOGNIZED' or app.get('packageName') != package:
        return result('rejected', 'APP_NOT_RECOGNIZED', rows)
    digests = app.get('certificateSha256Digest')
    try:
        if not isinstance(digests, list) or not digests:
            raise ValueError()
        found = [base64.b64decode(v + '=' * (-len(v) % 4), altchars=b'-_', validate=True) for v in digests if isinstance(v, str)]
        if not any(hmac.compare_digest(v, bytes.fromhex(digest)) for v in found):
            return result('rejected', 'APP_CERTIFICATE_MISMATCH', rows)
    except (ValueError, binascii.Error):
        return result('rejected', 'APP_CERTIFICATE_MISMATCH', rows)
    if 'MEETS_DEVICE_INTEGRITY' not in verdicts:
        return result('unavailable' if not verdicts else 'rejected', 'DEVICE_INTEGRITY_NOT_CONFIRMED', rows)
    return result('verified', 'PLAY_INTEGRITY_VERIFIED', rows)


def _optional_rows(environment: dict, device: dict) -> list:
    """Keep only documented optional values; missing/unevaluated is not a pass."""
    protect = environment.get('playProtectVerdict')
    meanings = {
        'NO_ISSUES': ('observed', 'Play Protect включён, проблем не обнаружено'),
        'NO_DATA': ('unknown', 'Play Protect включён, сканирование ещё не выполнено'),
        'POSSIBLE_RISK': ('attention', 'Play Protect выключен'),
        'MEDIUM_RISK': ('attention', 'Найдены потенциально вредные приложения'),
        'HIGH_RISK': ('attention', 'Найдены опасные приложения'),
        'UNEVALUATED': ('unknown', 'Проверка не выполнена'),
    }
    state, detail = meanings.get(protect if isinstance(protect, str) else '', ('unknown', 'Нет распознанного результата'))
    rows = [_row('play_protect', 'Google Play Protect', state, protect if isinstance(protect, str) and protect in meanings else 'Нет данных', detail)]
    risk = environment.get('appAccessRiskVerdict')
    detected = risk.get('appsDetected') if isinstance(risk, dict) else None
    known = {prefix + '_' + suffix for prefix in ('KNOWN', 'UNKNOWN') for suffix in ('INSTALLED', 'CAPTURING', 'CONTROLLING', 'OVERLAYS')}
    labels = sorted({v for v in detected if isinstance(v, str) and v in known}) if isinstance(detected, list) else []
    has_risk = any(v.endswith(('_CAPTURING', '_CONTROLLING', '_OVERLAYS')) for v in labels)
    unrecognized = isinstance(detected, list) and any(not isinstance(v, str) or v not in known for v in detected)
    rows.append(_row('play_access_risk', 'Риск доступа приложений', 'attention' if has_risk else 'observed' if labels and not unrecognized else 'unknown', ', '.join(labels) if labels else 'Нет данных', 'Сигнал возможностей захвата, управления и наложений; не доказательство автоматизации'))
    activity = device.get('recentDeviceActivity')
    level = activity.get('deviceActivityLevel') if isinstance(activity, dict) else None
    levels = {'LEVEL_1': 'До 10', 'LEVEL_2': '11–25', 'LEVEL_3': '26–50', 'LEVEL_4': 'Более 50'}
    measured = isinstance(level, str) and level in levels
    rows.append(_row('play_recent_activity', 'Недавняя активность', 'observed' if measured else 'unknown', level if measured else 'Нет данных', (levels[level] + ' standard-запросов этого приложения на устройстве за последний час; границы приблизительные') if measured else 'Не оценена или нет распознанного результата'))
    attributes = device.get('deviceAttributes')
    sdk = attributes.get('sdkVersion') if isinstance(attributes, dict) else None
    measured_sdk = type(sdk) is int and 1 <= sdk <= 1000
    rows.append(_row('play_device_attributes', 'Версия Android SDK', 'observed' if measured_sdk else 'unknown', sdk if measured_sdk else 'Нет данных'))
    recall = device.get('deviceRecall')
    values = recall.get('values') if isinstance(recall, dict) else None
    dates = recall.get('writeDates') if isinstance(recall, dict) else None
    safe_values = {k: values[k] for k in ('bitFirst', 'bitSecond', 'bitThird') if isinstance(values, dict) and type(values.get(k)) is bool}
    safe_dates = {}
    for bit, date in (('bitFirst','yyyymmFirst'), ('bitSecond','yyyymmSecond'), ('bitThird','yyyymmThird')):
        value = dates.get(date) if isinstance(dates, dict) else None
        if safe_values.get(bit) is True and type(value) is int and 200001 <= value <= 999912 and 1 <= value % 100 <= 12:
            safe_dates[date] = value
    rows.append(_row('play_device_recall', 'Device recall (beta)', 'observed' if safe_values else 'unknown', {'values': safe_values, 'writeDates': safe_dates} if safe_values else 'Нет данных', 'Пользовательские флаги сервиса; сами по себе не являются вердиктом доверия'))
    return rows
