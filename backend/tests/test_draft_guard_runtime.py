"""Draft policy affects guard dispatch only, not job/operation provenance."""
from types import SimpleNamespace

import pytest

from farm import context as C
from farm.devices import runner as R
from farm.recorder import trial
from test_expected_outcome import accepted


@pytest.mark.parametrize('draft', [False, True])
def test_serialized_held_draft_does_not_offer_saved_file_repair(draft):
    frozen = SimpleNamespace(recorded=False, execution_origin='recorder_draft' if draft else '',
        execution_recipe={'steps': [{'kind': 'click', 'selector': {'args': 'text="Next"'}, 'texts': ['Next']}]})
    job = R.Job('held-job', 'scenario', 'Scenario', 'fake', 'Phone', {},
                status=R.HELD, _scenario=frozen)
    job.step_index = 0
    result = job.to_dict()
    assert result['repairable'] is (not draft)
    assert result.get('scenario_available') is (False if draft else None)


@pytest.mark.parametrize('enabled', [False, True])
def test_accepted_draft_guard_policy_survives_later_toggle_and_keeps_identity(accepted, monkeypatch, enabled):
    off = set() if enabled else {'saved_source'}
    monkeypatch.setattr(C.guards, 'scenarios_off', lambda: off)
    frozen = trial.freeze_draft({'meta': {'name': 'Draft', 'watch_popups': False, 'human': False},
        'params': {}, 'steps': [{'kind': 'unlock', 'args': {}}]}, source_scenario='saved_source')
    job = R.Job('draft-guard', frozen.key, 'Draft', 'fake', 'Phone', {}, _scenario=frozen)
    assert frozen.execution_guards_enabled is enabled
    # Acceptance owns the toggle even after source or draft policies change.
    off.clear()
    if enabled:
        off.update({'saved_source', frozen.key})
    calls = []
    def action(ctx):
        assert ctx.scenario_key == job.scenario_key and ctx.scenario_key != 'saved_source'
        assert ctx._guards_enabled_override is enabled
        ctx._guards = SimpleNamespace(try_all=lambda actual: calls.append(actual.scenario_key) or ['rule'])
        assert ctx._rescue() is enabled
    monkeypatch.setattr(C.DeviceContext, 'unlock', action)
    monkeypatch.setattr(R, '_app_version', lambda _: '')
    try:
        R._execute(job)
        assert job.status == R.PASSED, job.error
        assert calls == ([job.scenario_key] if enabled else [])
    finally:
        trial.release(frozen)


def test_ordinary_context_retains_live_scenario_off_policy(monkeypatch):
    ctx = C.DeviceContext('fake', scenario_key='saved', logger=lambda _: None)
    calls, off = [], {'saved'}
    monkeypatch.setattr(C.guards, 'scenarios_off', lambda: off)
    ctx._guards = SimpleNamespace(try_all=lambda _: calls.append(1) or ['rule'])
    assert ctx._rescue() is False and calls == []
    off.clear()
    assert ctx._rescue() is True and calls == [1]
