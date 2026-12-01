"""Second-device proof must never be inferred from a green status alone."""
import copy
from types import SimpleNamespace
import pytest
from farm import config, scenarios, show_once as flow
from farm.recorder import save

@pytest.fixture
def draft(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path / 'scenarios')
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path / 'data')
    (tmp_path / 'scenarios').mkdir()
    scenarios._cache.clear()
    created = flow.create({'source_serial': 'source', 'recipe': {'meta': {'name': 'Demo', 'human': False, 'watch_popups': False},
        'steps': [{'kind': 'launch_app', 'args': {'package': 'com.example.app'}}], 'params': {}}})
    return flow.update(created['id'], {'revision': created['revision'], 'expected': {'text': 'Saved', 'package': 'com.example.app'}, 'target_serial': 'target'})


def evidence(draft):
    return {'id': 'job1', 'scenario_key': draft['scenario_key'], 'serial': 'target', 'status': 'passed',
        'finished_at': 1, 'error': '', 'execution_bundle_revision': draft['bundle_revision'],
        'operator_actions': [], 'review_flags': [], 'degraded': False,
        'start_step': 0, 'stop_step': None, 'step_total': 2,
        'timeline': [{'i': 0, 'status': 'ok'}, {'i': 1, 'status': 'ok'}]}


def runner_for(ev):
    return SimpleNamespace(get=lambda _: SimpleNamespace(status=ev['status']), job_dict=lambda *a, **k: ev)


def test_source_cannot_be_changed_or_targeted(draft):
    with pytest.raises(flow.FlowError, match='другой телефон'):
        flow.update(draft['id'], {'revision': draft['revision'], 'target_serial': 'source'})
    d = flow.update(draft['id'], {'revision': draft['revision'], 'source_serial': 'impostor'})
    assert d['source_serial'] == 'source'


def test_prepared_recipe_has_strict_scoped_result_and_survives_reload(draft):
    d = flow.prepare(draft['id'])
    assert flow.load(d['id'])['recipe'] == draft['recipe']
    final = save.load_recipe(d['scenario_key'])['steps'][-1]
    assert {k: final[k] for k in ('kind', 'args', 'any')} == {'kind': 'wait', 'args': {'timeout': 20, 'on_fail': 'fail'}, 'any': ['text="Saved", packageName="com.example.app"']}
    assert d['bundle_revision']


@pytest.mark.parametrize('patch', [
    {'serial': 'source'}, {'status': 'failed'}, {'status': 'cancelled'},
    {'operator_actions': [{'decision': 'retry'}]}, {'start_step': 1}, {'stop_step': 1},
    {'review_flags': ['fallback']}, {'degraded': True}, {'timeline': [{'i': 0, 'status': 'ok'}]},
    {'timeline': [{'i': 0, 'status': 'ok'}, {'i': 1, 'status': 'skipped'}]},
    {'execution_bundle_revision': 'wrong'}, {'step_total': 0, 'timeline': []},
])
def test_false_proof_is_rejected(draft, patch):
    d = flow.prepare(draft['id']); d['job_id'] = 'job1'
    ev = evidence(d); ev.update(patch)
    assert flow.status(d, runner_for(ev))['verified'] is False


def test_exact_clean_result_is_proof_and_edit_invalidates(draft):
    d = flow.prepare(draft['id']); d['job_id'] = 'job1'
    ev = evidence(d)
    assert flow.status(d, runner_for(ev))['verified'] is True
    path = save.target_path(d['scenario_key']); path.write_text(path.read_text() + '\n# modified\n')
    scenarios.invalidate(d['scenario_key'])
    assert flow.status(d, runner_for(ev))['verified'] is False


def test_stale_browser_cannot_overwrite_new_fields(draft):
    flow.update(draft['id'], {'revision': draft['revision'], 'name': 'New'})
    with pytest.raises(flow.FlowError, match='изменился'):
        flow.update(draft['id'], {'revision': draft['revision'], 'name': 'Old'})


def test_run_is_one_phone_full_and_retry_request_idempotent(draft, monkeypatch):
    submissions = []
    monkeypatch.setattr(scenarios, 'preflight', lambda sc, serials: {'devices': {'target': {'status': 'ready'}}})
    def submit(key, serials, **kw):
        submissions.append((key, serials, kw))
        return [SimpleNamespace(id='job1')]
    runner = SimpleNamespace(get=lambda _: SimpleNamespace(status='passed'), submit=submit)
    d = flow.run(draft['id'], runner)
    flow.run(draft['id'], runner)
    assert len(submissions) == 1
    assert submissions[0][1] == ['target']
    assert submissions[0][2]['start_step'] == 0 and submissions[0][2]['stop_step'] is None
    assert d['job_id'] == 'job1'


def test_offline_second_phone_does_not_submit(draft, monkeypatch):
    monkeypatch.setattr(scenarios, 'preflight', lambda *a: {'devices': {'target': {'status': 'offline'}}})
    runner = SimpleNamespace(submit=lambda *a, **kw: pytest.fail('offline submitted'))
    with pytest.raises(flow.FlowError, match='не готов'):
        flow.run(draft['id'], runner)


def test_active_run_fields_cannot_be_replaced(draft):
    draft['job_id'] = 'active'
    flow._write(draft)
    runner = SimpleNamespace(get=lambda _: SimpleNamespace(status='running'))
    with pytest.raises(flow.FlowError, match='уже идёт'):
        flow.update(draft['id'], {'revision': draft['revision'], 'name': 'Changed'}, runner)
    assert flow.load(draft['id'])['name'] == draft['name']


def test_persisted_exact_verification_survives_job_eviction(draft, monkeypatch):
    d = flow.prepare(draft['id']); d['job_id'] = 'job1'
    record = {'scenario_key': d['scenario_key'], 'execution_bundle_revision': d['bundle_revision'],
              'job_id': 'job1', 'serial': 'target', 'finished_at': 1}
    monkeypatch.setattr(flow.block_verification, 'load', lambda: [record])
    assert flow.status(d, SimpleNamespace(get=lambda _: None))['verified']
    record['serial'] = 'source'
    assert not flow.status(d, SimpleNamespace(get=lambda _: None))['verified']


def test_save_failure_after_submit_never_submits_twice(draft, monkeypatch):
    monkeypatch.setattr(scenarios, 'preflight', lambda *a: {'devices': {'target': {'status': 'ready'}}})
    submitted = []
    def submit(key, serials, **kw):
        submitted.append(dict(id='job1', scenario_key=key, serial=serials[0], batch=kw.get('batch')))
        return [SimpleNamespace(id='job1')]
    runner = SimpleNamespace(submit=submit, get=lambda _: SimpleNamespace(status='running'),
                             list_jobs=lambda **kw: submitted)
    original_write = flow._write
    def fail_final(d):
        if d.get('job_id'):
            raise OSError('disk failure after enqueue')
        original_write(d)
    monkeypatch.setattr(flow, '_write', fail_final)
    with pytest.raises(OSError): flow.run(draft['id'], runner)
    monkeypatch.setattr(flow, '_write', original_write)
    recovered = flow.run(draft['id'], runner)
    assert len(submitted) == 1
    assert recovered['job_id'] == 'job1'


def test_unknown_submit_outcome_blocks_retry_and_edit(draft, monkeypatch):
    monkeypatch.setattr(scenarios, 'preflight', lambda *a: {'devices': {'target': {'status': 'ready'}}})
    attempts = []
    def uncertain(*args, **kwargs):
        attempts.append(1)
        raise RuntimeError('response lost')
    runner = SimpleNamespace(submit=uncertain, get=lambda _: None, list_jobs=lambda **kw: [])
    with pytest.raises(RuntimeError): flow.run(draft['id'], runner)
    with pytest.raises(flow.FlowError): flow.run(draft['id'], runner)
    saved = flow.load(draft['id'])
    with pytest.raises(flow.FlowError): flow.update(saved['id'], {'revision': saved['revision'], 'name': 'Retry'}, runner)
    assert len(attempts) == 1
    assert flow.status(saved, runner)['state'] == 'unknown'


def test_submit_uses_frozen_preflight_recipe_even_after_concurrent_edit(draft, monkeypatch):
    accepted = []
    def preflight(sc, serials):
        recipe = save.load_recipe(sc.key)
        recipe['steps'][0]['args']['package'] = 'com.other.app'
        save.save(sc.key, recipe['meta'], recipe['params'], recipe['steps'], overwrite=True)
        scenarios.invalidate(sc.key)
        return {'devices': {'target': {'status': 'ready'}}}
    def submit(key, serials, **kw):
        from farm import execution
        accepted.append(execution.freeze(kw.get('_scenario') or scenarios.get(key)))
        return [SimpleNamespace(id='job1')]
    monkeypatch.setattr(scenarios, 'preflight', preflight)
    result = flow.run(draft['id'], SimpleNamespace(submit=submit))
    assert accepted[0].execution_bundle_revision == result['bundle_revision']
    assert accepted[0].execution_recipe['steps'][0]['args']['package'] == 'com.example.app'


def test_unknown_known_job_cannot_be_rearmed_after_restart(draft, monkeypatch):
    d = flow.prepare(draft['id'])
    d['job_id'] = 'missing'
    flow._write(d)
    monkeypatch.setattr(flow.block_verification, 'load', lambda: [])
    runner = SimpleNamespace(get=lambda _: None)
    with pytest.raises(flow.FlowError, match='неизвестен'):
        flow.update(d['id'], {'revision': d['revision']}, runner)
    assert flow.status(d, runner)['state'] == 'unknown'


def test_failed_intent_write_does_not_enqueue(draft, monkeypatch):
    monkeypatch.setattr(scenarios, 'preflight', lambda *a: {'devices': {'target': {'status': 'ready'}}})
    original = flow._write
    def fail_intent(d):
        if d.get('submission'): raise OSError('cannot claim')
        original(d)
    monkeypatch.setattr(flow, '_write', fail_intent)
    runner = SimpleNamespace(submit=lambda *a, **k: pytest.fail('unclaimed enqueue'))
    with pytest.raises(OSError): flow.run(draft['id'], runner)
    assert not flow.load(draft['id']).get('submission')


def test_retry_after_completed_run_also_recovers_new_intent(draft, monkeypatch):
    monkeypatch.setattr(scenarios, 'preflight', lambda *a: {'devices': {'target': {'status': 'ready'}}})
    rows = []
    def submit(key, serials, **kw):
        job_id = 'job' + str(len(rows) + 1)
        rows.append(dict(id=job_id, scenario_key=key, serial=serials[0], batch=kw['batch']))
        return [SimpleNamespace(id=job_id)]
    runner = SimpleNamespace(submit=submit, get=lambda _: SimpleNamespace(status='failed'), list_jobs=lambda **k: rows)
    first = flow.run(draft['id'], runner)
    flow.update(first['id'], {'revision': first['revision']}, runner)
    original = flow._write
    def fail_final(d):
        if d.get('job_id') == 'job2': raise OSError('lost final save')
        original(d)
    monkeypatch.setattr(flow, '_write', fail_final)
    with pytest.raises(OSError): flow.run(draft['id'], runner)
    monkeypatch.setattr(flow, '_write', original)
    result = flow.run(draft['id'], runner)
    assert len(rows) == 2
    assert result['job_id'] == 'job2'
