"""Bounded API for CSV task packages. No uploads or external device actions here."""
import json
import re
import sqlite3
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, JSONResponse
from ..package_insights import results_csv
from ..task_packages import get_service, PackageError
from ..devices.runner import QueueCapacityError
from ..package_series import SeriesRejected

router=APIRouter(prefix='/api/task-packages')


async def payload(request):
    raw=bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>7*1024*1024:
            raise HTTPException(413,'Запрос слишком большой: CSV до 1 МиБ.')
    try:
        data=json.loads(raw)
        if not isinstance(data,dict): raise ValueError()
        return data
    except (ValueError,UnicodeError):
        raise HTTPException(400,'Нужен JSON-объект.') from None


def call(method,*args):
    try:
        return getattr(get_service(),method)(*args)
    except SeriesRejected as exc:
        return JSONResponse(status_code=exc.status, content={'detail':str(exc), 'command_consumed':exc.command_consumed})
    except PackageError as exc:
        raise HTTPException(exc.status,str(exc)) from None
    except QueueCapacityError as exc:
        raise HTTPException(429,exc.detail()) from None
    except (ValueError,TypeError,KeyError):
        raise HTTPException(400,'Некорректные данные пакета. Проверьте таблицу заново.') from None
    except (OSError,sqlite3.Error):
        raise HTTPException(503,'Не удалось сохранить пакет. Повторите тот же запрос с прежним command_id.') from None


@router.get('')
def packages(): return call('list')


@router.post('/preview')
async def preview(request:Request): return call('preview',await payload(request))


@router.post('/plan')
async def plan(request:Request): return call('plan',await payload(request))


@router.post('')
async def accept(request:Request): return call('accept',await payload(request))


@router.get('/{package_id}')
def package(package_id:str): return call('get',package_id)


@router.get('/{package_id}/results.csv')
def package_results(package_id:str):
    detail = call('get', package_id)
    # Header uses a bounded identifier from the loaded package, never a CSV title.
    identifier = re.sub(r'[^A-Za-z0-9_-]', '_', detail['package_id'])[:64] or 'package'
    return Response(results_csv(detail), media_type='text/csv; charset=utf-8', headers={
        'Content-Disposition': f'attachment; filename="package-{identifier}-results.csv"',
        'Cache-Control': 'no-store',
    })


@router.post('/{package_id}/start')
async def start(package_id:str,request:Request): return call('command',package_id,'start',await payload(request))


@router.post('/{package_id}/retry-failed')
async def retry(package_id:str,request:Request): return call('command',package_id,'retry-failed',await payload(request))


@router.post('/{package_id}/cancel')
async def cancel(package_id:str,request:Request): return call('command',package_id,'cancel',await payload(request))


@router.post('/{package_id}/series-continue')
async def series_continue(package_id:str,request:Request): return call('series_continue',package_id,await payload(request))


@router.get('/{package_id}/series-commands/{command_id}')
def series_command(package_id:str,command_id:str): return call('series_command',package_id,command_id)


@router.post('/{package_id}/reconcile')
async def reconcile(package_id:str,request:Request): return call('reconcile',package_id,await payload(request))


@router.post('/{package_id}/prepare-remainder')
async def prepare_remainder(package_id:str,request:Request):
    return call('prepare_remainder',package_id,await payload(request))
