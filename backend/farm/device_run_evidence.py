"""Bounded completion proofs per scenario, device and frozen execution bundle.

Only derived boolean evidence is retained. This is historical evidence, not a
certificate for the current device environment or permission to execute again.
"""
from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path
import re
import tempfile
import threading
import time

from . import config, compatibility_environment

STATE_PRIORITY = {'clean': 0, 'partial': 1, 'unknown': 2, 'failed': 3}
MAX_RECORDS = 2048
MAX_BYTES = 2 * 1024 * 1024
_lock = threading.RLock()
_unavailable = set()
_barriers = {}
log = logging.getLogger('farm.device_run_evidence')
_FLAGS = {'full_clean', 'evidence_complete', 'has_operator_actions',
          'has_review_flags', 'degraded', 'partial_range', 'has_error'}
_FIELDS = _FLAGS | {'scenario_key', 'execution_bundle_revision', 'serial',
                    'job_id', 'finished_at', 'status'}


def _path():
    return Path(config.DATA_DIR) / 'device_run_evidence.json'


def _pending(path):
    return path.with_suffix('.pending')


def _valid(record):
    if not isinstance(record, dict) or set(record) not in (_FIELDS, _FIELDS | {'compatibility_environment'}):
        return False
    if not all(type(record[key]) is bool for key in _FLAGS):
        return False
    if not (isinstance(record['scenario_key'], str)
            and re.fullmatch(r'[a-zA-Z0-9_]{1,128}', record['scenario_key'])
            and isinstance(record['execution_bundle_revision'], str)
            and (record['execution_bundle_revision'] == '' or
                 re.fullmatch(r'[0-9a-f]{64}', record['execution_bundle_revision']))
            and isinstance(record['serial'], str) and 0 < len(record['serial']) <= 256
            and isinstance(record['job_id'], str) and 0 < len(record['job_id']) <= 128
            and record['status'] in {'passed', 'failed', 'cancelled'}
            and type(record['finished_at']) in (int, float)
            and math.isfinite(record['finished_at']) and record['finished_at'] > 0):
        return False
    if 'compatibility_environment' in record and compatibility_environment.bound(
            record['compatibility_environment'], job_id=record['job_id'], serial=record['serial'],
            revision=record['execution_bundle_revision']) is None:
        return False
    return not record['full_clean'] or (
        record['status'] == 'passed' and record['execution_bundle_revision']
        and record['evidence_complete'] and not any(record[key] for key in
        ('has_operator_actions', 'has_review_flags', 'degraded', 'partial_range', 'has_error')))


def state(record):
    """Consume only validated store records; never reconstruct a fake timeline."""
    if record['status'] == 'failed':
        return 'failed'
    if record['status'] == 'cancelled':
        return 'partial'
    if not record['evidence_complete']:
        return 'unknown'
    return 'clean' if record['full_clean'] else 'partial'


def _valid_time(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _recovery_barrier(target):
    """Keep lost outcomes newer than any delayed completion, across restarts."""
    try:
        with _pending(target).open('rb') as stream:
            raw = stream.read(257)
        data = json.loads(raw) if len(raw) <= 256 else None
        if not isinstance(data, dict) or not _valid_time(data.get('after')):
            raise ValueError('invalid pending marker')
        barrier = data['after']
    except FileNotFoundError:
        barrier = _barriers.get(target, time.time())
    except (OSError, ValueError, TypeError, RecursionError):
        # Legacy/truncated markers and corrupt history have no trusted ordering.
        barrier = _barriers.get(target, time.time())
    _barriers[target] = max(_barriers.get(target, 0), barrier)
    return _barriers[target]


def _mark_pending(target, barrier):
    _barriers[target] = max(_barriers.get(target, 0), barrier)
    target.parent.mkdir(parents=True, exist_ok=True)
    with _pending(target).open('wb') as marker:
        marker.write(json.dumps({'after': _barriers[target]}).encode('ascii'))
        marker.flush()
        os.fsync(marker.fileno())


def _load():
    target = _path()
    with _lock:
        try:
            if target in _unavailable or _pending(target).exists():
                return [], 'unavailable', _recovery_barrier(target)
            with target.open('rb') as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                return [], 'unavailable', _recovery_barrier(target)
            data = json.loads(raw)
            if (not isinstance(data, dict) or data.get('schema') != 1
                    or not isinstance(data.get('records'), list)
                    or not _valid_time(data.get('recovery_after', 0))
                    or len(data['records']) > MAX_RECORDS
                    or not all(_valid(record) for record in data['records'])):
                return [], 'unavailable', _recovery_barrier(target)
            return data['records'], 'available', data.get('recovery_after', 0)
        except FileNotFoundError:
            return [], 'missing', 0
        except (OSError, ValueError, TypeError, RecursionError):
            return [], 'unavailable', _recovery_barrier(target)


def load():
    """Read-only, uncached; missing and unavailable are distinct API states."""
    records, status, _ = _load()
    return records, status


def _record_key(record):
    # Retain observed combinations, while still allowing a newer failure with
    # the same measured environment to replace its older clean outcome.
    apps = record.get('compatibility_environment', {}).get('apps', [])
    dimensions = tuple(sorted((app['package'], *(app['before'].get(key) for key in
                        ('android', 'api', 'version_name', 'version_code', 'language', 'system_locale')))
                              for app in apps))
    return record['scenario_key'], record['serial'], record['execution_bundle_revision'], dimensions


def record_completed(job):
    """Classify while the runner still owns the frozen scenario; never raise."""
    temporary = None
    barrier = None
    target = _path()
    try:
        from .block_catalog import _full_clean
        from .compatibility_matrix import _EVIDENCE_FIELDS
        evidence = job.to_dict(with_log=True)
        if evidence.get('status') not in {'passed', 'failed', 'cancelled'}:
            return False
        sc = job._scenario
        revision = evidence.get('execution_bundle_revision', '')
        record = {'scenario_key': job.scenario_key, 'serial': job.serial,
                  'execution_bundle_revision': revision, 'job_id': job.id,
                  'finished_at': job.finished_at, 'status': job.status,
                  'evidence_complete': sc is not None and all(k in evidence for k in _EVIDENCE_FIELDS),
                  'full_clean': bool(sc is not None and _full_clean(evidence, revision, sc)),
                  'has_operator_actions': bool(evidence.get('operator_actions')),
                  'has_review_flags': bool(evidence.get('review_flags')),
                  'degraded': bool(evidence.get('degraded')),
                  'partial_range': evidence.get('start_step') != 0 or evidence.get('stop_step') is not None,
                  'has_error': bool(evidence.get('error'))}
        environment = compatibility_environment.for_job(job)
        if environment is not None:
            record['compatibility_environment'] = environment
        if not _valid(record):
            return False
        # Attempt history is independent of the latest-result projection: older
        # deliveries and repeated callbacks still need deduplication there.
        # Its failure must not invalidate successfully retained latest evidence.
        from . import run_attempt_ledger
        run_attempt_ledger.record_completed(record)
        with _lock:
            saved, storage_status, recovery_after = _load()
            if record['finished_at'] <= recovery_after:
                if storage_status == 'unavailable':
                    _mark_pending(target, recovery_after)
                return False
            records = {_record_key(r): r
                       for r in saved}
            key = _record_key(record)
            if key in records:
                previous = records[key]
                if (previous['finished_at'], STATE_PRIORITY[state(previous)]) >= (
                        record['finished_at'], STATE_PRIORITY[state(record)]):
                    return True
            records[key] = record
            latest = sorted(records.values(), key=lambda r: r['finished_at'], reverse=True)[:MAX_RECORDS]
            barrier = max(recovery_after, *(r['finished_at'] for r in records.values()))
            payload = {'schema': 1, 'records': latest, 'recovery_after': recovery_after}
            raw = json.dumps(payload, ensure_ascii=True).encode('utf-8')
            while len(raw) > MAX_BYTES and latest:
                latest.pop()
                raw = json.dumps(payload, ensure_ascii=True).encode('utf-8')
            target.parent.mkdir(parents=True, exist_ok=True)
            # A crash/failed replace must not resurrect an older clean result.
            # Only a numeric ordering barrier survives, with no execution input.
            _mark_pending(target, barrier)
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.device-evidence-',
                                             suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
            _pending(target).unlink()
            _unavailable.discard(target)
            _barriers.pop(target, None)
        return True
    except Exception:
        # Fail closed in this process even if the filesystem cannot save a marker.
        _unavailable.add(target)
        try:
            _mark_pending(target, barrier if barrier is not None else time.time())
        except OSError:
            pass
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        log.warning('Device completion evidence was not saved')
        return False
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
