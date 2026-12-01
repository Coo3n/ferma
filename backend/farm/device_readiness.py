"""Bounded, read-only batch observations. This is never an admission verdict."""
from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor, wait
from copy import deepcopy
from datetime import datetime, timezone
import threading
import time

from . import device_capabilities as capabilities
from . import compatibility_environment
from .environment_requirements import EnvironmentRequirements, evaluate_requirements
from .devices import registry

MAX_DEVICES = 200
CONCURRENCY = 4
CACHE_SECONDS = 30
BATCH_SECONDS = 20


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _error(code: str, *, history: dict | None = None) -> dict:
    messages = {
        'offline': 'Телефон не в сети. Подключите его и повторите проверку.',
        'not_found': 'Телефон не найден. Обновите список устройств.',
        'read_error': 'Не удалось прочитать профиль. Проверьте подключение и повторите.',
        'timeout': 'Время проверки истекло. Повторите проверку этого устройства.',
        'busy': 'Очередь диагностики заполнена. Повторите проверку позже.',
    }
    return {'status': 'offline' if code == 'offline' else 'error', 'checked_at': _now(),
            'report': None, 'error': {'code': code, 'message': messages[code]},
            'history': history or {'saved': False, 'error_code': 'not_collected'}, 'cached': False}


class ReadinessChecker:
    """One process-wide pool and queue; concurrent requests share in-flight serial/package sets.

    Transport is already capped at six seconds by the existing collector. At
    the batch deadline queued work is cancelled, and running observations may
    finish saving in the background. A timeout response never implies success.
    """

    def __init__(self):
        self._pool = ThreadPoolExecutor(max_workers=CONCURRENCY, thread_name_prefix='readiness')
        self._lock = threading.RLock()
        self._inflight: dict[tuple[str, tuple[str, ...]], Future] = {}
        self._cache: OrderedDict[tuple[str, tuple[str, ...]], tuple[float, dict]] = OrderedDict()
        self._clock = time.monotonic

    def _observe(self, serial: str, deadline: float, save, packages: tuple[str, ...] = ()) -> tuple[float, dict]:
        started = self._clock()
        observation_started_at = _now()
        if started >= deadline:
            return started, _error('timeout')
        device = registry.get(serial)
        if device is None:
            return started, _error('not_found')
        if not device.online:
            return started, _error('offline', history=save(serial, error_code='offline'))
        try:
            snapshot = capabilities.collect(serial)
        except Exception:
            # No transport stderr, serials, paths or unexpected exception text.
            result = _error('read_error', history=save(serial, error_code='read_error'))
        else:
            result = {
                'status': 'measured' if snapshot['status'] == 'complete' else 'partial',
                'checked_at': snapshot['checked_at'], 'report': snapshot, 'error': None,
                'history': save(serial, snapshot), 'cached': False,
            }
        if packages:
            remaining = deadline - self._clock()
            # The shared probe has a 50 ms transport floor. Never let it extend
            # an exhausted batch, nor start another independent budget.
            result['_app_observations'] = {}
            if remaining >= .05:
                try:
                    result['_app_observations'] = compatibility_environment.probe_many(
                        serial, packages, timeout=min(compatibility_environment.PROBE_TIMEOUT, remaining))
                except Exception:
                    result['_app_error'] = 'read_error'
            else:
                result['_app_error'] = 'timeout'
        result['observation_started_at'] = observation_started_at
        return started, result

    def _finished(self, key: tuple[str, tuple[str, ...]], future: Future):
        with self._lock:
            if self._inflight.get(key) is future:
                del self._inflight[key]
            if future.cancelled() or future.exception() is not None:
                return
            started, result = future.result()
            if result['status'] in {'measured', 'partial'} and self._clock() - started < CACHE_SECONDS:
                self._cache[key] = (started, deepcopy(result))
                self._cache.move_to_end(key)
                while len(self._cache) > MAX_DEVICES:
                    self._cache.popitem(last=False)

    @staticmethod
    def _resolved(result: dict, started: float = 0) -> Future:
        future = Future()
        future.set_result((started, result))
        return future

    def _future(self, serial: str, deadline: float, force: bool, save, packages: tuple[str, ...] = ()) -> Future:
        key = (serial, packages)
        with self._lock:
            # Check presence/connection before accepting any cached observation.
            device = registry.get(serial)
            connected = device is not None and device.online
            if not connected:
                for cached_key in [candidate for candidate in self._cache if candidate[0] == serial]:
                    self._cache.pop(cached_key, None)
            cached = self._cache.get(key)
            if force or not connected or (cached and self._clock() - cached[0] >= CACHE_SECONDS):
                self._cache.pop(key, None)
                cached = None
            if not force and connected and cached:
                result = deepcopy(cached[1])
                result['cached'] = True
                self._cache.move_to_end(key)
                return self._resolved(result, cached[0])
            if key in self._inflight:
                return self._inflight[key]
            if device is None:
                return self._resolved(_error('not_found'))
            if len(self._inflight) >= MAX_DEVICES:
                return self._resolved(_error('busy'))
            future = self._pool.submit(self._observe, serial, deadline, save, packages)
            self._inflight[key] = future
            future.add_done_callback(lambda completed: self._finished(key, completed))
            return future

    def check(self, serials: list[str], *, force: bool = False, save, requirements: EnvironmentRequirements | None = None) -> dict:
        started = self._clock()
        deadline = started + BATCH_SECONDS
        packages = requirements.packages if requirements is not None else ()
        futures = {serial: self._future(serial, deadline, force, save, packages) for serial in dict.fromkeys(serials)}
        done, pending = wait(set(futures.values()), timeout=max(0, deadline - self._clock()))
        # Cancelling queued work prevents an expired preview from probing phones
        # later. Running subprocesses retain their own bounded transport timeout.
        for future in pending:
            future.cancel()
        devices = {}
        for serial, future in futures.items():
            if future not in done or future.cancelled():
                devices[serial] = _error('timeout')
                continue
            try:
                observed_at, item = future.result()
                devices[serial] = deepcopy(item)
                if item['status'] in {'measured', 'partial'}:
                    # Preserve observation age across cache hits and waiting for
                    # the rest of the batch; receipt time is not measurement time.
                    devices[serial]['age_ms'] = max(0, round((self._clock() - observed_at) * 1000))
            except Exception:
                devices[serial] = _error('read_error')
        evaluated_at = time.time()
        for item in devices.values():
            apps = item.pop('_app_observations', {})
            app_error = item.pop('_app_error', None) or (item.get('error') or {}).get('code')
            item['requirements_check'] = evaluate_requirements(
                requirements, item.get('report'), apps, now=evaluated_at,
                observation_age_ms=item.get('age_ms'), app_error=app_error)
        return {'checked_at': _now(), 'elapsed_ms': max(0, round((self._clock() - started) * 1000)),
                'devices': devices}
