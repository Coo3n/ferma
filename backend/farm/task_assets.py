"""Owned immutable uploads and fail-closed, checksum-verified ADB delivery.

Only generated identifiers become paths. No deletion API: accepted manifests keep
valid source references. A transfer receipt proves bytes, never publication.
"""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import threading
import uuid

from . import adb

MAX_FILE = 128 * 1024 * 1024
MAX_TOTAL = 1024 * 1024 * 1024
MAX_COUNT = 200


class AssetError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def safe_name(name):
    if (not isinstance(name, str) or not name or name != name.strip() or len(name.encode('utf-8')) > 240
            or name in ('.', '..') or any(c in name for c in '/\\') or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise AssetError('Нужно имя файла без пути, управляющих символов и пробелов по краям.')
    return name


def remote_path(namespace, row_id, meta):
    ext = Path(meta['name']).suffix.lower()
    if not re.fullmatch(r'\.[a-z0-9]{1,12}', ext): ext = ''
    return f'/sdcard/Download/FarmTasks/{namespace}/{row_id}/{meta["id"]}{ext}'


class AssetStore:
    def __init__(self, root, *, max_file=MAX_FILE, max_total=MAX_TOTAL, max_count=MAX_COUNT):
        self.root = Path(root)
        if self.root.is_symlink(): raise AssetError('Каталог материалов не может быть ссылкой.', 503)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.max_file, self.max_total, self.max_count = max_file, max_total, max_count
        self.lock = threading.RLock()
        self.active = set()
        self.db_path = self.root / 'assets.sqlite3'
        if self.db_path.is_symlink(): raise AssetError('Хранилище материалов недоступно.', 503)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS assets (id TEXT PRIMARY KEY, metadata TEXT NOT NULL)')
        os.chmod(self.db_path, 0o600)

    def connect(self):
        return sqlite3.connect(self.db_path, timeout=10)

    def list(self):
        with self.connect() as db:
            return [json.loads(row[0]) for row in db.execute('SELECT metadata FROM assets ORDER BY rowid')]

    def get(self, asset_id):
        if not isinstance(asset_id, str) or not re.fullmatch(r'[a-f0-9]{32}', asset_id):
            raise AssetError('Некорректный идентификатор файла.')
        with self.connect() as db:
            row = db.execute('SELECT metadata FROM assets WHERE id=?', (asset_id,)).fetchone()
        if row is None: raise AssetError('Файл отсутствует в библиотеке. Загрузите его заново.', 404)
        return json.loads(row[0])

    def begin(self, name):
        name = safe_name(name)
        with self.lock:
            items = self.list()
            known = {item['id'] for item in items}
            orphans = [path for path in self.root.iterdir()
                       if re.fullmatch(r'[a-f0-9]{32}(?:\.partial)?', path.name)
                       and path.name.split('.')[0] not in self.active
                       and path.name not in known]
            orphan_bytes = sum(path.lstat().st_size for path in orphans)
            # Abandoned uploads also consume the bound after a crash; never silently discard them.
            # Reserve the full per-file budget before receiving a streaming body.
            if len(items) + len(self.active) + len(orphans) >= self.max_count:
                raise AssetError('Достигнут лимит количества файлов в библиотеке.', 413)
            if sum(m['size'] for m in items) + orphan_bytes + (len(self.active) + 1) * self.max_file > self.max_total:
                raise AssetError('Недостаточно места в лимите библиотеки для новой загрузки.', 413)
            item = Upload(self, name)
            self.active.add(item.id)
            return item

    @contextmanager
    def verified(self, frozen):
        meta = self.get(frozen['id'])
        if any(meta[k] != frozen.get(k) for k in ('id', 'name', 'size', 'sha256')):
            raise AssetError('Метаданные файла изменились. Создайте новый предпросмотр.', 409)
        path = self.root / meta['id']
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as src:
                st = os.fstat(src.fileno())
                if not stat.S_ISREG(st.st_mode) or st.st_size != meta['size']:
                    raise AssetError('Файл повреждён или недоступен. Загрузите его заново.', 409)
                digest = hashlib.sha256()
                for chunk in iter(lambda: src.read(1024 * 1024), b''): digest.update(chunk)
                if digest.hexdigest() != meta['sha256']:
                    raise AssetError('Контрольная сумма файла изменилась. Загрузите его заново.', 409)
                yield path
        except OSError:
            raise AssetError('Файл недоступен в хранилище. Загрузите его заново.', 409) from None

    def stage(self, serial, frozen, cancel):
        with self.verified(frozen) as source:
            return AdbDelivery().stage(serial, source, frozen, cancel)


class Upload:
    def __init__(self, store, name):
        self.store, self.name = store, name
        self.id = uuid.uuid4().hex
        self.path = store.root / (self.id + '.partial')
        self.file = open(self.path, 'xb')
        os.chmod(self.path, 0o600)
        self.size, self.hash, self.done, self.closed = 0, hashlib.sha256(), False, False

    def write(self, chunk):
        if self.closed or self.done: raise AssetError('Загрузка уже закрыта.', 409)
        if self.size + len(chunk) > self.store.max_file:
            raise AssetError('Файл превышает лимит 128 МиБ.', 413)
        self.file.write(chunk)
        self.size += len(chunk)
        self.hash.update(chunk)

    def finish(self):
        if self.closed or self.done: raise AssetError('Загрузка уже закрыта.', 409)
        if not self.size: raise AssetError('Пустой файл нельзя использовать в пакете.')
        self.file.flush(); os.fsync(self.file.fileno()); self.file.close()
        meta = {'id': self.id, 'name': self.name, 'size': self.size, 'sha256': self.hash.hexdigest()}
        target = self.store.root / self.id
        with self.store.lock:
            published = False
            try:
                # link is no-clobber; published bytes have no mutating API.
                os.link(self.path, target)
                published = True
                os.chmod(target, 0o400)
                with self.store.connect() as db:
                    db.execute('INSERT INTO assets VALUES (?,?)', (self.id, json.dumps(meta)))
                self.done = True
            except BaseException:
                if published: target.unlink(missing_ok=True)
                raise
            finally:
                self.close()
        return meta

    def close(self):
        if self.closed: return
        self.closed = True
        self.file.close()
        self.path.unlink(missing_ok=True)
        with self.store.lock: self.store.active.discard(self.id)


class AdbDelivery:
    """No permission changes, root, URL fetches, or user path overwrite."""
    def stage(self, serial, source, frozen, cancel):
        remote = frozen['remote_path']
        if not re.fullmatch(r'/sdcard/Download/FarmTasks/[a-f0-9]{32}/[0-9]+/[a-f0-9]{32}(?:\.[a-z0-9]{1,12})?', remote):
            raise AssetError('Недопустимый путь доставки.', 409)
        partial = remote + '.' + uuid.uuid4().hex + '.partial'
        evidence = dict(frozen, status='verified', reused=False, media_scan='not_requested')
        def check_cancel():
            if cancel.is_set(): raise AssetError('Доставка отменена до запуска сценария.', 409)
        def shell(cmd):
            check_cancel()
            return adb.shell(serial, cmd, timeout=20).strip()
        def checksum(path):
            result = shell(f'sha256sum {path}')
            fields = result.split()
            if not fields or not re.fullmatch(r'[a-fA-F0-9]{64}', fields[0]):
                raise AssetError('Телефон не подтвердил SHA-256 файла. Сценарий не запущен.', 409)
            return fields[0].lower()
        touched = False
        try:
            check_cancel()
            parent = str(PurePosixPath(remote).parent)
            # /sdcard itself is Android's standard storage alias. Descendants must not be links.
            directories = ['/sdcard/Download', '/sdcard/Download/FarmTasks', str(PurePosixPath(parent).parent), parent]
            for directory in directories:
                shell(f'test ! -L {directory} && mkdir -p {directory} && test -d {directory}')
            state = shell(f'if test -L {remote}; then echo unsafe; elif test -f {remote}; then echo file; elif test -e {remote}; then echo unsafe; else echo missing; fi')
            if state == 'file':
                if checksum(remote) != frozen['sha256']:
                    raise AssetError('Путь доставки уже занят другим файлом. Перезапись запрещена.', 409)
                evidence['reused'] = True
            elif state == 'missing':
                touched = True
                adb.raw(['push', str(source), partial], serial=serial, timeout=120)
                check_cancel()
                if checksum(partial) != frozen['sha256']:
                    raise AssetError('Переданные байты не совпали с SHA-256. Сценарий не запущен.', 409)
                shell(f'mv -n {partial} {remote}')
                if shell(f'test ! -L {remote} && test -f {remote} && echo file') != 'file' or checksum(remote) != frozen['sha256']:
                    raise AssetError('Финальный файл не прошёл проверку. Сценарий не запущен.', 409)
            else:
                raise AssetError('Путь доставки занят или небезопасен. Сценарий не запущен.', 409)
            check_cancel()
            try:
                output = shell(f'am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file://{remote}')
                evidence['media_scan'] = 'requested' if 'Broadcast completed' in output and 'Exception' not in output and 'Error' not in output else 'unavailable'
            except adb.AdbError:
                evidence['media_scan'] = 'unavailable'
            check_cancel()
            return evidence
        except adb.AdbError:
            raise AssetError('ADB не подтвердил доставку и SHA-256 файла. Проверьте телефон; сценарий не запущен.', 409) from None
        finally:
            if touched:
                # Only this attempt's generated temporary name; never delete final or arbitrary paths.
                try: adb.shell(serial, f'rm -f {partial}', timeout=10)
                except adb.AdbError: pass
