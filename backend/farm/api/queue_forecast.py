"""Queue observations only. No device probes, dispatch or writes."""
from copy import deepcopy
from pathlib import Path
from fastapi import APIRouter, HTTPException

from .. import accounts, execution, scenarios
from ..recorder import save

from ..queue_forecast import forecast
from ..devices import registry
from ..devices.runner import runner

router = APIRouter()
preview_router = APIRouter()


def _snapshot(selected=None):
    fields = ('id', 'serial', 'scenario_key', 'scenario_name', 'status', 'created_at',
              'started_at', 'finished_at', 'params', 'speed', 'step_shots', 'start_step',
              'stop_step', 'operator_actions', 'review_flags', 'account_bindings', 'step_total', 'timeline')
    # Avoid job.to_dict(): its held repair metadata reads unrelated recipe files.
    # No nested registry/runner locks and no ADB. This is a timestamped observation,
    # not a scheduling transaction; mismatching busy ids conservatively hide ETA.
    with runner._lock:
        jobs = []
        for job in runner.jobs.values():
            if selected is not None and job.serial not in selected:
                continue
            data = {key: deepcopy(getattr(job, key, None)) for key in fields}
            data['recorded'] = getattr(job._scenario, 'recorded', None)
            data['execution_revision'] = getattr(job._scenario, 'execution_revision', job._package_execution_revision)
            data['execution_bundle_revision'] = getattr(job._scenario, 'execution_bundle_revision', job._package_bundle_revision)
            jobs.append(data)
    devices = [{'serial': d.serial, 'name': d.name, 'state': d.state,
                'enabled': d.enabled and not getattr(d, 'lab_block_reason', ''),
                'rest': d.rest, 'busy_job': d.busy_job,
                'power_observation_error': getattr(d, 'power_observation_error', ''),
                'busy_action': d.busy_action} for d in registry.all() if selected is None or d.serial in selected]
    return jobs, devices


@router.get('/api/queue-forecast')
def queue_forecast():
    return forecast(*_snapshot())


@preview_router.post('/api/queue-forecast/preview')
def run_preview(payload: dict):
    """Match one ordinary run without putting parameters into a URL or logs."""
    serials, key, params = (payload.get(k) for k in ('serials', 'scenario', 'params'))
    if (not isinstance(serials, list) or not 1 <= len(serials) <= 200
            or any(not isinstance(s, str) or not s.strip() or len(s) > 256 for s in serials)
            or not isinstance(key, str) or not key or not isinstance(params, dict)):
        raise HTTPException(400, 'Выберите сценарий и от 1 до 200 телефонов.')
    serials = list(dict.fromkeys(serials))
    jobs, devices = _snapshot(set(serials))
    # A missing phone must never look idle.
    missing = set(serials).difference(d['serial'] for d in devices)
    devices.extend({'serial': serial, 'state': 'offline'} for serial in missing)
    candidates = {}
    if any(j['scenario_key'] == key and j['status'] == 'passed' for j in jobs):
        try:
            sc = scenarios.get(key)
            if not sc or sc.error:
                raise ValueError()
            resolved = scenarios.resolve_params(sc, params)
            # Same immutable identity as Runner.submit, without copying files,
            # importing dependencies or constructing a job.
            with save._lock:
                bundle = execution.bundle_info(sc, memo={})['revision']
                revision = save.execution_revision(Path(sc.path))
            bindings = accounts.snapshot_bindings(serials)
            candidates = {serial: dict(serial=serial, scenario_key=key,
                           execution_bundle_revision=bundle, execution_revision=revision,
                           speed=1.0, step_shots=False, params=resolved,
                           account_bindings=bindings[serial]) for serial in serials}
        except (OSError, ValueError, SyntaxError, RecursionError, KeyError):
            result = forecast(jobs, devices, preview={})
            result['incomplete'] = True
            return result
    return forecast(jobs, devices, preview=candidates)
