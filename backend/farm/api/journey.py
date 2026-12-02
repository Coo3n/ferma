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
from pydantic import BaseModel, ConfigDict, Field, model_validator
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
CAPTURE_MAX_MS = 24 * 60 * 60 * 1000

class Event(Strict):
    event_id: str = Field(pattern=r'^[a-f0-9-]{36}$')
    kind: Literal['click', 'change', 'submitted', 'abandoned']
    job_id: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9_-]{1,128}$')
    elapsed_ms: float | None = Field(default=None, ge=0, le=CAPTURE_MAX_MS, allow_inf_nan=False, strict=True)
    anchor_rtt_ms: float | None = Field(default=None, ge=0, le=CAPTURE_MAX_MS, allow_inf_nan=False, strict=True)

    @model_validator(mode='after')
    def capture_pair(self):
        if (self.elapsed_ms is None) != (self.anchor_rtt_ms is None):
            raise ValueError('elapsed_ms и anchor_rtt_ms передаются вместе')
        if self.elapsed_ms is not None and self.kind not in ('click', 'change'):
            raise ValueError('Время фиксации разрешено только для действий')
        return self

@router.post('')
def start(body: Start):
    with _lock:
        load()
        if len(_rows) >= 200:
            raise HTTPException(409, 'Экспортируйте и очистите журнал замеров')
        key = str(uuid.uuid4())
        _rows[key] = dict(id=key, variant=body.variant, case=body.case, code_revision=code_revision(), synthetic=bool(os.environ.get("FARM_PREVIEW_PORT")), started_at=time.time(),
            actions=0, action_bounds=[], events=set(), jobs={}, abandoned=False, first_confirmed_seconds=None,
            first_confirmed_actions=None, first_confirmed_actions_min=None, first_confirmed_actions_max=None,
            capture_complete=False)
        save()
        return {'id': key}
def action_interval(row, body):
    received = max(0.0, time.time() - row['started_at'])
    if body.elapsed_ms is None:
        return [0.0, received]  # Legacy events have no trustworthy capture time.
    lower = max(0.0, (body.elapsed_ms - body.anchor_rtt_ms) / 1000)
    if lower > received:
        raise HTTPException(422, 'Время действия позже получения события')
    return [lower, min(body.elapsed_ms / 1000, received)]

def recount_actions(row):
    finish = row.get('first_confirmed_seconds')
    if finish is None:
        row.update(first_confirmed_actions=None, first_confirmed_actions_min=None, first_confirmed_actions_max=None)
        return
    bounds = list(row.get('action_bounds', []))
    # Schema 1 stored absolute server receipt times, not action capture times.
    bounds.extend([0.0, max(0.0, stamp - row['started_at'])] for stamp in row.get('action_times', []))
    minimum = sum(upper <= finish for lower, upper in bounds)
    maximum = sum(lower <= finish for lower, upper in bounds)
    # Older records without per-action timing can only widen the upper count.
    maximum += max(0, row['actions'] - len(bounds))
    row.update(first_confirmed_actions_min=minimum, first_confirmed_actions_max=maximum,
               first_confirmed_actions=minimum if minimum == maximum else None)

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
    # Late deliveries change the count even after confirmation or job pruning.
    recount_actions(row)
def public(row):
    refresh(row)
    return {**{k:v for k,v in row.items() if k not in ('events', 'action_times', 'action_bounds')},
            'capture_complete': bool(row.get('capture_complete'))}

def summarize(rows, variant):
    selected = [r for r in rows if r['variant'] == variant and r.get('synthetic') is False]
    jobs = [job for row in selected for job in row['jobs'].values()]
    confirmed_journeys = sum(any(job.get('confirmed') for job in row['jobs'].values()) for row in selected)
    interventions = sum(job.get('interventions', 0) for job in jobs)
    return dict(variant=variant, started_journeys=len(selected), submitted_jobs=len(jobs),
        confirmed_journeys=confirmed_journeys, unconfirmed_journeys=len(selected) - confirmed_journeys,
        complete_confirmed_journeys=sum(bool(row.get('capture_complete')) and
            any(job.get('confirmed') for job in row['jobs'].values()) for row in selected),
        confirmed_jobs=sum(bool(job.get('confirmed')) for job in jobs),
        failed_jobs=sum(job.get('status') == 'failed' for job in jobs),
        unknown_or_pending_jobs=sum(not job.get('terminal') for job in jobs),
        received_actions=sum(row['actions'] for row in selected),
        runner_interventions=interventions, interventions=interventions)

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
        if row.get('capture_complete'):
            raise HTTPException(409, 'Запись действий уже завершена')
        if len(row['events']) >= 2000:
            raise HTTPException(409, 'Лимит событий')
        if (body.kind == 'submitted') != (body.job_id is not None):
            raise HTTPException(422, 'job_id разрешён только для submitted')
        bounds = action_interval(row, body) if body.kind in ('click', 'change') else None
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
            row.setdefault('action_bounds', []).append(bounds)
        row['abandoned'] |= body.kind == 'abandoned' and row['first_confirmed_seconds'] is None
        row['events'].add(body.event_id)
        result = public(row)
        save()
        return result

@router.post('/{key}/complete')
def complete(key: str):
    """The browser claims its ordered event queue has drained after proof."""
    with _lock:
        load()
        row = _rows.get(key)
        if row is None:
            raise HTTPException(404, 'Замер не найден')
        refresh(row)
        if row['first_confirmed_seconds'] is None:
            raise HTTPException(409, 'Подтверждённый запуск ещё не завершён')
        row['capture_complete'] = True
        result = public(row)
        save()
        return result
@router.get('/export')
def export():
    with _lock:
        load()
        rows = [public(r) for r in _rows.values()]
        summary = [summarize(rows, variant) for variant in ('baseline', 'candidate')]
        by_case = [dict(case=case, **summarize([row for row in rows if row['case'] == case], variant))
            for case in ('screen-result', 'repeat-run', 'recover-run')
            for variant in ('baseline', 'candidate')]
        save()
        return {'schema':2, 'action_counts_scope':'received-events', 'scope':'screen-only', 'summary_scope':'real-device-only', 'storage':'local-bounded-json', 'rows':rows, 'summary':summary, 'by_case':by_case}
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
