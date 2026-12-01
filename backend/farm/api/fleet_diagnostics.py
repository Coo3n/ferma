"""Fleet diagnostics are opt-in and separate from task execution/preflight."""
from fastapi import APIRouter, HTTPException
from .. import config, diagnostic_resilience
from ..devices import registry
from ..fleet_diagnostics import FleetDiagnostics
from .device_diagnostics import diagnose

router = APIRouter(prefix='/api/diagnostics/fleet')
manager = FleetDiagnostics(registry.all, diagnose)


@router.get('')
def overview():
    return manager.overview()


@router.post('', status_code=202)
def start():
    return manager.start()


@router.get('/resilience')
def resilience_history():
    try:return diagnostic_resilience.history(config.DATA_DIR/'diagnostic-resilience.sqlite3')
    except diagnostic_resilience.ResilienceStorageError:
        raise HTTPException(503, 'История проверки устойчивости недоступна. Повторите позже.') from None


@router.post('/resilience')
def resilience_run():
    try:return diagnostic_resilience.run(config.DATA_DIR/'diagnostic-resilience.sqlite3')
    except diagnostic_resilience.ResilienceBusy:
        raise HTTPException(409, 'Проверка устойчивости уже выполняется. Обновите результаты через несколько секунд.') from None
    except diagnostic_resilience.ResilienceStorageError:
        raise HTTPException(503, 'Не удалось сохранить проверку устойчивости. Проверьте доступность хранилища и повторите.') from None


@router.get('/{job_id}')
def progress(job_id: str):
    return manager.get(job_id)


@router.post('/{job_id}/cancel')
def cancel(job_id: str):
    return manager.cancel(job_id)
