"""Fleet diagnostics are opt-in and separate from task execution/preflight."""
import sqlite3
from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool
from .. import check_alerts
from .. import config, diagnostic_resilience
from ..devices import registry
from ..fleet_diagnostics import FleetDiagnostics
from .device_diagnostics import diagnose

router = APIRouter(prefix='/api/diagnostics')
manager = FleetDiagnostics(registry.all, diagnose)


@router.get('/fleet')
def overview():
    return manager.overview()


@router.post('/fleet', status_code=202)
def start():
    return manager.start()


@router.get('/fleet/resilience')
def resilience_history():
    try:return diagnostic_resilience.history(config.DATA_DIR/'diagnostic-resilience.sqlite3')
    except diagnostic_resilience.ResilienceStorageError:
        raise HTTPException(503, 'История проверки устойчивости недоступна. Повторите позже.') from None


@router.post('/fleet/resilience')
def resilience_run():
    try:return diagnostic_resilience.run(config.DATA_DIR/'diagnostic-resilience.sqlite3')
    except diagnostic_resilience.ResilienceBusy:
        raise HTTPException(409, 'Проверка устойчивости уже выполняется. Обновите результаты через несколько секунд.') from None
    except diagnostic_resilience.ResilienceStorageError:
        raise HTTPException(503, 'Не удалось сохранить проверку устойчивости. Проверьте доступность хранилища и повторите.') from None


@router.get('/fleet/{job_id}')
def progress(job_id: str):
    return manager.get(job_id)


@router.post('/fleet/{job_id}/cancel')
def cancel(job_id: str):
    return manager.cancel(job_id)


@router.get('/check-alerts')
def alerts(response: Response):
    response.headers['Cache-Control'] = 'no-store'
    try:
        return check_alerts.overview()
    except (sqlite3.Error, OSError):
        raise HTTPException(503, 'Сводка проверок недоступна. Повторите позже.') from None


@router.post('/check-alerts/qa')
async def accept_qa(request: Request):
    if request.headers.get('content-type', '').split(';')[0].strip().lower() != 'application/json':
        raise HTTPException(415, check_alerts.BAD_INPUT)
    if request.query_params:
        raise HTTPException(400, check_alerts.BAD_INPUT)
    data = bytearray()
    async for chunk in request.stream():
        if len(data)+len(chunk) > check_alerts.MAX_INPUT:
            raise HTTPException(413, check_alerts.BAD_INPUT)
        data.extend(chunk)
    try:
        payload = check_alerts.parse_payload(data)
        return await run_in_threadpool(check_alerts.submit, **payload)
    except ValueError:
        raise HTTPException(400, check_alerts.BAD_INPUT) from None
    except check_alerts.UnknownPhone:
        raise HTTPException(404, 'Телефон не найден в ферме.') from None
    except check_alerts.LimitReached:
        raise HTTPException(429, 'Слишком много изменений статуса. Повторите через минуту.',
                            headers={'Retry-After': '60'}) from None
    except (sqlite3.Error, OSError):
        raise HTTPException(503, 'Журнал QA недоступен. Повторите позже.') from None
