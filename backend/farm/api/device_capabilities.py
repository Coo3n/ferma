"""Read-only device observations plus bounded local diagnostic history."""
import sqlite3
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool, StringConstraints, field_validator

from .. import device_capabilities as report
from ..capability_history import history_store, HistoryError, PER_DEVICE, TOTAL
from ..devices import registry
from ..device_readiness import ReadinessChecker, MAX_DEVICES
from ..environment_requirements import EnvironmentRequirements
from ..readiness_receipts import receipt_store

router = APIRouter(prefix='/api/devices')
readiness_checker = ReadinessChecker()


class ReadinessRequest(BaseModel):
    serials: list[Annotated[str, StringConstraints(strict=True, min_length=1, max_length=256)]] = Field(min_length=1, max_length=MAX_DEVICES)
    force: StrictBool = False
    requirements: EnvironmentRequirements | None = None

    @field_validator('serials')
    @classmethod
    def explicit_serials(cls, values):
        if any(not value.strip() or any(ord(char) < 32 for char in value) for value in values):
            raise ValueError('Укажите непустые серийные номера устройств.')
        return values


@router.post('/readiness')
def device_readiness(body: ReadinessRequest):
    result = readiness_checker.check(body.serials, force=body.force, save=_save, requirements=body.requirements)
    result.update(requirements=body.requirements.model_dump(by_alias=True, exclude_none=True) if body.requirements else None,
                  requirements_revision=body.requirements.revision if body.requirements else None,
                  receipt_id=None, receipt_saved=False)
    try:
        result['receipt_id'] = receipt_store().save(result, body.requirements)
        result['receipt_saved'] = True
    except (OSError, sqlite3.Error, ValueError):
        result['receipt_error'] = 'storage_unavailable'
    return result


def _save(serial: str, snapshot: dict | None = None, *, error_code: str | None = None) -> dict:
    try:
        entry = history_store().append(serial, snapshot, error_code=error_code)
        return {'saved': True, 'report_id': entry['id'], 'previous_report_id': entry['previous_report_id'],
                'changes': entry['changes']}
    except HistoryError:
        # Reading the device remains useful even when the local disk is unavailable.
        return {'saved': False, 'error_code': 'storage_unavailable'}


@router.get('/{serial}/capabilities')
def capabilities(serial: str):
    device = registry.get(serial)
    if device is None:
        raise HTTPException(404, 'Телефон не найден.')
    if not device.online:
        _save(serial, error_code='offline')
        raise HTTPException(409, 'Телефон не в сети. Подключите его и повторите.')
    connection = getattr(device, '_connection_token', None)
    try:
        snapshot = report.collect(serial)
    except report.CapabilityError as exc:
        _save(serial, error_code='read_error')
        raise HTTPException(503, str(exc)) from None
    current = registry.get(serial)
    if current is None or not current.online or getattr(current, '_connection_token', None) != connection:
        raise HTTPException(409, 'Подключение изменилось во время проверки. Повторите проверку телефона.')
    snapshot['history'] = _save(serial, snapshot)
    return snapshot


@router.get('/{serial}/capabilities/history')
def capabilities_history(serial: str, limit: int = Query(default=20, ge=1, le=PER_DEVICE)):
    if registry.get(serial) is None:
        raise HTTPException(404, 'Телефон не найден.')
    try:
        items = history_store().list(serial, limit)
    except HistoryError as exc:
        raise HTTPException(503, str(exc)) from None
    return {'items': items, 'retention': {'per_device': PER_DEVICE, 'total': TOTAL}}
