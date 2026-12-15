"""Read-only rehearsal of frozen targets on retained Android XML states."""
from itertools import islice

from fastapi import APIRouter, HTTPException, Response

from .. import config, failure_replay
from ..devices.runner import runner

router = APIRouter(prefix='/api/jobs')


@router.get('/{job_id}/rehearsal')
def rehearsal(job_id: str, response: Response, offset: int | None = None):
    response.headers['Cache-Control'] = 'no-store'
    try:
        failure_replay.validate_id(job_id)
        job = runner.get(job_id)
        if job is None:
            raise HTTPException(404, 'Запуск больше не доступен в журнале.')
        with runner._lock:
            recent = [runner.jobs[jid] for jid in islice(reversed(runner.order), 200)
                      if jid in runner.jobs]
        return failure_replay.rehearse(job, recent, config.ARTIFACTS_DIR, offset)
    except failure_replay.ReplayError as exc:
        raise HTTPException(exc.status, str(exc)) from None
