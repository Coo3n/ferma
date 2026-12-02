"""Draft trials use ordinary durable receipts and private immutable files, never publish."""
import base64
import copy
from pathlib import Path

import pytest
from fastapi import HTTPException

from farm import config, execution
from farm.api import scenarios as api
from farm.devices.runner import QueueCapacityError, Runner
from test_run_commands import run


def command(**changes):
    recipe = {'meta': {'name': 'Draft'}, 'params': {},
              'steps': [{'kind': 'sleep', 'args': {'seconds': 1}}],
              'assets': {'sample.png': base64.b64encode(b'private fixture asset').decode()}, 'screen_width': 1080}
    return {'command_id': 'draft-test', 'draft_recipe': recipe, 'serials': ['A'], **changes}


def test_draft_does_not_publish_and_keeps_immutable_recipe_assets_and_line_map(run):
    files = {str(p): p.read_bytes() for p in config.SCENARIOS_DIR.rglob('*') if p.is_file()}
    payload = command()
    result = api.run_scenario(payload)
    job = run.get(result['jobs'][0]['id'])
    frozen = job._scenario
    payload['draft_recipe']['steps'][0]['args']['seconds'] = 999
    payload['draft_recipe']['assets']['sample.png'] = ''
    assert frozen.execution_recipe['steps'][0]['args']['seconds'] == 1
    assert frozen.execution_recipe['line_map']
    assert Path(frozen.path).with_name(Path(frozen.path).stem + '_assets').joinpath('sample.png').read_bytes() == b'private fixture asset'
    assert {str(p): p.read_bytes() for p in config.SCENARIOS_DIR.rglob('*') if p.is_file()} == files
    assert not Path(frozen.path).is_relative_to(config.SCENARIOS_DIR)


def test_duplicate_and_restart_recovery_do_not_prepare_or_enqueue_again(run, monkeypatch):
    payload = command()
    first = api.run_scenario(payload)
    monkeypatch.setattr(execution, 'freeze', lambda _: pytest.fail('replayed command prepared another lease'))
    assert api.run_scenario(payload)['jobs'][0]['id'] == first['jobs'][0]['id']
    monkeypatch.setattr(api, 'runner', Runner())
    assert api.run_command_status(payload['command_id'])['jobs'][0]['id'] == first['jobs'][0]['id']
    assert api.run_scenario(payload)['jobs'][0]['id'] == first['jobs'][0]['id']
    different = copy.deepcopy(payload);different['draft_recipe']['steps'][0]['args']['seconds'] = 2
    with pytest.raises(HTTPException) as error: api.run_scenario(different)
    assert error.value.status_code == 409


def test_dependency_is_frozen_and_explicit_step_range_is_preserved(run):
    payload = command(start_step=1, stop_step=2)
    payload['draft_recipe']['steps'].append({'kind': 'call', 'args': {'scenario': 'sample', 'params': {'text': 'accepted'}}})
    result = api.run_scenario(payload)
    job = run.get(result['jobs'][0]['id'])
    (config.SCENARIOS_DIR / 'sample.py').write_text('def run(ctx): raise RuntimeError("changed")')
    dependency = job._scenario.execution_scenarios.get('sample')
    assert 'ctx.log' in Path(dependency.path).read_text()
    assert (job.start_step, job.stop_step) == (1, 2)
    assert job._scenario.execution_origin == 'recorder_draft'


def test_receipt_write_failure_keeps_snapshot_and_does_not_repeat(run, monkeypatch):
    from farm.run_commands import RunCommands
    monkeypatch.setattr(RunCommands, 'accept', lambda *args: (_ for _ in ()).throw(OSError('disk full')))
    with pytest.raises(HTTPException) as error: api.run_scenario(command())
    assert error.value.status_code == 503
    path = Path(next(iter(run.jobs.values()))._scenario.path)
    assert path.exists()
    with pytest.raises(HTTPException) as retry: api.run_scenario(command())
    assert retry.value.detail['code'] == 'run_command_unknown'
    assert len(run.jobs) == 1 and path.exists()


def test_source_guard_policy_is_captured_without_publishing_or_reloading_source(run, monkeypatch):
    from farm import guards, scenarios
    disabled = {'sample'}
    monkeypatch.setattr(guards, 'scenarios_off', lambda: set(disabled))
    monkeypatch.setattr(scenarios, 'get', lambda _: pytest.fail('draft must not reload source scenario'))
    result = api.run_scenario(command(source_scenario='sample'))
    sc = run.get(result['jobs'][0]['id'])._scenario
    assert sc.execution_guards_enabled is False
    disabled.clear()
    assert sc.execution_guards_enabled is False
    new = api.run_scenario(command(command_id='new-draft'))
    assert run.get(new['jobs'][0]['id'])._scenario.execution_guards_enabled is True


@pytest.mark.parametrize('source', ['', '../sample', {}, 7])
def test_invalid_source_identity_is_rejected_without_jobs(run, source):
    with pytest.raises(HTTPException) as error: api.run_scenario(command(source_scenario=source))
    assert error.value.status_code == 400 and not run.jobs


def test_capacity_refusal_releases_frozen_assets_without_publication(run, monkeypatch):
    paths = []
    freeze = execution.freeze
    def observe(sc):
        frozen = freeze(sc);paths.append(Path(frozen.path).parent);return frozen
    monkeypatch.setattr(execution, 'freeze', observe)
    monkeypatch.setattr(run, 'submit', lambda *a, **k: (_ for _ in ()).throw(QueueCapacityError()))
    with pytest.raises(HTTPException) as error: api.run_scenario(command())
    assert error.value.status_code == 429
    assert paths and all(not p.exists() for p in paths)
    assert not run.jobs


def test_snapshot_owner_scan_uses_runner_lock_even_for_internal_submission(run):
    class GuardedJobs(dict):
        def values(self):
            assert run._lock._is_owned(), 'ownership iteration races concurrent job publication/pruning'
            return super().values()
    run.jobs = GuardedJobs()
    result = api._submit_run(command(batch='123abc'))
    assert result['ok'] and len(run.jobs) == 1


def test_interrupted_publication_keeps_accepted_job_assets_and_unknown_receipt(run, monkeypatch):
    submit = run.submit
    def interrupted(*args, **kwargs):
        submit(*args, **kwargs);raise RuntimeError('lost response')
    monkeypatch.setattr(run, 'submit', interrupted)
    with pytest.raises(HTTPException) as error: api.run_scenario(command())
    assert error.value.status_code == 503
    assert len(run.jobs) == 1
    assert Path(next(iter(run.jobs.values()))._scenario.path).exists()
    with pytest.raises(HTTPException) as retry: api.run_scenario(command())
    assert retry.value.detail['code'] == 'run_command_unknown'
    assert len(run.jobs) == 1


@pytest.mark.parametrize('change', [{'scenario': 'sample'}, {'serials': ['A','B']}, {'repeat': 2}, {'trial': True}, {'expected_revision':'a'*64}])
def test_draft_rejects_mixed_or_multiple_run_scope_before_enqueue(run, change):
    with pytest.raises(HTTPException) as error: api.run_scenario(command(**change))
    assert error.value.status_code == 400
    assert not run.jobs
