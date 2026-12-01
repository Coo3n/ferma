"""Read the already-running u2 server; never connect/start a u2 Device.

The raw ADB protocol avoids adbutils' implicit `adb start-server` fallback.
Only two fixed HTTP requests exist: a health read and active-root hierarchy.
No shell, global forwarding, retry, service launch, recovery or input method.
"""
from contextlib import closing
from http.client import HTTPConnection
import json
import socket
from xml.etree import ElementTree as ET

MAX_RESPONSE = 2 * 1024 * 1024
TIMEOUT = 10


class ObservationUnavailable(ValueError):
    pass


def _exact(sock, count):
    chunks = bytearray()
    while len(chunks) < count:
        part = sock.recv(count - len(chunks))
        if not part:
            raise ObservationUnavailable('ADB закрыл соединение чтения.')
        chunks.extend(part)
    return bytes(chunks)


def _adb_command(sock, command):
    raw = command.encode('utf-8')
    sock.sendall(f'{len(raw):04x}'.encode('ascii') + raw)
    # Do not log ADB failure payloads or attempt to repair the transport.
    if _exact(sock, 4) != b'OKAY':
        raise ObservationUnavailable('Работающий сервер чтения экрана недоступен через ADB.')


def _request(serial, operation):
    if (operation not in {'ping', 'hierarchy'} or not isinstance(serial, str)
            or not serial or len(serial) > 512 or any(ord(c) < 32 for c in serial)):
        raise ObservationUnavailable('Недопустимый запрос чтения экрана.')
    sock = None
    try:
        # Existing local ADB server only. A refused socket cannot start anything.
        sock = socket.create_connection(('127.0.0.1', 5037), timeout=TIMEOUT)
        sock.settimeout(TIMEOUT)
        _adb_command(sock, 'host:transport:' + serial)
        _adb_command(sock, 'tcp:9008')
        with closing(HTTPConnection('127.0.0.1', port=9008, timeout=TIMEOUT)) as conn:
            conn.sock = sock
            if operation == 'ping':
                method, path, body = 'GET', '/ping', None
            else:
                method, path = 'POST', '/jsonrpc/0'
                body = json.dumps({'jsonrpc': '2.0', 'id': 1,
                                   'method': 'dumpWindowHierarchy', 'params': [False, 50, True]})
            conn.request(method, path, body=body,
                         headers={'Content-Type': 'application/json', 'Accept-Encoding': '', 'Connection': 'close'})
            response = conn.getresponse()
            limit = 16 if operation == 'ping' else MAX_RESPONSE
            raw = response.read(limit + 1)
            if response.status != 200 or len(raw) > limit:
                raise ObservationUnavailable('Сервер чтения вернул неизвестный или слишком большой ответ.')
            return raw
    except ObservationUnavailable:
        raise
    except Exception:
        raise ObservationUnavailable('Существующий сервер UI недоступен. Автозапуск и восстановление запрещены.') from None
    finally:
        if sock is not None:
            sock.close()


def read_hierarchy(serial):
    """One observation through a verified existing endpoint, without fallback."""
    if _request(serial, 'ping') != b'pong':
        raise ObservationUnavailable('Ответ существующего сервера UI не подтверждён.')
    try:
        payload = json.loads(_request(serial, 'hierarchy'))
        if (not isinstance(payload, dict) or payload.get('id') != 1 or 'error' in payload
                or not isinstance(payload.get('result'), str)):
            raise ValueError()
        xml = payload['result']
        tree = ET.fromstring(xml)
        if (tree.tag != 'hierarchy' or tree.get('rotation', '0') != '0'
                or not any(True for _ in tree.iter('node'))):
            raise ValueError()
        return xml
    except ObservationUnavailable:
        raise
    except (ValueError, TypeError, ET.ParseError):
        raise ObservationUnavailable('Свежая иерархия активного окна не подтверждена сервером UI.') from None


def capture_failure(serial, path):
    """One raw screencap; decode before publishing, with no UI-server fallback."""
    import io
    from pathlib import Path
    from PIL import Image
    from . import adb
    data = adb.exec_out(serial, ['screencap', '-p'], timeout=TIMEOUT)
    if not isinstance(data, bytes) or len(data) > 20 * 1024 * 1024:
        raise ObservationUnavailable('Снимок экрана недоступен или слишком велик.')
    with Image.open(io.BytesIO(data)) as original:
        if original.format != 'PNG' or original.width * original.height > 20_000_000:
            raise ObservationUnavailable('Формат снимка экрана не подтверждён.')
        original.load()
        image = original.convert('RGB')
    image.thumbnail((1080, 1920))
    target = Path(path)
    temporary = target.with_suffix('.tmp')
    try:
        image.save(temporary, format='JPEG', quality=80)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
        image.close()
