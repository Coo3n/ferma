"""Record-once workflow endpoints; all proof decisions stay server-side."""
from fastapi import APIRouter, Body, HTTPException
from .. import show_once as flow
from ..devices.runner import runner, QueueCapacityError
from ..recorder import save, steps
router = APIRouter(prefix='/api/show-once')


def _call(fn, *args):
    try:
        draft = fn(*args)
        return dict(draft, proof=flow.status(draft, runner))
    except QueueCapacityError as error:
        raise HTTPException(429, error.detail()) from None
    except save.SaveIOError as error:
        raise HTTPException(500, str(error)) from error
    except (flow.FlowError, save.SaveError, save.Conflict, steps.StepError) as error:
        raise HTTPException(409, str(error)) from error
    except OSError as error:
        raise HTTPException(500, 'Не удалось сохранить черновик на сервере. Повторите действие; запись в редакторе сохранена.') from error


@router.post('')
def create(payload: dict = Body(...)):
    return _call(flow.create, payload)


@router.get('/{identifier}')
def get(identifier: str):
    return _call(flow.load, identifier)


@router.put('/{identifier}')
def update(identifier: str, payload: dict = Body(...)):
    return _call(flow.update, identifier, payload, runner)


@router.post('/{identifier}/run')
def run(identifier: str):
    return _call(flow.run, identifier, runner)
