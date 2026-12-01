"""Bounded historical successes, without parameters, source or device captures.

This is reuse evidence only, never admission for an account/device or a package.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import tempfile
import threading
from pathlib import Path

from . import config

MAX_RECORDS = 512
MAX_BYTES = 512 * 1024
_lock = threading.RLock()
log = logging.getLogger('farm.block_verification')
_FIELDS = {'scenario_key', 'execution_bundle_revision', 'job_id', 'finished_at', 'serial'}


def _path():
    return Path(config.DATA_DIR) / 'block_verification.json'


def _valid(record):
    return (isinstance(record, dict) and set(record) == _FIELDS
            and isinstance(record['scenario_key'], str)
            and re.fullmatch(r'[a-zA-Z0-9_]{1,128}', record['scenario_key']) is not None
            and isinstance(record['execution_bundle_revision'], str)
            and re.fullmatch(r'[0-9a-f]{64}', record['execution_bundle_revision']) is not None
            and isinstance(record['job_id'], str) and 0 < len(record['job_id']) <= 128
            and isinstance(record['serial'], str) and len(record['serial']) <= 256
            and type(record['finished_at']) in (int, float)
            and math.isfinite(record['finished_at']) and record['finished_at'] > 0)


def load():
    """No cache: restart and failed writes cannot leave optimistic evidence."""
    try:
        with _path().open('rb') as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return []
        data = json.loads(raw)
        if (not isinstance(data, dict) or data.get('schema') != 1
                or not isinstance(data.get('records'), list) or len(data['records']) > MAX_RECORDS):
            return []
        return [record for record in data['records'] if _valid(record)]
    except (OSError, ValueError, TypeError, RecursionError):
        return []


def record_completed(job):
    """Called with the frozen scenario before the runner releases its snapshot."""
    temporary = None
    try:
        from .block_catalog import _full_clean
        sc = job._scenario
        evidence = job.to_dict(with_log=True)
        revision = evidence.get('execution_bundle_revision', '')
        if sc is None or not _full_clean(evidence, revision, sc):
            return False
        record = {'scenario_key': job.scenario_key, 'execution_bundle_revision': revision,
                  'job_id': job.id, 'finished_at': job.finished_at, 'serial': job.serial}
        if not _valid(record):
            return False
        with _lock:
            records = {(r['scenario_key'], r['execution_bundle_revision']): r for r in load()}
            key = (job.scenario_key, revision)
            if key not in records or records[key]['finished_at'] < job.finished_at:
                records[key] = record
            latest = sorted(records.values(), key=lambda r: r['finished_at'], reverse=True)[:MAX_RECORDS]
            raw = json.dumps({'schema': 1, 'records': latest}, ensure_ascii=True).encode('utf-8')
            if len(raw) > MAX_BYTES:
                return False
            target = _path()
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.block-verification-', suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        return True
    except Exception:  # Evidence storage must never change execution outcome.
        log.warning('Block verification evidence was not saved', exc_info=True)
        return False
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
