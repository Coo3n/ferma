"""Saved compatibility evidence only: opening this route never calls ADB."""
from fastapi import APIRouter, HTTPException

from .. import compatibility_matrix as matrix, execution, scenarios, device_run_evidence
from .. import run_attempt_ledger, run_repeatability
from ..capability_history import history_store, HistoryError
from ..devices import registry
from ..devices.runner import runner

router = APIRouter()


@router.get('/api/scenarios/{key}/compatibility')
def scenario_compatibility(key: str):
    scenario = scenarios.get(key)
    if scenario is None:
        raise HTTPException(404, 'Сценарий не найден.')
    if scenario.error:
        raise HTTPException(409, 'Сценарий содержит ошибку. Исправьте его перед сравнением.')
    try:
        revision = execution.bundle_info(scenario)['revision']
    except (OSError, ValueError, SyntaxError, RecursionError):
        raise HTTPException(409, 'Не удалось определить текущую версию сценария. Обновите сценарий и повторите.') from None
    devices = registry.all()
    try:
        profiles = matrix.read_profiles(history_store().path, [d.serial for d in devices])
    except HistoryError as exc:
        raise HTTPException(503, str(exc)) from None
    with runner._lock:
        jobs = [job.to_dict(with_log=True) for job in runner.jobs.values()
                if job.scenario_key == key and job.status in ('passed', 'failed', 'cancelled')]
    records, storage_status = device_run_evidence.load()
    result = matrix.build_matrix(scenario, revision, devices, jobs, profiles,
                                 durable_records=records, storage_status=storage_status)
    attempts = run_attempt_ledger.read(scenario_key=key, bundle_revision=revision)
    result['rows'] = run_repeatability.attach(result['rows'], key, revision, attempts)
    return result


# Deliberate user action only; GET and refresh/poll never measure devices.
import threading
from pydantic import BaseModel, Field
from .. import compatibility_environment as environment

_probe_gate = threading.Lock()


class EnvironmentRequest(BaseModel):
    package: str = Field(min_length=3, max_length=200)
    serials: list[str] = Field(min_length=1, max_length=8)


@router.post('/api/scenarios/{key}/compatibility/environment')
def measure_environment(key: str, body: EnvironmentRequest):
    if scenarios.get(key) is None:
        raise HTTPException(404, 'Сценарий не найден.')
    if not environment.valid_package(body.package):
        raise HTTPException(422, 'Укажите package приложения, например com.example.app.')
    selected = []
    for serial in dict.fromkeys(body.serials):
        device = registry.get(serial)
        if device is None:
            raise HTTPException(404, 'Устройство не найдено.')
        if not device.online:
            raise HTTPException(409, 'Подключите устройство перед замером.')
        if device.busy_job or device.busy_action:
            raise HTTPException(409, 'Дождитесь окончания работы устройства перед замером.')
        selected.append(device)
    if not _probe_gate.acquire(blocking=False):
        raise HTTPException(409, 'Замер уже выполняется. Дождитесь результата.')
    try:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(lambda d: {'serial': d.serial, 'package': body.package,
                'environment': environment.probe(d.serial, body.package)}, selected))
        return {'observations': results, 'scope': 'current_observation_only'}
    finally:
        _probe_gate.release()
