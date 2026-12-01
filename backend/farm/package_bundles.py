"""Durable, verified accepted execution snapshots; inspection never imports code."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path, PurePosixPath

from .execution import _Catalog

MAX_FILES = 4096
MAX_BYTES = 256 * 1024 * 1024
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_INVENTORY_BYTES = 2 * 1024 * 1024
# Cover a full list(limit=100) traversal plus recently inspected packages.
MAX_CACHED_BUNDLES = 128
_HEX = re.compile(r'[0-9a-f]{64}\Z')
_ID = re.compile(r'[A-Za-z0-9_-]{1,128}\Z')
_ERROR = 'сохранённая версия пакета недоступна или повреждена'


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _relative(name):
    if not isinstance(name, str) or not name or '\\' in name or '\x00' in name:
        raise ValueError(_ERROR)
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts or path.as_posix() != name or name == '.':
        raise ValueError(_ERROR)
    return Path(name)


def _directory(path):
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise ValueError(_ERROR)


def _read(path, limit):
    # O_NOFOLLOW also closes the check/open race for the file itself.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError('сохранённая версия пакета превышает допустимый размер или повреждена')
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('сохранённая версия пакета превышает допустимый размер')
    return raw


def _entries(directory):
    _directory(directory)
    entries = 0
    pending = [directory]
    while pending:
        current = pending.pop()
        _directory(current)
        with os.scandir(current) as listing:
            for entry in listing:
                entries += 1
                if entries > MAX_FILES * 2:
                    raise ValueError('слишком много файлов в сохранённой версии пакета')
                path = Path(entry.path)
                name = path.relative_to(directory).as_posix()
                _relative(name)
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)
                elif not stat.S_ISREG(info.st_mode):
                    raise ValueError(_ERROR)
                yield name, path, info


def _files(directory, directories=None, modes=None):
    result, total = {}, 0
    for name, path, info in _entries(directory):
        if stat.S_ISDIR(info.st_mode):
            if directories is not None:
                directories.append(name)
            continue
        if len(result) >= MAX_FILES:
            raise ValueError('слишком много файлов в сохранённой версии пакета')
        raw = _read(path, min(MAX_FILE_BYTES, MAX_BYTES - total))
        total += len(raw)
        result[name] = raw
        if modes is not None:
            modes[name] = stat.S_IMODE(info.st_mode) & 0o777
    return result


def _stat_signature(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _bundle_revision(files):
    digest = hashlib.sha256()
    for name, raw in sorted(files.items(), key=lambda item: PurePosixPath(item[0])):
        encoded = name.encode()
        digest.update(len(encoded).to_bytes(8, 'big') + encoded)
        digest.update(len(raw).to_bytes(8, 'big') + raw)
    return digest.hexdigest()


def _execution_revision(files, path):
    digest = hashlib.sha256(files[path])
    prefix = str(PurePosixPath(path).with_suffix('')) + '_assets/'
    for name, raw in sorted(files.items(), key=lambda item: PurePosixPath(item[0])):
        if name.startswith(prefix):
            encoded = name[len(prefix):].encode()
            digest.update(len(encoded).to_bytes(8, 'big') + encoded)
            digest.update(len(raw).to_bytes(8, 'big') + raw)
    return digest.hexdigest()


def _write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())


def _sync(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class BundleStore:
    def __init__(self, root):
        self.root = Path(root)
        self._checked = OrderedDict()
        self._cache_lock = threading.RLock()

    def _path(self, package_id):
        if not isinstance(package_id, str) or not _ID.fullmatch(package_id):
            raise ValueError('недопустимый идентификатор пакета')
        return self.root / package_id

    def _validate(self, package_id, descriptor):
        directory = self._path(package_id)
        if not isinstance(descriptor, dict) or descriptor.get('schema') != 1:
            raise ValueError(_ERROR)
        if descriptor.get('package_id') != package_id:
            raise ValueError(_ERROR)
        for field in ('bundle_revision', 'execution_revision', 'inventory_sha256'):
            if not isinstance(descriptor.get(field), str) or not _HEX.fullmatch(descriptor[field]):
                raise ValueError(_ERROR)
        _directory(self.root)
        _directory(directory)
        raw = _read(directory / 'inventory.json', MAX_INVENTORY_BYTES)
        if _hash(raw) != descriptor['inventory_sha256']:
            raise ValueError(_ERROR)
        inventory = json.loads(raw)
        if not isinstance(inventory, dict):
            raise ValueError(_ERROR)
        for field in ('schema', 'package_id', 'root_key', 'bundle_revision', 'execution_revision'):
            if inventory.get(field) != descriptor.get(field):
                raise ValueError(_ERROR)
        paths, expected = inventory.get('scenarios'), inventory.get('files')
        if (not isinstance(paths, dict) or not paths or len(paths) > MAX_FILES
                or not isinstance(expected, dict) or not expected or len(expected) > MAX_FILES):
            raise ValueError(_ERROR)
        root_key = descriptor.get('root_key')
        if not isinstance(root_key, str) or root_key not in paths:
            raise ValueError(_ERROR)
        for key, name in paths.items():
            path = _relative(name)
            if path.parent != Path('.') or path.suffix != '.py' or path.stem != key:
                raise ValueError(_ERROR)
            if name not in expected:
                raise ValueError(_ERROR)
        for name, info in expected.items():
            _relative(name)
            if (not isinstance(info, dict) or type(info.get('size')) is not int
                    or not 0 <= info['size'] <= MAX_FILE_BYTES
                    or type(info.get('mode', 0o644)) is not int
                    or not 0 <= info.get('mode', 0o644) <= 0o777
                    or not isinstance(info.get('sha256'), str) or not _HEX.fullmatch(info['sha256'])):
                raise ValueError(_ERROR)
        if sum(info['size'] for info in expected.values()) > MAX_BYTES:
            raise ValueError(_ERROR)
        expected_dirs = inventory.get('directories')
        if (not isinstance(expected_dirs, list) or len(expected_dirs) > MAX_FILES * 2
                or any(not isinstance(name, str) for name in expected_dirs)
                or len(set(expected_dirs)) != len(expected_dirs)):
            raise ValueError(_ERROR)
        for name in expected_dirs:
            _relative(name)
        directories = []
        files = _files(directory / 'snapshot', directories)
        if set(directories) != set(expected_dirs):
            raise ValueError(_ERROR)
        if set(files) != set(expected):
            raise ValueError(_ERROR)
        if any(len(raw) != expected[name]['size'] or _hash(raw) != expected[name]['sha256']
               for name, raw in files.items()):
            raise ValueError(_ERROR)
        if (_bundle_revision(files) != descriptor['bundle_revision']
                or _execution_revision(files, paths[root_key]) != descriptor['execution_revision']):
            raise ValueError(_ERROR)
        return inventory, files

    def save(self, package_id, frozen):
        """Publish immutable exact bytes before the package's durable database claim."""
        target = self._path(package_id)
        temporary = None
        try:
            catalog = getattr(frozen, 'execution_scenarios', None)
            if not isinstance(catalog, _Catalog):
                raise ValueError('у сценария отсутствует точная сохранённая версия')
            directories, modes = [], {}
            files = _files(catalog.directory, directories, modes)
            paths = {key: path.relative_to(catalog.directory).as_posix()
                     for key, path in catalog.paths.items()}
            revision = _bundle_revision(files)
            if (revision != frozen.execution_bundle_revision or revision != catalog.bundle_revision
                    or frozen.key not in paths
                    or _execution_revision(files, paths[frozen.key]) != frozen.execution_revision):
                raise ValueError('принятая версия сценария изменилась до сохранения')
            inventory = dict(schema=1, package_id=package_id, root_key=frozen.key,
                             bundle_revision=revision, execution_revision=frozen.execution_revision,
                             scenarios=paths, directories=sorted(directories), files={name: {'size': len(raw), 'sha256': _hash(raw), 'mode': modes[name]}
                                                     for name, raw in sorted(files.items())})
            raw = json.dumps(inventory, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()
            if len(raw) > MAX_INVENTORY_BYTES:
                raise ValueError('слишком много данных в сохранённой версии пакета')
            descriptor = {field: inventory[field] for field in
                          ('schema', 'package_id', 'root_key', 'bundle_revision', 'execution_revision')}
            descriptor['inventory_sha256'] = _hash(raw)
            self.root.mkdir(parents=True, exist_ok=True)
            _directory(self.root)
            if target.exists() or target.is_symlink():
                if self.available(package_id, descriptor):
                    return descriptor
                raise ValueError('пакет уже содержит другую или повреждённую сохранённую версию')
            temporary = Path(tempfile.mkdtemp(prefix='.staging-', dir=self.root))
            snapshot = temporary / 'snapshot'
            snapshot.mkdir()
            for name in directories:
                (snapshot / _relative(name)).mkdir(parents=True, exist_ok=True)
            for name, data in files.items():
                _write(snapshot / _relative(name), data)
            _write(temporary / 'inventory.json', raw)
            for directory, _, _ in os.walk(temporary, topdown=False):
                _sync(Path(directory))
            # Rename of a nonempty directory cannot replace another published bundle.
            temporary.rename(target)
            temporary = None
            _sync(self.root)
            return descriptor
        except (OSError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError(_ERROR) from exc
        finally:
            if temporary is not None:
                shutil.rmtree(temporary, ignore_errors=True)

    def _signature(self, package_id):
        directory = self._path(package_id)
        snapshot = directory / 'snapshot'
        result = []
        for path in (self.root, directory, snapshot):
            _directory(path)
            info = path.lstat()
            # Unrelated package additions change root timestamps, not this archive.
            signature = ((info.st_dev, info.st_ino, info.st_mode) if path == self.root
                         else _stat_signature(info))
            result.append((str(path), signature))
        inventory = directory / 'inventory.json'
        info = inventory.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_INVENTORY_BYTES:
            raise ValueError(_ERROR)
        result.append(('inventory.json', _stat_signature(info)))
        total, count = 0, 0
        for name, _, info in _entries(snapshot):
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
                count += 1
                if info.st_size > MAX_FILE_BYTES or total > MAX_BYTES or count > MAX_FILES:
                    raise ValueError(_ERROR)
            result.append(('snapshot/' + name, _stat_signature(info)))
        return tuple(sorted(result))

    def available(self, package_id, descriptor):
        """Read-only inspection; unchanged archives use a bounded stat-signature cache.

        Restore never trusts this cache: all executable bytes are hashed again.
        """
        try:
            self._path(package_id)
            identity = json.dumps(descriptor, sort_keys=True, separators=(',', ':'))
            signature = self._signature(package_id)
            with self._cache_lock:
                if self._checked.get(package_id) == (identity, signature):
                    self._checked.move_to_end(package_id)
                    return True
            self._validate(package_id, descriptor)
            if signature != self._signature(package_id):
                return False
            with self._cache_lock:
                self._checked[package_id] = (identity, signature)
                self._checked.move_to_end(package_id)
                while len(self._checked) > MAX_CACHED_BUNDLES:
                    self._checked.popitem(last=False)
            return True
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return False

    def restore(self, package_id, descriptor):
        """Verify all accepted bytes first, then load a new private execution catalog."""
        temporary, catalog = None, None
        try:
            inventory, files = self._validate(package_id, descriptor)
            temporary = tempfile.TemporaryDirectory(prefix='farm-execution-')
            directory = Path(temporary.name)
            for name in inventory['directories']:
                (directory / _relative(name)).mkdir(parents=True, exist_ok=True)
            for name, raw in files.items():
                path = directory / _relative(name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
                # Old schema1 inventories have no modes; retain their 0644 behavior.
                path.chmod(inventory['files'][name].get('mode', 0o644))
            paths = {key: directory / name for key, name in inventory['scenarios'].items()}
            catalog = _Catalog(paths, temporary)
            # Identity is checked before the first scenario import, including all resources.
            if (catalog.bundle_revision != descriptor['bundle_revision']
                    or catalog.revisions[inventory['root_key']] != descriptor['execution_revision']):
                raise ValueError(_ERROR)
            root = catalog.get(inventory['root_key'])
            if root.error:
                raise ValueError('не удалось загрузить сохранённую версию: ' + root.error)
            root.execution_scenarios = catalog
            root.execution_bundle_revision = catalog.bundle_revision
            root.execution_dependencies = {key: revision for key, revision in catalog.revisions.items()
                                           if key != root.key}
            return root
        except BaseException as exc:
            if catalog is not None:
                catalog.release()
            elif temporary is not None:
                temporary.cleanup()
            if isinstance(exc, (OSError, ValueError, TypeError, KeyError, RecursionError)):
                raise ValueError(_ERROR) from exc
            raise

    def remove(self, package_id):
        """Remove only this package's durable bytes; private running copies are separate."""
        directory = self._path(package_id)
        with self._cache_lock:
            self._checked.pop(package_id, None)
        try:
            if not self.root.exists():
                return
            _directory(self.root)
            if not directory.exists() and not directory.is_symlink():
                return
            _directory(directory)
            shutil.rmtree(directory)
            _sync(self.root)
        except OSError as exc:
            raise ValueError(_ERROR) from exc
