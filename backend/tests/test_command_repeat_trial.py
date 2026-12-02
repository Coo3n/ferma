"""A trial of a repeated command executes the accepted loop, not its neighbours."""
import pytest

from farm import stepflow
from farm.api import scenarios as api
from farm.context import DeviceContext
from farm.devices.runner import verified_line_map
from test_run_commands import run


@pytest.mark.parametrize('count', [4, 100])
def test_frozen_single_command_trial_keeps_all_repetitions(run, count):
    result = api.run_scenario({
        'command_id': 'repeat-trial', 'serials': ['A'], 'start_step': 1, 'stop_step': 3,
        'draft_recipe': {
            'meta': {'name': 'Repeated command', 'watch_popups': False, 'human': False},
            'params': {}, 'steps': [
                {'kind': 'type', 'args': {'value': 'before'}},
                {'kind': 'loop', 'args': {'span': 1, 'times': count}},
                {'kind': 'tap', 'args': {'x': .2, 'y': .3}},
                {'kind': 'type', 'args': {'value': 'after'}},
            ],
        },
    })
    job = run.get(result['jobs'][0]['id'])
    frozen = job._scenario
    module = stepflow.module_from_step(frozen, verified_line_map(frozen),
                                      job.start_step, job.stop_step)

    class Phone:
        loop = DeviceContext.loop
        LOOP_LOG_EVERY = 10
        params = {}
        def __init__(self): self.taps = []
        def check_cancel(self): pass
        def log(self, message): pass
        def tap(self, *args, **kwargs): self.taps.append((args, kwargs))
        def type(self, *args, **kwargs): pytest.fail('Neighbour executed outside trial range')

    phone = Phone()
    module.run(phone)
    assert len(phone.taps) == count
