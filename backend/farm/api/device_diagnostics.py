"""Explicit, bounded diagnostics; independent of task launch preflight."""
from threading import BoundedSemaphore
from fastapi import APIRouter, HTTPException, Query
from .. import device_diagnostics as service
from ..device_capabilities import CapabilityError
from ..capability_history import HistoryError
from ..devices import registry

router=APIRouter(prefix='/api/devices')
_slots=BoundedSemaphore(2)


def _save_error(serial, code):
    try: service.history_store().append(serial,error_code=code)
    except HistoryError: pass


@router.get('/{serial}/diagnostics')
def diagnose(serial: str):
    device=registry.get(serial)
    if device is None: raise HTTPException(404,'Телефон не найден.')
    if not device.online:
        _save_error(serial,'offline')
        raise HTTPException(409,'Телефон не в сети. История предыдущих проверок доступна отдельно.')
    if not _slots.acquire(blocking=False):
        raise HTTPException(429,'Сейчас выполняются другие проверки. Повторите через несколько секунд.',headers={'Retry-After':'2'})
    try:
        try: report=service.collect(serial)
        except CapabilityError:
            _save_error(serial,'read_error')
            raise HTTPException(503,'Не удалось прочитать данные телефона. Проверьте подключение и повторите.') from None
        try:
            entry=service.history_store().append(serial,report)
            report['history']={'saved':True,'report_id':entry['id'],'previous_report_id':entry['previous_report_id'],'changes':entry['changes']}
        except HistoryError:
            report['history']={'saved':False,'error_code':'storage_unavailable'}
        return report
    finally: _slots.release()


@router.get('/{serial}/diagnostics/history')
def history(serial: str,limit: int=Query(default=20,ge=1,le=100)):
    if registry.get(serial) is None: raise HTTPException(404,'Телефон не найден.')
    try: return {'items':service.history_store().list(serial,limit)}
    except HistoryError:
        raise HTTPException(503,'История недоступна. Повторите загрузку позже.') from None


@router.post('/{serial}/diagnostics/lab/{action}')
def lab_action(serial: str, action: str):
    from .. import diagnostic_lab as lab
    from ..adb import AdbError
    actions={'install':lab.install,'open':lab.open_app,'report':lab.read_report}
    if action not in actions: raise HTTPException(404,'Действие не найдено.')
    device=registry.get(serial)
    if device is None: raise HTTPException(404,'Телефон не найден.')
    if not device.online: raise HTTPException(409,'Телефон не в сети.')
    if not _slots.acquire(blocking=False): raise HTTPException(429,'Уже выполняются другие проверки. Повторите позже.')
    try:
        try: return actions[action](serial)
        except ValueError as exc: raise HTTPException(409,str(exc)) from None
        except (AdbError,OSError):
            raise HTTPException(503,'Действие Device Lab не выполнено. Проверьте подключение, установку и сохранение отчёта на телефоне.') from None
    finally: _slots.release()


@router.get('/{serial}/diagnostics/verification')
def verification_latest(serial: str):
    from .. import verification_service as verification
    from ..verification_sessions import SessionError
    if registry.get(serial) is None:raise HTTPException(404,'Телефон не найден.')
    try:return verification.latest(serial)
    except SessionError as exc:raise HTTPException(503,str(exc)) from None


@router.post('/{serial}/diagnostics/verification/start')
def verification_start(serial: str):
    from .. import verification_service as verification
    from ..verification_sessions import SessionError
    from ..devices.registry import DeviceUnavailable
    if registry.get(serial) is None:raise HTTPException(404,'Телефон не найден.')
    if not _slots.acquire(False):raise HTTPException(429,'Сейчас выполняются другие проверки.')
    try:
        try:
            with registry.idle_action(serial):return verification.start(serial)
        except (SessionError,DeviceUnavailable) as exc:raise HTTPException(409,str(exc)) from None
    finally:_slots.release()


@router.post('/{serial}/diagnostics/verification/{session_id}/finish')
def verification_finish(serial: str,session_id: str):
    from .. import verification_service as verification
    from ..verification_sessions import SessionError
    device=registry.get(serial)
    if device is None:raise HTTPException(404,'Телефон не найден.')
    if not device.online:raise HTTPException(409,'Телефон не в сети.')
    if not _slots.acquire(False):raise HTTPException(429,'Сейчас выполняются другие проверки.')
    try:
        try:return verification.finish(serial,session_id)
        except SessionError as exc:raise HTTPException(409,str(exc)) from None
    finally:_slots.release()
