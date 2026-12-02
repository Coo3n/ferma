"""Queue observations only. No device probes, dispatch or writes."""
from copy import deepcopy
from fastapi import APIRouter

from ..queue_forecast import forecast
from ..devices import registry
from ..devices.runner import runner

router = APIRouter()


@router.get('/api/queue-forecast')
def queue_forecast():
    fields = ('id', 'serial', 'scenario_key', 'scenario_name', 'status', 'created_at',
              'started_at', 'finished_at', 'params', 'speed', 'step_shots', 'start_step',
              'stop_step', 'operator_actions', 'review_flags', 'account_bindings', 'step_total', 'timeline')
    # Avoid job.to_dict(): its held repair metadata reads unrelated recipe files.
    # No nested registry/runner locks and no ADB. This is a timestamped observation,
    # not a scheduling transaction; mismatching busy ids conservatively hide ETA.
    with runner._lock:
        jobs = []
        for job in runner.jobs.values():
            data = {key: deepcopy(getattr(job, key, None)) for key in fields}
            data['recorded'] = getattr(job._scenario, 'recorded', None)
            data['execution_revision'] = getattr(job._scenario, 'execution_revision', job._package_execution_revision)
            data['execution_bundle_revision'] = getattr(job._scenario, 'execution_bundle_revision', job._package_bundle_revision)
            jobs.append(data)
    devices = [{'serial': d.serial, 'name': d.name, 'state': d.state,
                'enabled': d.enabled, 'rest': d.rest, 'busy_job': d.busy_job,
                'power_observation_error': getattr(d, 'power_observation_error', ''),
                'busy_action': d.busy_action} for d in registry.all()]
    return forecast(jobs, devices)
