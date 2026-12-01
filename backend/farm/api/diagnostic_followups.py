"""Explicit read-only device rechecks with durable, server-owned history."""
import sqlite3
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from ..diagnostic_followups import FollowupError, get_service

router = APIRouter(prefix='/api/diagnostic-followups')
Identifier = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=256, pattern=r'^[^\x00-\x1f]+$')]


class Source(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    serial: Identifier
    receipt_id: Identifier | None = None
    package_id: Identifier | None = None
    command_id: Identifier | None = None

    @model_validator(mode='after')
    def one_source(self):
        fields = self.model_fields_set
        if fields not in ({'receipt_id','serial'},{'package_id','command_id','serial'}) or any(value is None or not value.strip() for value in self.model_dump(include=fields).values()):
            raise ValueError('Укажите ровно один источник проверки и телефон.')
        return self


class Recheck(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=64, pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]*$')]


def call(method, *args):
    try:
        return getattr(get_service(),method)(*args)
    except FollowupError as exc:
        raise HTTPException(exc.status,str(exc)) from None
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        raise HTTPException(503,'Сохранение проверки не подтверждено. Получите карточку заново; перепроверка автоматически не повторяется.') from None


@router.post('')
def create(body: Source):
    return call('create',body.model_dump(exclude_none=True))


@router.get('')
def list_cards():
    return call('list')


@router.get('/{card_id}')
def get_card(card_id: str):
    return call('get',card_id)


@router.post('/{card_id}/recheck')
def recheck(card_id: str, body: Recheck):
    return call('recheck',card_id,body.request_id)
