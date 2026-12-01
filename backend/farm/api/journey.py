"""Explicit local benchmark; bounded persistent metadata, no user content."""
import time
import uuid
import threading
import json
import os
import subprocess
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from ..devices.runner import runner
from .. import expected_outcome, config
def code_revision():
    try:
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'],
            cwd=Path(__file__).resolve().parents[3], timeout=2, stderr=subprocess.DEVNULL).decode().strip()
    except (OSError, subprocess.SubprocessError, RuntimeError):
        return 'unknown'

router = APIRouter(prefix='/api/journey')
_lock = threading.RLock()
_rows = {}
_loaded_path = None

def load():
    global _rows, _loaded_path
    path = Path(config.DATA_DIR) / 'journey_measurements.json'
    if _loaded_path == path:
        return
    _rows = {}
    if path.exists():
        if path.stat().st_size > 4 * 1024 * 1024:
            raise HTTPException(503, 'Журнал замеров повреждён')
        try:
            data = json.loads(path.read_text())
            if not isinstance(data, list) or len(data) > 200:
                raise ValueError()
            for row in data:
                row['events'] = set(row['events'])
                _rows[row['id']] = row
        except (ValueError, KeyError, TypeError):
            _loaded_path = None
            raise HTTPException(503, 'Журнал замеров повреждён')
    _loaded_path = path

def save():
    path = Path(config.DATA_DIR) / 'journey_measurements.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps([{**r, 'events':sorted(r['events'])} for r in _rows.values()])
    if len(payload.encode()) > 4 * 1024 * 1024:
        raise HTTPException(409, 'Журнал замеров заполнен')
    temporary = path.with_suffix('.tmp')
    temporary.write_text(payload)
    os.replace(temporary, path)

class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')
class Start(Strict):
    variant: Literal['baseline', 'candidate']
    case: Literal['screen-result', 'repeat-run', 'recover-run']
class Event(Strict):
    event_id: str = Field(pattern=r'^[a-f0-9-]{36}$')
    kind: Literal['click', 'change', 'submitted', 'abandoned']
    job_id: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9_-]{1,128}$')
@router.post('')
def start(body: Start):
    with _lock:
        load()
        if len(_rows) >= 200:
            raise HTTPException(409, 'Экспортируйте и очистите журнал замеров')
        key = str(uuid.uuid4())
        _rows[key] = dict(id=key, variant=body.variant, case=body.case, code_revision=code_revision(), synthetic=bool(os.environ.get("FARM_PREVIEW_PORT")), started_at=time.time(),
            actions=0, action_times=[], events=set(), jobs={}, abandoned=False, first_confirmed_seconds=None,
            first_confirmed_actions=None)
        save()
        return {'id': key}
def refresh(row):
    with runner._lock:
        for key, evidence in row['jobs'].items():
            job = runner.get(key)
            # The runner publishes status and finished_at before final timeline
            # evidence. Re-read bounded live jobs instead of freezing a partial
            # terminal snapshot; retain the last evidence if a job was pruned.
            if job is None:
                continue
            terminal = job.status in ('passed', 'failed', 'cancelled') and job.finished_at is not None
            resume = bool(getattr(job, '_resume_source', None))
            coverage = 'suffix' if resume and getattr(job, '_resume_attempt', None) else 'full'
            resume_confirmed = (resume and getattr(job, '_resume_result', None) == 'confirmed'
                                and job.status == 'passed' and job.finished_at is not None)
            confirmed = terminal and coverage == 'full' and (
                resume_confirmed or (not resume and expected_outcome.for_job(job).get('state') == 'confirmed'))
            evidence.update(terminal=terminal, status=job.status if terminal else 'pending',
                confirmed=confirmed, coverage=coverage, suffix_confirmed=resume_confirmed and coverage == 'suffix', interventions=len(job.operator_actions), error=bool(job.error))
            if confirmed and (row['first_confirmed_seconds'] is None or
                    job.finished_at-row['started_at'] < row['first_confirmed_seconds']):
                row['first_confirmed_seconds'] = max(0, job.finished_at-row['started_at'])
                row['first_confirmed_actions'] = sum(t <= job.finished_at for t in row.get('action_times', []))
def public(row):
    refresh(row)
    return {k:v for k,v in row.items() if k not in ('events', 'action_times')}
@router.post('/{key}/events')
def event(key: str, body: Event):
    with _lock:
        load()
        row = _rows.get(key)
        if row is None:
            raise HTTPException(404, 'Замер не найден')
        refresh(row)
        if body.event_id in row['events']:
            return public(row)
        if len(row['events']) >= 2000:
            raise HTTPException(409, 'Лимит событий')
        if (body.kind == 'submitted') != (body.job_id is not None):
            raise HTTPException(422, 'job_id разрешён только для submitted')
        if body.job_id:
            with runner._lock:
                job = runner.get(body.job_id)
                if job is None or job.created_at < row['started_at']:
                    raise HTTPException(422, 'Запуск вне периода замера')
            if len(row['jobs']) >= 100 and body.job_id not in row['jobs']:
                raise HTTPException(409, 'Лимит запусков')
            row['jobs'].setdefault(body.job_id, {})
        if body.kind in ('click', 'change'):
            row['actions'] += 1
            row.setdefault('action_times', []).append(time.time())
        row['abandoned'] |= body.kind == 'abandoned' and row['first_confirmed_seconds'] is None
        row['events'].add(body.event_id)
        result = public(row)
        save()
        return result
@router.get('/export')
def export():
    with _lock:
        load()
        rows = [public(r) for r in _rows.values()]
        summary = []
        for variant in ('baseline', 'candidate'):
            selected = [r for r in rows if r['variant'] == variant and r.get('synthetic') is False]
            jobs = [j for r in selected for j in r['jobs'].values()]
            summary.append(dict(variant=variant, started_journeys=len(selected), submitted_jobs=len(jobs),
                confirmed_jobs=sum(bool(j.get('confirmed')) for j in jobs),
                failed_jobs=sum(j.get('status') == 'failed' for j in jobs),
                unknown_or_pending_jobs=sum(not j.get('terminal') for j in jobs),
                interventions=sum(j.get('interventions', 0) for j in jobs)))
        save()
        return {'schema':1, 'scope':'screen-only', 'summary_scope':'real-device-only', 'storage':'local-bounded-json', 'rows':rows, 'summary':summary}
@router.delete('')
def clear():
    with _lock:
        load()
        _rows.clear()
        save()
    return {'ok': True}

@router.get('/{key}')
def current(key: str):
    with _lock:
        load()
        if key not in _rows:
            raise HTTPException(404, 'Замер не найден')
        result = public(_rows[key])
        save()
        return result
