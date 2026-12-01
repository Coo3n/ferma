"""Repair candidates must never turn a locator match into an execution proof."""
import copy
import json
import time

import pytest

from farm import config, execution, scenarios
from farm.devices.runner import Job
from farm.recorder import save, steps


@pytest.fixture
def env(tmp_path, monkeypatch):
    from farm import repair_rollout as R
    source = tmp_path / 'scenarios'
    source.mkdir()
    monkeypatch.setattr(config, 'SCENARIOS_DIR', source)
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path / 'data')
    root = tmp_path / 'artifacts'
    root.mkdir()
    item = steps.normalize_step({'kind': 'click', 'selector': {'call': 'click', 'args': 'text="Old"'}})
    path = save.save('demo', {'name': 'Demo', 'description': '', 'watch_popups': False}, {}, [item])
    sc = execution.freeze(scenarios._load_file(path))
    xml = '<hierarchy><node text="New" package="com.demo" bounds="[0,0][100,100]" visible-to-user="true" enabled="true" clickable="true"/></hierarchy>'
    jobs = {}
    for n in (1, 2, 3):
        j = Job(f'{n:012x}', 'demo', 'Demo', f'device{n}', f'Phone {n}', {}, _scenario=sc)
        j.status = 'failed'; j.error = 'StepFailed: цель не найдена ни одним слоем'
        directory = root / j.id; directory.mkdir()
        (directory / 'report.json').write_text(json.dumps({'job': j.id, 'status': j.status, 'error': j.error,
            'execution_revision': sc.execution_revision, 'execution_bundle_revision': sc.execution_bundle_revision,
            'steps': [{'i': 0, 'status': 'failed'}], 'app_version': {'package': 'com.demo', 'name': '1', 'code': 1}}))
        (directory / 'failure_size.json').write_text('{"width":100,"height":100}')
        (directory / 'failure_hierarchy.xml').write_text(xml)
        jobs[j.id] = j
    live = {j.serial: {'xml': xml, 'width': 100, 'height': 100, 'package': 'com.demo',
                       'version': {'name': '1', 'code': 1}, 'observed_at': time.time()} for j in jobs.values()}
    service = R.Rollouts(jobs.get, root, lambda serial: copy.deepcopy(live[serial]))
    return R, service, jobs, live


def candidate(env):
    _, service, jobs, _ = env
    return service.create(list(jobs)[0], list(jobs), {'text': 'New', 'packageName': 'com.demo'})


def stage(env):
    _, service, _, _ = env
    c = candidate(env)
    service.probe(c['id'], c['representative'])
    return service.stage(c['id'])


def clean_trial(env, c, **changes):
    _, service, jobs, _ = env
    sc = execution.freeze(scenarios.get(c['copy']['key']))
    j = Job('abcd12345678', sc.key, sc.name, 'device1', 'Phone 1', {}, _scenario=sc)
    j.status = 'passed'; j.finished_at = time.time(); j.started_at = time.time(); j.step_total = 1
    j.timeline = [{'i': 0, 'status': 'ok', 'degraded': False}]
    for key, value in changes.items(): setattr(j, key, value)
    jobs[j.id] = j
    directory = service.root / j.id; directory.mkdir()
    (directory / 'report.json').write_text(json.dumps({'job':j.id, 'serial':j.serial, 'status':j.status,
        'execution_revision':sc.execution_revision, 'execution_bundle_revision':sc.execution_bundle_revision,
        'app_version':{'package':'com.demo','name':'1','code':1}}))
    return j


def test_candidate_and_locator_probe_are_not_success_or_permission_to_repeat(env):
    R, service, jobs, _ = env
    before = [j._scenario.execution_revision for j in jobs.values()]
    c = candidate(env)
    assert all(row['state'] == 'unknown' for row in c['cases'])
    c = service.probe(c['id'], c['representative'])
    assert c['cases'][0]['state'] == 'compatible'
    assert c['trial']['state'] == 'unverified'
    with pytest.raises(R.RolloutError): service.apply(c['id'], [c['representative']])
    assert [j._scenario.execution_revision for j in jobs.values()] == before
    assert len(jobs) == 3


@pytest.mark.parametrize('change,want', [('package', 'rejected'), ('version', 'rejected'), ('ambiguous', 'rejected'), ('stale', 'unknown'), ('missing', 'unknown')])
def test_fresh_context_and_unique_target_are_required(env, change, want):
    _, service, _, live = env
    c = candidate(env)
    if change == 'package': live['device1']['package'] = 'other.app'
    if change == 'version': live['device1']['version']['code'] = 2
    if change == 'ambiguous': live['device1']['xml'] = live['device1']['xml'].replace('</hierarchy>', '<node text="New" package="com.demo" bounds="[0,0][50,50]" enabled="true" visible-to-user="true"/></hierarchy>')
    if change == 'stale': live['device1']['observed_at'] = 1
    if change == 'missing': live['device1']['version'] = None
    c = service.probe(c['id'], c['representative'])
    assert c['cases'][0]['state'] == want


@pytest.mark.parametrize('changes', [{'review_flags': ['fallback']}, {'operator_actions': [{'action': 'retry'}]}, {'start_step': 1}, {'status': 'cancelled'}, {'timeline': [{'i': 0, 'status': 'failed'}]}])
def test_mixed_or_partial_trial_never_unlocks_group(env, changes):
    R, service, _, _ = env
    c = stage(env)
    j = clean_trial(env, c, **changes)
    c = service.verify_trial(c['id'], j.id)
    assert c['trial']['state'] != 'clean'
    with pytest.raises(R.RolloutError): service.apply(c['id'], [c['representative']])


def test_clean_trial_then_explicit_selected_apply_is_idempotent_without_execution(env):
    R, service, jobs, _ = env
    c = stage(env)
    j = clean_trial(env, c)
    c = service.verify_trial(c['id'], j.id)
    assert c['trial']['state'] == 'clean'
    target = c['cases'][1]['job_id']
    service.probe(c['id'], target)
    result = service.apply(c['id'], [target])
    assert result['receipt']['job_ids'] == [target]
    assert result['receipt']['serials'] == ['device2']
    assert result['receipt']['execution_started'] is False
    assert service.apply(c['id'], [target]) == result
    assert len(jobs) == 4 and jobs[target].status == 'failed'
    with pytest.raises(R.RolloutError): service.apply(c['id'], [c['representative']])


def test_newer_source_or_staged_revision_blocks_rollout(env):
    R, service, _, _ = env
    c = stage(env)
    j = clean_trial(env, c)
    service.verify_trial(c['id'], j.id)
    path = save.target_path(c['copy']['key'])
    path.write_text(path.read_text() + '\n# edited\n')
    scenarios.invalidate(c['copy']['key'])
    with pytest.raises(R.RolloutError): service.apply(c['id'], [c['representative']])


def test_cancellation_is_idempotent_and_prevents_staging(env):
    R, service, _, _ = env
    c = candidate(env)
    assert service.cancel(c['id']) == service.cancel(c['id'])
    with pytest.raises(R.RolloutError): service.stage(c['id'])


def test_changed_source_blocks_staging_and_leaves_original_jobs_intact(env):
    R, service, jobs, _ = env
    c = candidate(env)
    path = save.target_path('demo')
    path.write_text(path.read_text() + '\n# newer\n')
    scenarios.invalidate('demo')
    with pytest.raises(R.RolloutError): service.stage(c['id'])
    assert all(j.status == 'failed' for j in jobs.values())


def test_apply_rechecks_screen_after_clean_trial(env):
    R, service, _, live = env
    c = stage(env); j = clean_trial(env, c)
    service.verify_trial(c['id'], j.id)
    target = c['cases'][1]['job_id']
    service.probe(c['id'], target)
    live['device2']['xml'] = live['device2']['xml'].replace('text="New"', 'text="Other"')
    with pytest.raises(R.RolloutError): service.apply(c['id'], [target])
    assert service.get(c['id'])['cases'][1]['state'] == 'rejected'


def test_saved_different_app_context_is_not_group_compatible(env):
    _, service, jobs, _ = env
    target = list(jobs)[1]
    path = service.root / target / 'report.json'
    report = json.loads(path.read_text()); report['app_version']['package'] = 'other.app'
    path.write_text(json.dumps(report))
    assert candidate(env)['cases'][1]['state'] == 'rejected'


def test_changed_trial_app_version_cannot_unlock_group(env):
    _, service, _, _ = env
    c = stage(env); j = clean_trial(env, c)
    directory = service.root / j.id; directory.mkdir(exist_ok=True)
    (directory / 'report.json').write_text(json.dumps({'job':j.id, 'app_version':{'package':'com.demo','name':'2','code':2}}))
    assert service.verify_trial(c['id'], j.id)['trial']['state'] != 'clean'


def test_missing_trial_app_evidence_stays_unverified(env):
    _, service, _, _ = env
    c = stage(env); j = clean_trial(env, c)
    path = service.root / j.id / 'report.json'
    path.unlink(missing_ok=True)
    assert service.verify_trial(c['id'], j.id)['trial']['state'] != 'clean'


def test_api_group_launch_is_gated_and_only_returns_explicit_run_options(env, monkeypatch):
    from fastapi import HTTPException
    from farm.api import repair_rollout as api
    _, service, jobs, _ = env
    monkeypatch.setattr(api, 'service', lambda: service)
    c = stage(env)
    with pytest.raises(HTTPException) as error: api.launch(c['id'], group=True)
    assert error.value.status_code == 409
    options = api.launch(c['id'], group=False)
    assert options == {'scenario': c['copy']['key'], 'serials': ['device1'], 'params': {}}
    j = clean_trial(env, c); service.verify_trial(c['id'], j.id)
    service.apply(c['id'], [c['cases'][1]['job_id']])
    assert api.launch(c['id'], group=True)['serials'] == ['device2']
    assert len(jobs) == 4


def test_different_parameters_remain_rejected(env):
    _, service, jobs, _ = env
    jobs[list(jobs)[1]].params = {'caption': 'different post'}
    assert candidate(env)['cases'][1]['state'] == 'rejected'


def test_busy_device_probe_does_not_read_or_act_on_live_device(env, monkeypatch):
    from farm import control
    from farm.devices.runner import runner
    R, _, _, _ = env
    monkeypatch.setattr(runner, 'jobs', {'busy-job': Job('abcdef', 'demo', 'Demo', 'busy', 'Busy', {}, status='held')})
    monkeypatch.setattr(control, 'current_app', lambda serial: pytest.fail('must not access held device'))
    with pytest.raises(R.Unavailable): R.read_live('busy')


def test_snapshot_endpoint_serializes_real_saved_nodes_for_existing_picker(env, monkeypatch):
    from farm.api import repair_rollout as api
    _, service, jobs, _ = env
    monkeypatch.setattr(api, 'service', lambda: service)
    job_id = list(jobs)[0]
    (service.root / job_id / '99_failure.jpg').write_bytes(b'fixture screenshot')
    xml_path = service.root / job_id / 'failure_hierarchy.xml'
    xml_path.write_text(xml_path.read_text().replace('[0,0][100,100]', '[10,10][40,40]'))
    result = api.snapshot(job_id)
    assert result['width'] == 100 and result['height'] == 100
    assert result['screenshot'] == f'/api/jobs/{job_id}/artifacts/99_failure.jpg'
    assert result['nodes'][0]['text'] == 'New'
    assert result['nodes'][0]['bounds'] == [0.1, 0.1, 0.4, 0.4]
    assert result['nodes'][0]['selectors'][0]['call'] == 'click'
    assert result['nodes'][0]['selectors'][0]['matches'] == 1
