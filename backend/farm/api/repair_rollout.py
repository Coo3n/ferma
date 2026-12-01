"""Explicit staged repair flow; no endpoint submits or resumes jobs."""
from fastapi import APIRouter, Body, HTTPException

from .. import config, repair_rollout, repair_memory
from ..devices.runner import runner
from ..failure_clusters import _evidence
from ..failure_replay import _json, _read, _parse, MAX_XML, ReplayError, Unavailable
from ..ui import to_payload

router = APIRouter(prefix='/api/repair-rollouts')


def service():
    return repair_rollout.Rollouts(runner.get, config.ARTIFACTS_DIR)


def call(fn, *args):
    try:
        return fn(*args)
    except (repair_rollout.RolloutError, ReplayError) as e:
        raise HTTPException(e.status, str(e)) from None
    except (Unavailable, ValueError) as e:
        raise HTTPException(409, str(e)) from None
    except OSError:
        raise HTTPException(503, 'Не удалось сохранить или прочитать данные исправления. Обновите статус перед повтором.') from None


def demonstrations():
    from ..demonstrated_repair import Demonstrations
    return Demonstrations(runner.get, config.ARTIFACTS_DIR)


@router.get('/demonstrations/source/{job_id}')
def demonstration_source(job_id: str):
    return call(demonstrations().source, job_id)


@router.post('/demonstrations')
def demonstration_create(payload: dict = Body(...)):
    return call(demonstrations().create, payload)


@router.get('/demonstrations/{identity}')
def demonstration_get(identity: str):
    return call(demonstrations().get, identity)


@router.post('/demonstrations/{identity}/stage')
def demonstration_stage(identity: str):
    return call(demonstrations().stage, identity)


@router.post('/demonstrations/{identity}/launch')
def demonstration_launch(identity: str, payload: dict = Body(...)):
    return call(demonstrations().launch, identity, payload.get('replay_acknowledged', False))


@router.post('/demonstrations/{identity}/trial')
def demonstration_trial(identity: str, payload: dict = Body(...)):
    return call(demonstrations().verify_trial, identity, payload.get('job_id'))


@router.get('/demonstrations/{identity}/trial-options')
def demonstration_trials(identity: str):
    def load():
        c = demonstrations().get(identity)
        if not c.get('copy'): return {'jobs': []}
        return {'jobs': [{k: row.get(k) for k in ('id', 'status', 'created_at', 'device_name')}
            for row in runner.list_jobs(limit=500)
            if row.get('scenario_key') == c['copy']['key'] and row.get('serial') == c['source_serial']
            and row.get('created_at', 0) >= c['copy']['staged_at']][:20]}
    return call(load)


@router.get('/snapshot/{job_id}')
def snapshot(job_id: str):
    def load():
        s = service(); job = s._job(job_id)
        _evidence(job, s.root)
        directory = s.root / job_id
        size = _json(directory, 'failure_size.json', 4096)
        width, height = size.get('width'), size.get('height')
        if any(type(n) is not int or not 0 < n <= 16384 for n in (width, height)):
            raise Unavailable('Размер снимка неизвестен.')
        shot = directory / '99_failure.jpg'
        if shot.is_symlink() or not shot.is_file(): raise Unavailable('Снимок сбоя не сохранён.')
        nodes, _ = _parse(_read(directory, 'failure_hierarchy.xml', MAX_XML), width, height)
        return dict(width=width, height=height, nodes=to_payload(nodes),
                    screenshot=f'/api/jobs/{job_id}/artifacts/99_failure.jpg')
    return call(load)


@router.post('')
def create(payload: dict = Body(...)):
    return call(service().create, payload.get('representative'), payload.get('job_ids'), payload.get('selector'))


@router.get('/suggestions/{job_id}')
def memory_suggestions(job_id: str):
    return call(repair_memory.RepairMemory(service()).suggestions, job_id)


@router.post('/{identity}/reuse')
def reuse(identity: str, payload: dict = Body(...)):
    return call(repair_memory.RepairMemory(service()).reuse, identity,
                payload.get('representative'), payload.get('job_ids'))


@router.get('/{identity}')
def get(identity: str):
    return call(service().get, identity)


@router.post('/{identity}/probe')
def probe(identity: str, payload: dict = Body(...)):
    return call(service().probe, identity, payload.get('job_id'))


@router.post('/{identity}/stage')
def stage(identity: str):
    return call(service().stage, identity)


@router.post('/{identity}/trial')
def trial(identity: str, payload: dict = Body(...)):
    return call(service().verify_trial, identity, payload.get('job_id'))


@router.post('/{identity}/apply')
def apply(identity: str, payload: dict = Body(...)):
    return call(service().apply, identity, payload.get('job_ids'))


@router.post('/{identity}/cancel')
def cancel(identity: str):
    return call(service().cancel, identity)


@router.get('/{identity}/trial-options')
def trial_options(identity: str):
    def load():
        s = service(); c = s.get(identity)
        rep = s._job(c['representative'])
        if not c.get('copy'): return {'jobs': []}
        jobs = [row for row in runner.list_jobs(limit=500)
                if row.get('scenario_key') == c['copy']['key'] and row.get('serial') == rep.serial
                and row.get('created_at', 0) >= c['copy']['staged_at']]
        return {'jobs': [{k: j.get(k) for k in ('id', 'status', 'created_at', 'device_name')} for j in jobs[:20]]}
    return call(load)


@router.get('/{identity}/launch')
def launch(identity: str, group: bool = False):
    def load():
        s = service(); c = s.get(identity)
        if c['state'] == 'cancelled': raise repair_rollout.RolloutError('Кандидат отменён.')
        s._source(c); s._copy(c)
        rep = s._job(c['representative'])
        if group:
            if not c.get('receipt') or c['trial']['state'] != 'clean':
                raise repair_rollout.RolloutError('Сначала нужны чистая проба и явный выбор совместимых случаев.')
            rows = [r for r in c['cases'] if r['job_id'] in c['receipt']['job_ids']]
            for row in rows:
                if s._probe(c, row)['state'] != 'compatible':
                    raise repair_rollout.RolloutError('Совместимость устарела: ' + row['reason'])
            serials = c['receipt']['serials']
        else:
            row = next(r for r in c['cases'] if r['job_id'] == rep.id)
            if s._probe(c, row)['state'] != 'compatible': raise repair_rollout.RolloutError(row['reason'])
            serials = [rep.serial]
        return dict(scenario=c['copy']['key'], serials=serials, params=rep.params)
    return call(load)
