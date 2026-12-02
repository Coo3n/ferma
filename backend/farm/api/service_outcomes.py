"""Import explicit decisions from tests of an owned service; no device actions."""
from fastapi import APIRouter, HTTPException

from .. import device_diagnostics, service_outcomes
from ..capability_history import HistoryError
from ..devices import registry
from ..service_outcomes import OutcomeBatch, OutcomeError


router = APIRouter(prefix='/api/devices')


def _known(serial: str):
    if registry.get(serial) is None:
        raise HTTPException(404, 'Телефон не найден.')


@router.post('/{serial}/diagnostics/service-outcomes')
def import_decisions(serial: str, body: OutcomeBatch):
    _known(serial)
    try:
        return service_outcomes.outcome_store().add(serial, body.events)
    except OutcomeError as exc:
        raise HTTPException(503, str(exc)) from None


@router.get('/{serial}/diagnostics/service-outcomes')
def report(serial: str):
    _known(serial)
    try:
        events = service_outcomes.outcome_store().list(serial)
        snapshots = device_diagnostics.history_store().list(serial, 100)
    except (OutcomeError, HistoryError):
        raise HTTPException(503, 'Локальная история исходов или диагностики недоступна.') from None
    return service_outcomes.correlate(events, snapshots)
