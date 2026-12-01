"""Bounded streaming uploads; farm authentication is enforced by app middleware."""
import sqlite3
from fastapi import APIRouter, HTTPException, Request
from ..task_assets import AssetError, MAX_FILE
from ..task_packages import get_service

router = APIRouter(prefix='/api/task-assets')


@router.get('')
def assets():
    try: return get_service().assets.list()
    except (OSError, sqlite3.Error, AssetError):
        raise HTTPException(503, 'Библиотека файлов недоступна.') from None


@router.post('')
async def upload(request: Request, name: str):
    item = None
    try:
        length = request.headers.get('content-length')
        if length is not None and (not length.isdecimal() or int(length) > MAX_FILE):
            raise AssetError('Файл превышает лимит 128 МиБ или имеет неверный размер.', 413)
        item = get_service().assets.begin(name)
        async for chunk in request.stream(): item.write(chunk)
        return item.finish()
    except AssetError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    except (OSError, sqlite3.Error):
        raise HTTPException(503, 'Не удалось сохранить файл. Проверьте библиотеку перед повторной загрузкой.') from None
    finally:
        if item is not None: item.close()
