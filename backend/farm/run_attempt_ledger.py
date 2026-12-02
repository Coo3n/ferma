"""Bounded completion history, independent of the latest-result projection.

No backfill, execution inputs, device calls, retries or success-rate inference.
Only observed completed attempts are counted. The writer is process-local,
matching the runner and device_run_evidence store's single-server ownership.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import tempfile
import threading
import time

from . import config

MAX_RECORDS = 4096
MAX_BYTES = 4 * 1024 * 1024
_lock = threading.RLock()
_barriers = {}
log = logging.getLogger('farm.run_attempt_ledger')
_ENV_FIELDS = ('android', 'api', 'version_name', 'version_code', 'system_locale',
               'app_locale_override', 'language', 'language_source')
_PAYLOAD_FIELDS = {'schema', 'attempts', 'discarded_through', 'truncated',
                   'history_reset', 'recording_started_at'}


def _path():
    return Path(config.DATA_DIR) / 'run_attempt_ledger.json'


def _pending(target):
    return target.with_suffix('.pending')


def _time(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _encode(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')


def _barrier(target):
    previous = _barriers.get(target)
    try:
        with _pending(target).open('rb') as stream:
            raw = stream.read(257)
        data = json.loads(raw) if len(raw) <= 256 else None
        if not isinstance(data, dict) or set(data) != {'after'} or not _time(data['after']):
            raise ValueError('invalid pending marker')
        value = data['after']
    except (OSError, ValueError, TypeError, RecursionError):
        value = previous if previous is not None else time.time()
    _barriers[target] = max(previous or 0, value)
    return _barriers[target]


def _mark_pending(target, after):
    _barriers[target] = max(_barriers.get(target, 0), after)
    target.parent.mkdir(parents=True, exist_ok=True)
    with _pending(target).open('wb') as stream:
        stream.write(_encode({'after': _barriers[target]}))
        stream.flush()
        os.fsync(stream.fileno())


def _valid_payload(data):
    from .device_run_evidence import _valid
    if (not isinstance(data, dict) or set(data) != _PAYLOAD_FIELDS
            or type(data['schema']) is not int or data['schema'] != 1
            or not isinstance(data['attempts'], list) or len(data['attempts']) > MAX_RECORDS
            or not _time(data['discarded_through']) or not _time(data['recording_started_at'])
            or type(data['truncated']) is not bool or type(data['history_reset']) is not bool):
        return False
    seen = set()
    for entry in data['attempts']:
        if (not isinstance(entry, dict) or set(entry) != {'record', 'conflicting_delivery'}
                or type(entry['conflicting_delivery']) is not bool or not _valid(entry['record'])):
            return False
        record = entry['record']
        if record['job_id'] in seen or record['finished_at'] <= data['discarded_through']:
            return False
        seen.add(record['job_id'])
    return True


def _load():
    target = _path()
    try:
        if target in _barriers or _pending(target).exists():
            return None, 'unavailable', _barrier(target)
        with target.open('rb') as stream:
            raw = stream.read(MAX_BYTES + 1)
        data = json.loads(raw) if len(raw) <= MAX_BYTES else None
        if not _valid_payload(data):
            return None, 'unavailable', _barrier(target)
        return data, 'available', data['discarded_through']
    except FileNotFoundError:
        return None, 'missing', 0
    except (OSError, ValueError, TypeError, RecursionError):
        return None, 'unavailable', _barrier(target)


def _outcome(entry):
    record = entry['record']
    if entry['conflicting_delivery']:
        return 'unknown'
    if record['status'] in {'failed', 'cancelled'}:
        return record['status']
    if not record['evidence_complete']:
        return 'unknown'
    if record['has_operator_actions']:
        return 'intervened'
    return 'clean' if record['full_clean'] else 'unknown'


def _environment_key(record):
    apps = record.get('compatibility_environment', {}).get('apps', [])
    # Missing, partial or changed observations must not form a comparable cohort.
    if not apps or any(app['status'] != 'verified'
                       or app['after']['observed_at'] > record['finished_at'] for app in apps):
        return None
    dimensions = sorted((app['package'], *(app['before'][key] for key in _ENV_FIELDS)) for app in apps)
    if any(value in (None, '') for dimension in dimensions for value in dimension):
        return None
    return hashlib.sha256(_encode(dimensions)).hexdigest()


def _present(entry):
    record = deepcopy(entry['record'])
    environment_key = None if entry['conflicting_delivery'] else _environment_key(record)
    grouping_key = None
    if environment_key and record['execution_bundle_revision']:
        grouping_key = hashlib.sha256(_encode([record['scenario_key'], record['serial'],
            record['execution_bundle_revision'], environment_key])).hexdigest()
    return {**record, 'conflicting_delivery': entry['conflicting_delivery'],
            'outcome': _outcome(entry), 'environment_key': environment_key,
            'grouping_key': grouping_key}


def read(scenario_key=None, bundle_revision=None):
    """Validated attempts, newest first; absence of history is never zero failures.

Retention is global. Oldest/newest timestamps describe the returned selection,
not an exhaustive time window. Missing observation keys cannot be grouped.
"""
    with _lock:
        data, status, barrier = _load()
        entries = data['attempts'] if data is not None else []
        selected = [entry for entry in entries
                    if (scenario_key is None or entry['record']['scenario_key'] == scenario_key)
                    and (bundle_revision is None or entry['record']['execution_bundle_revision'] == bundle_revision)]
        selected.sort(key=lambda entry: (entry['record']['finished_at'], entry['record']['job_id']), reverse=True)
        timestamps = [entry['record']['finished_at'] for entry in selected]
        return {'attempts': [_present(entry) for entry in selected], 'storage_status': status,
                'retention': {'scope': 'retained_completed_attempts',
                    'max_records': MAX_RECORDS, 'max_bytes': MAX_BYTES,
                    'global_retained_count': len(entries),
                    'truncated': data['truncated'] if data else False,
                    'discarded_through': barrier,
                    'history_reset': data['history_reset'] if data else status == 'unavailable',
                    'recording_started_at': data['recording_started_at'] if data else None,
                    'oldest_finished_at': min(timestamps) if timestamps else None,
                    'newest_finished_at': max(timestamps) if timestamps else None}}


def record_completed(record):
    """Accept only the runner's sanitized completion proof; never raise.

Duplicate job IDs are immutable. Conflicting deliveries become unknown. Evict
whole timestamp cohorts so even an evicted duplicate cannot re-enter later.
Write loss invalidates the historical window independently of latest evidence.
"""
    from .device_run_evidence import _valid
    temporary = None
    target = _path()
    after = None
    with _lock:
        try:
            if not _valid(record):
                return False
            record = deepcopy(record)
            data, status, barrier = _load()
            previous = next((entry for entry in data['attempts']
                             if entry['record']['job_id'] == record['job_id']), None) if data else None
            # A retained identity must still become unknown on conflicting
            # delivery, even if the conflicting timestamp predates retention.
            if previous is None and record['finished_at'] <= barrier:
                if status == 'unavailable':
                    _mark_pending(target, barrier)
                return False
            if data is None:
                data = {'schema': 1, 'attempts': [], 'discarded_through': barrier,
                        'truncated': False, 'history_reset': status == 'unavailable',
                        'recording_started_at': time.time()}
            if previous is not None:
                if previous['record'] == record or previous['conflicting_delivery']:
                    return True
                previous['conflicting_delivery'] = True
            else:
                data['attempts'].append({'record': record, 'conflicting_delivery': False})
            data['attempts'].sort(key=lambda entry: (entry['record']['finished_at'], entry['record']['job_id']), reverse=True)
            after = max(barrier, record['finished_at'], *(entry['record']['finished_at'] for entry in data['attempts']))
            raw = _encode(data)
            while len(data['attempts']) > MAX_RECORDS or len(raw) > MAX_BYTES:
                if not data['attempts']:
                    raise ValueError('retention metadata exceeds storage limit')
                cutoff = data['attempts'][-1]['record']['finished_at']
                data['attempts'] = [entry for entry in data['attempts'] if entry['record']['finished_at'] > cutoff]
                data['discarded_through'] = max(data['discarded_through'], cutoff)
                data['truncated'] = True
                raw = _encode(data)
            _mark_pending(target, after)
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.run-attempts-', suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
            _pending(target).unlink()
            _barriers.pop(target, None)
            return True
        except Exception:
            try:
                _mark_pending(target, after if after is not None else time.time())
            except OSError:
                pass
            log.warning('Run attempt history was not saved')
            return False
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
