"""Private, bounded certificates issued only after full live repair verification."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import tempfile

from . import config
from .failure_replay import Unavailable, _read as read_artifact, MAX_XML, validate_id

MAX_BYTES = 128 * 1024
MAX_RECORDS = 256
_RECORD = re.compile(r'[0-9a-f]{32}\.json\Z')
_BINDING = ('id', 'representative', 'scenario_key', 'source_revision', 'source_bundle',
            'family', 'step_index', 'selector', 'context', 'copy', 'trial')
_JOB = ('id', 'scenario_key', 'serial', 'created_at', 'finished_at', 'status', 'error',
        'execution_revision', 'execution_bundle_revision', 'operator_actions',
        'review_flags', 'degraded', 'start_step', 'stop_step', 'step_total')
_REPORT = ('job', 'serial', 'status', 'execution_revision', 'execution_bundle_revision', 'app_version')


def _encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).encode()


def _directory(create=False):
    path = Path(config.DATA_DIR) / 'repair_evidence'
    if path.is_symlink():
        raise Unavailable('Хранилище доказательств недоступно.')
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def _read(path, limit):
    if path.is_symlink() or not path.is_file():
        raise Unavailable('Сохранённое доказательство недоступно.')
    with path.open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise Unavailable('Сохранённое доказательство слишком большое.')
    return raw


def _atomic(path, raw):
    fd, temporary = tempfile.mkstemp(prefix='.pending-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try: os.fsync(directory_fd)
        finally: os.close(directory_fd)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _key(create=False):
    directory = _directory(create)
    path = directory / '.key'
    if create and not path.exists() and not path.is_symlink():
        # Never silently replace a lost key protecting existing certificates.
        with os.scandir(directory) as entries:
            for index, entry in enumerate(entries):
                if index >= MAX_RECORDS + 2 or _RECORD.fullmatch(entry.name):
                    raise Unavailable('Ключ доказательств утрачен.')
        _atomic(path, os.urandom(32))
    key = _read(path, 32)
    if len(key) != 32:
        raise Unavailable('Ключ доказательств повреждён.')
    return key


def _mac(key, purpose, value):
    return hmac.new(key, purpose.encode() + b'\0' + _encoded(value), hashlib.sha256).hexdigest()


def params_digest(params):
    return 'hmac-v1:' + _mac(_key(create=True), 'params-v1', params)


def _binding(candidate, key):
    return _mac(key, 'candidate-v1', {k: candidate[k] for k in _BINDING})


def path_for(identity):
    if not isinstance(identity, str) or not _RECORD.fullmatch(identity + '.json'):
        raise Unavailable('Недопустимый идентификатор доказательства.')
    return _directory() / (identity + '.json')


def save(candidate, trial, report, artifacts):
    """Caller has just verified original facts and full clean trial under rollout lock."""
    key = _key(create=True)
    path = path_for(candidate['id'])
    facts = {k: trial[k] for k in _JOB}
    facts['timeline'] = [{k: row[k] for k in ('i', 'status', 'degraded') if k in row}
                         for row in trial['timeline']]
    saved_report = {k: report[k] for k in _REPORT}
    saved_report['app_version'] = {k: report['app_version'][k] for k in ('package', 'name', 'code')}
    payload = dict(binding=_binding(candidate, key), trial=facts, artifacts=artifacts, report=saved_report)
    envelope = dict(schema=1, payload=payload, signature=_mac(key, 'evidence-v1', payload))
    raw = _encoded(envelope)
    if len(raw) > MAX_BYTES:
        raise Unavailable('Доказательство слишком большое для памяти исправлений.')
    # Bound total storage and work. Refuse an unexpectedly polluted directory.
    entries = []
    with os.scandir(path.parent) as iterator:
        for entry in iterator:
            if len(entries) >= MAX_RECORDS + 2:
                raise Unavailable('Хранилище доказательств переполнено.')
            entries.append(entry)
    records = [entry for entry in entries if _RECORD.fullmatch(entry.name)
               and entry.is_file(follow_symlinks=False) and entry.name != path.name]
    expired_capacity = sorted(records, key=lambda entry: entry.stat(follow_symlinks=False).st_mtime)
    _atomic(path, raw)
    # A failed write must not destroy the previous last proven repair.
    for entry in expired_capacity[:max(0, len(records) + 1 - MAX_RECORDS)]:
        Path(entry.path).unlink()


def load(candidate):
    key = _key()
    envelope = json.loads(_read(path_for(candidate['id']), MAX_BYTES))
    if not isinstance(envelope, dict) or envelope.get('schema') != 1:
        raise Unavailable('Версия доказательства не поддерживается.')
    payload = envelope['payload']
    if (not hmac.compare_digest(envelope['signature'], _mac(key, 'evidence-v1', payload))
            or not hmac.compare_digest(payload['binding'], _binding(candidate, key))):
        raise Unavailable('Сохранённое доказательство изменено.')
    return payload


def _artifact_paths(candidate):
    return ((candidate['representative'], (('report.json', 128 * 1024),
              ('failure_size.json', 4096), ('failure_hierarchy.xml', MAX_XML))),
            (candidate['trial']['job_id'], (('report.json', 128 * 1024),)))


def artifacts(root, candidate):
    key = _key()
    result = {}
    for identity, names in _artifact_paths(candidate):
        validate_id(identity)
        for name, limit in names:
            result[identity + '/' + name] = _mac(key, 'artifact-v1', read_artifact(root / identity, name, limit))
    return result


def check_artifacts(root, candidate, expected):
    key = _key()
    for identity, names in _artifact_paths(candidate):
        validate_id(identity)
        directory = root / identity
        if directory.is_symlink():
            raise Unavailable('Папка исторических фактов недоступна.')
        if not directory.exists():
            continue  # Retention removes entire historical job directories.
        for name, limit in names:
            actual = _mac(key, 'artifact-v1', read_artifact(directory, name, limit))
            if not hmac.compare_digest(actual, expected[identity + '/' + name]):
                raise Unavailable('Исторические факты изменились.')
