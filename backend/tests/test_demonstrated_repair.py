"""A demonstrated replacement never rewrites accepted work."""
import copy
import json
import time
import pytest
from farm import execution, scenarios
from farm.recorder import save
from test_repair_rollout import env as rollout_env


@pytest.fixture
def env(rollout_env):
    for job in rollout_env[2].values(): job.finished_at = time.time()
    return rollout_env


def service(env):
    from farm.demonstrated_repair import Demonstrations
    _, old, jobs, _ = env
    return Demonstrations(jobs.get, old.root)


def payload(env):
    j = next(iter(env[2].values()))
    return {'id': 'e' * 32, 'job_id': j.id, 'source_serial': j.serial,
        'source_revision': j._scenario.execution_revision, 'source_bundle': j._scenario.execution_bundle_revision,
        'steps': [{'kind': 'key', 'args': {'name': 'back'}, 'recordedSerial': j.serial},
                  {'kind': 'click', 'selector': {'call': 'click', 'args': 'text="New"'}, 'recordedSerial': j.serial}],
        'expected': {'text': 'Saved', 'package': 'com.demo'}}


def test_proposal_preserves_source_and_stages_only_replacement_with_result_check(env):
    s = service(env); data = payload(env); before = save.target_path('demo').read_bytes()
    j = next(iter(env[2].values())); report = (s.root / j.id / 'report.json').read_bytes()
    original = copy.deepcopy(j._scenario.execution_recipe)
    c = s.create(data)
    assert c['trial']['state'] == 'unverified' and c['copy'] is None
    assert s.create(data) == c
    c = s.stage(c['id']); assert s.stage(c['id']) == c
    recipe = save.load_recipe(c['copy']['key'])
    assert [step['kind'] for step in recipe['steps']] == ['key', 'click', 'wait']
    assert recipe['steps'][-1]['args'] == {'timeout': 20, 'on_fail': 'fail'}
    assert 'Saved' in recipe['steps'][-1]['any'][0]
    assert save.target_path('demo').read_bytes() == before
    assert (s.root / j.id / 'report.json').read_bytes() == report
    assert j._scenario.execution_recipe == original and j.status == 'failed' and len(env[2]) == 3
    assert s.launch(c['id'], True)['serials'] == ['device1']
    with pytest.raises(ValueError): s.launch(c['id'], False)


@pytest.mark.parametrize('bad', ['other_phone','imported','empty','control_flow','stale','wrong_package','optional','parameter'])
def test_unowned_or_unsafe_demonstrations_cannot_be_staged(env, bad):
    s = service(env); p = payload(env)
    if bad == 'other_phone': p['steps'][0]['recordedSerial'] = 'device2'
    if bad == 'imported': p['steps'][0]['adopted'] = True
    if bad == 'empty': p['steps'] = []
    if bad == 'control_flow': p['steps'][0] = {'kind':'finish','args':{'result':'ok'},'recordedSerial':'device1'}
    if bad == 'stale': p['source_revision'] = 'wrong'
    if bad == 'wrong_package': p['expected']['package'] = 'other.app'
    if bad == 'optional': p['steps'][0]['optional'] = True
    if bad == 'parameter': p['steps'][0]['param'] = 'shared'
    with pytest.raises(ValueError): s.create(p)
    assert not list(save.target_path('demo').parent.glob('shown_fix_*.py'))


def trial(env, c, **changes):
    from farm.devices.runner import Job
    s = service(env); sc = execution.freeze(scenarios.get(c['copy']['key']))
    j = Job('abcd12345678', sc.key, sc.name, 'device1', 'Phone 1', {}, _scenario=sc)
    j.status = 'passed'; j.started_at = time.time(); j.finished_at = time.time(); j.step_total = 3
    j.timeline = [{'i':i,'status':'ok','degraded':False} for i in range(3)]
    for key,value in changes.items(): setattr(j,key,value)
    env[2][j.id] = j
    directory = s.root / j.id; directory.mkdir()
    (directory / 'report.json').write_text(json.dumps({'job':j.id,'serial':j.serial,'status':j.status,
        'execution_revision':sc.execution_revision,'execution_bundle_revision':sc.execution_bundle_revision,
        'app_version':{'package':'com.demo','name':'1','code':1}}))
    return j


@pytest.mark.parametrize('changes,clean', [({},True),({'operator_actions':[{'action':'retry'}]},False),
    ({'start_step':1},False),({'timeline':[{'i':0,'status':'ok'}]},False)])
def test_only_complete_unassisted_trial_verifies_replacement(env, changes, clean):
    s = service(env); c = s.stage(s.create(payload(env))['id']); j = trial(env,c,**changes)
    checked = s.verify_trial(c['id'],j.id)
    assert (checked['trial']['state'] == 'clean') == clean
    assert s.get(c['id']) == checked
    assert 'evidence_schema' not in checked
    from farm import config
    assert not list((config.DATA_DIR / 'repair_evidence').glob('*.json'))
    assert next(iter(env[2].values())).status == 'failed' and checked.get('receipt') is None


def test_uncertain_external_operation_blocks_demonstration_and_trial(env):
    s = service(env); c = s.stage(s.create(payload(env))['id']); old = next(iter(env[2].values()))
    old.failure_kind = 'operation_uncertain'
    with pytest.raises(ValueError): s.source(old.id)
    with pytest.raises(ValueError): s.launch(c['id'],True)


def test_changed_source_and_reused_candidate_id_are_rejected(env):
    s = service(env); p = payload(env); c = s.create(p); p['expected']['text'] = 'Other'
    with pytest.raises(ValueError): s.create(p)
    path = save.target_path('demo'); path.write_text(path.read_text()+'\n# changed\n'); scenarios.invalidate('demo')
    with pytest.raises(ValueError): s.stage(c['id'])


def test_api_new_copy_and_explicit_single_phone_launch_without_submit(env, monkeypatch):
    from fastapi import HTTPException
    from farm.api import repair_rollout as api
    from farm import config
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', env[1].root)
    monkeypatch.setattr(api.runner, 'get', env[2].get)
    p = payload(env)
    assert api.demonstration_source(p['job_id'])['source_serial'] == 'device1'
    made = api.demonstration_create(p)
    api.demonstration_stage(made['id'])
    with pytest.raises(HTTPException) as error: api.demonstration_launch(made['id'], {})
    assert error.value.status_code == 409
    assert api.demonstration_launch(made['id'], {'replay_acknowledged': True})['serials'] == ['device1']
    assert len(env[2]) == 3


def test_stage_recovers_saved_copy_when_candidate_write_was_interrupted(env, monkeypatch):
    s = service(env); c = s.create(payload(env)); write = s._write
    def interrupted(data):
        if data.get('copy'): raise OSError('disk interrupted')
        return write(data)
    monkeypatch.setattr(s, '_write', interrupted)
    with pytest.raises(OSError): s.stage(c['id'])
    monkeypatch.setattr(s, '_write', write)
    recovered = s.stage(c['id'])
    assert recovered['copy']['key'] == 'shown_fix_' + c['id']
    assert len(list(save.target_path('demo').parent.glob('shown_fix_*.py'))) == 1
    assert next(iter(env[2].values())).status == 'failed'


def test_failed_status_without_finished_evidence_is_not_a_demonstration_source(env):
    s = service(env); old = next(iter(env[2].values())); old.finished_at = None
    with pytest.raises(ValueError): s.source(old.id)


def test_copy_edited_between_publication_and_binding_cannot_be_attested(env, monkeypatch):
    s = service(env); c = s.create(payload(env)); publish = save.save
    def edited(*args, **kwargs):
        path = publish(*args, **kwargs)
        path.write_text(path.read_text() + '\n# concurrent edit\n')
        return path
    monkeypatch.setattr(save, 'save', edited)
    with pytest.raises(ValueError): s.stage(c['id'])
    assert s.get(c['id'])['copy'] is None
