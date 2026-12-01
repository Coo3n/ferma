"""A remembered repair is a scoped proposal, never a transferred clean trial."""
import copy
import json
import time

import pytest

from farm import config, scenarios
from farm.recorder import save
from test_repair_rollout import env, clean_trial


def verified(env):
    _, service, jobs, _ = env
    representative = list(jobs)[0]
    c = service.create(representative, [representative], {'text': 'New', 'packageName': 'com.demo'})
    c = service.stage(c['id'])
    trial = clean_trial(env, c, params=copy.deepcopy(jobs[representative].params))
    return service.verify_trial(c['id'], trial.id), trial


def memory(env):
    from farm.repair_memory import RepairMemory
    return RepairMemory(env[1])


def test_next_failure_finds_full_clean_repair_without_device_or_secret_data(env):
    _, service, jobs, _ = env
    for job in jobs.values(): job.params = {'token': 'must-not-leak'}
    c, trial = verified(env)
    target = list(jobs)[1]
    service.live = lambda _: pytest.fail('suggestions must not access a device')
    before = service._path(c['id']).read_bytes()
    result = memory(env).suggestions(target)
    assert len(result['suggestions']) == 1
    hit = result['suggestions'][0]
    assert hit == {'id': c['id'], 'scenario_key': 'demo', 'copy_scenario_key': c['copy']['key'],
                   'step_index': 0, 'trial_job_id': trial.id, 'verified_at': trial.finished_at,
                   'evidence': 'local_clean_trial', 'remote_outcome': 'not_checked'}
    assert result['read_only'] is True
    assert 'must-not-leak' not in json.dumps(result)
    assert service._path(c['id']).read_bytes() == before
    assert len(jobs) == 4


@pytest.mark.parametrize('change', ['copy', 'source', 'parameters', 'app_version', 'screen',
                                    'trial_actions', 'trial_report', 'cancelled', 'expired', 'future'])
def test_changed_or_unproven_evidence_does_not_become_a_suggestion(env, change):
    _, service, jobs, _ = env
    c, trial = verified(env)
    target = list(jobs)[1]
    if change in ('copy', 'source'):
        key = c['copy']['key'] if change == 'copy' else 'demo'
        path = save.target_path(key)
        path.write_text(path.read_text() + '\n# changed\n')
        scenarios.invalidate(key)
    if change == 'parameters': jobs[target].params = {'token': 'must-not-leak'}
    if change == 'app_version':
        path = service.root / target / 'report.json'
        report = json.loads(path.read_text()); report['app_version']['code'] = 2
        path.write_text(json.dumps(report))
    if change == 'screen':
        path = service.root / target / 'failure_hierarchy.xml'
        path.write_text(path.read_text().replace('100,100', '90,90'))
    if change == 'trial_actions': trial.operator_actions = [{'action': 'retry'}]
    if change == 'trial_report': (service.root / trial.id / 'report.json').unlink()
    if change == 'cancelled': service.cancel(c['id'])
    if change in ('expired', 'future'):
        trial.finished_at = time.time() + (60 if change == 'future' else -31 * 86400)
        c['trial']['finished_at'] = trial.finished_at
        service._write(c)
    assert memory(env).suggestions(target)['suggestions'] == []


def test_reuse_probes_new_representative_and_creates_unverified_candidate(env):
    _, service, jobs, live = env
    origin, trial = verified(env)
    target, other = list(jobs)[1:3]
    reads = []
    def observe(serial):
        reads.append(serial)
        return copy.deepcopy(live[serial])
    service.live = observe
    result = memory(env).reuse(origin['id'], target, [target, other])
    assert result['id'] != origin['id']
    assert result['state'] == 'candidate'
    assert result['trial'] == {'state': 'unverified'}
    assert result['copy'] is None and result['receipt'] is None
    assert result['representative'] == target
    assert result['reused_from'] == {'rollout_id': origin['id'], 'trial_job_id': trial.id}
    assert [r['state'] for r in result['cases']] == ['compatible', 'unknown']
    assert reads == ['device2']
    assert service.get(origin['id']) == origin
    assert service.get(result['id']) == result
    assert len(jobs) == 4 and jobs[target].status == 'failed'


@pytest.mark.parametrize('change', ['stale', 'screen', 'trial'])
def test_reuse_revalidates_instead_of_trusting_prior_suggestion(env, change):
    R, service, jobs, live = env
    c, trial = verified(env)
    target = list(jobs)[1]
    assert memory(env).suggestions(target)['suggestions']
    if change == 'stale': live['device2']['observed_at'] = 1
    if change == 'screen': live['device2']['xml'] = live['device2']['xml'].replace('New', 'Other')
    if change == 'trial': trial.review_flags = ['fallback']
    before = list((config.DATA_DIR / 'repair_rollouts').glob('*.json'))
    with pytest.raises(R.RolloutError): memory(env).reuse(c['id'], target, [target])
    assert list((config.DATA_DIR / 'repair_rollouts').glob('*.json')) == before
    assert len(jobs) == 4


def test_corrupt_and_symlink_records_cannot_supply_evidence(env, tmp_path):
    _, service, jobs, _ = env
    c, _ = verified(env)
    path = service._path(c['id'])
    external = tmp_path / 'external.json'
    external.write_bytes(path.read_bytes()); path.unlink(); path.symlink_to(external)
    (path.parent / ('a' * 32 + '.json')).write_text('{')
    assert memory(env).suggestions(list(jobs)[1])['suggestions'] == []


def test_non_failed_job_cannot_receive_repair(env):
    _, _, jobs, _ = env
    _, trial = verified(env)
    from farm.failure_replay import Unavailable
    with pytest.raises(Unavailable): memory(env).suggestions(trial.id)


def test_scan_reports_incomplete_results_and_bounds_work(env, monkeypatch):
    from farm import repair_memory
    _, service, jobs, _ = env
    c, _ = verified(env)
    directory = service._path(c['id']).parent
    for name in ('one', 'two', 'three'): (directory / name).write_text('junk')
    monkeypatch.setattr(repair_memory, 'MAX_SCAN', 2)
    result = memory(env).suggestions(list(jobs)[1])
    assert result['scanned'] == 2 and result['truncated'] is True


def test_invalid_reuse_selection_fails_before_device_read(env):
    R, service, jobs, _ = env
    c, _ = verified(env)
    target = list(jobs)[1]
    service.live = lambda _: pytest.fail('invalid selection must not read a device')
    with pytest.raises(R.RolloutError) as error: memory(env).reuse(c['id'], target, [target, target])
    assert error.value.status == 400


def test_slow_evidence_recheck_cannot_save_an_expired_live_probe(env, monkeypatch):
    from farm import repair_memory
    R, service, jobs, _ = env
    c, _ = verified(env)
    target = list(jobs)[1]
    instance = memory(env)
    original = instance._verified
    current_time = [time.time()]
    calls = []
    def checked(candidate):
        result = original(candidate)
        calls.append(True)
        if len(calls) == 2: current_time[0] += 46
        return result
    monkeypatch.setattr(repair_memory.time, 'time', lambda: current_time[0])
    monkeypatch.setattr(instance, '_verified', checked)
    before = list((config.DATA_DIR / 'repair_rollouts').glob('*.json'))
    with pytest.raises(R.RolloutError): instance.reuse(c['id'], target, [target])
    assert list((config.DATA_DIR / 'repair_rollouts').glob('*.json')) == before


def test_api_reuse_retains_same_gate_and_standard_candidate_contract(env, monkeypatch):
    from fastapi import HTTPException
    from farm.api import repair_rollout as api
    _, service, jobs, live = env
    c, _ = verified(env)
    target = list(jobs)[1]
    monkeypatch.setattr(api, 'service', lambda: service)
    result = api.memory_suggestions(target)
    assert result['suggestions'][0]['id'] == c['id']
    live['device2']['observed_at'] = 1
    with pytest.raises(HTTPException) as error:
        api.reuse(c['id'], {'representative': target, 'job_ids': [target]})
    assert error.value.status_code == 409
    live['device2']['observed_at'] = time.time()
    candidate = api.reuse(c['id'], {'representative': target, 'job_ids': [target]})
    assert candidate['trial']['state'] == 'unverified'
    assert candidate['reused_from']['rollout_id'] == c['id']


@pytest.mark.parametrize('history', ['restart', 'prune', 'retention'])
def test_verified_memory_survives_history_and_artifact_retention(env, history):
    import shutil
    from farm.repair_memory import RepairMemory
    R, service, jobs, live = env
    c, trial = verified(env)
    target = list(jobs)[1]
    if history == 'restart':
        jobs = {target: jobs[target]}
    elif history == 'prune':
        del jobs[c['representative']]
        del jobs[trial.id]
    else:
        shutil.rmtree(service.root / c['representative'])
        shutil.rmtree(service.root / trial.id)
    restarted = R.Rollouts(jobs.get, service.root, lambda serial: copy.deepcopy(live[serial]))
    result = RepairMemory(restarted).suggestions(target)
    assert [row['id'] for row in result['suggestions']] == [c['id']]
    before = len(jobs)
    reused = RepairMemory(restarted).reuse(c['id'], target, [target])
    assert reused['trial'] == {'state': 'unverified'} and reused['copy'] is None
    assert len(jobs) == before


@pytest.mark.parametrize('damage', ['corrupt', 'delete', 'candidate', 'key', 'schema'])
def test_durable_evidence_damage_never_falls_back_to_clean_state(env, damage):
    _, service, jobs, _ = env
    c, trial = verified(env)
    target = list(jobs)[1]
    path = config.DATA_DIR / 'repair_evidence' / (c['id'] + '.json')
    if damage == 'corrupt': path.write_text('{')
    if damage == 'delete': path.unlink()
    if damage == 'candidate':
        c['selector']['text'] = 'Other'; service._write(c)
    if damage == 'key': (path.parent / '.key').unlink()
    if damage == 'schema':
        value = json.loads(path.read_text()); value['schema'] = 999
        path.write_text(json.dumps(value))
    assert memory(env).suggestions(target)['suggestions'] == []


def test_archive_contains_no_raw_parameters_ui_or_unkeyed_parameter_digest(env):
    _, service, jobs, _ = env
    for job in jobs.values(): job.params = {'token': 'must-not-leak'}
    c, _ = verified(env)
    path = config.DATA_DIR / 'repair_evidence' / (c['id'] + '.json')
    raw = path.read_text()
    assert 'must-not-leak' not in raw and 'New' not in raw and '<hierarchy' not in raw
    assert c['context']['params_digest'].startswith('hmac-v1:')
    assert c['context']['params_digest'] not in raw
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize('change', ['source', 'copy', 'bundle', 'parameters', 'package', 'version',
                                    'screen', 'expired', 'future', 'current_report', 'current_job'])
def test_durable_memory_keeps_exact_compatibility_after_restart(env, change, monkeypatch):
    from farm import repair_memory
    R, service, jobs, live = env
    c, trial = verified(env)
    target = list(jobs)[1]
    jobs = {target: jobs[target]}
    restarted = R.Rollouts(jobs.get, service.root, lambda serial: copy.deepcopy(live[serial]))
    if change in ('source', 'copy'):
        key = 'demo' if change == 'source' else c['copy']['key']
        path = save.target_path(key)
        path.write_text(path.read_text() + '\n# changed\n'); scenarios.invalidate(key)
    if change == 'bundle':
        from farm import execution
        original = execution.bundle_info
        monkeypatch.setattr(execution, 'bundle_info', lambda *args, **kwargs:
                            dict(original(*args, **kwargs), revision='changed-bundle'))
    if change == 'parameters': jobs[target].params = {'token': 'different'}
    if change in ('package', 'version'):
        path = service.root / target / 'report.json'
        data = json.loads(path.read_text())
        data['app_version']['package' if change == 'package' else 'code'] = 'other.app' if change == 'package' else 2
        path.write_text(json.dumps(data))
    if change == 'screen':
        path = service.root / target / 'failure_hierarchy.xml'
        path.write_text(path.read_text().replace('100,100', '90,90'))
    if change in ('expired', 'future'):
        monkeypatch.setattr(repair_memory.time, 'time', lambda: trial.finished_at + (31 * 86400 if change == 'expired' else -1))
    if change == 'current_report': (service.root / target / 'report.json').unlink()
    if change == 'current_job': jobs.clear()
    if change in ('current_report', 'current_job'):
        from farm.failure_replay import Unavailable
        with pytest.raises(Unavailable): repair_memory.RepairMemory(restarted).suggestions(target)
    else:
        assert repair_memory.RepairMemory(restarted).suggestions(target)['suggestions'] == []


@pytest.mark.parametrize('available', [True, False])
def test_legacy_migration_requires_original_live_proof_and_preserves_expiry(env, available):
    from farm.repair_memory import RepairMemory
    _, service, jobs, _ = env
    c, trial = verified(env)
    target = list(jobs)[1]
    (config.DATA_DIR / 'repair_evidence' / (c['id'] + '.json')).unlink()
    c.pop('evidence_schema')
    # Actual legacy candidates used unkeyed hashes. Keep their context usable
    # only while verifying the original evidence; fresh reuse uses keyed hashes.
    from farm.repair_rollout import _digest
    c['context']['params_digest'] = _digest(jobs[target].params)
    service._write(c)
    if not available:
        jobs.pop(c['representative']); jobs.pop(trial.id)
    result = RepairMemory(service).suggestions(target)
    assert bool(result['suggestions']) is available
    if available:
        assert result['suggestions'][0]['verified_at'] == trial.finished_at
        jobs.pop(c['representative']); jobs.pop(trial.id)
        assert RepairMemory(service).suggestions(target)['suggestions']


def test_deleted_candidate_cannot_be_resurrected_by_orphan_evidence(env):
    _, service, jobs, _ = env
    c, _ = verified(env)
    service._path(c['id']).unlink()
    assert memory(env).suggestions(list(jobs)[1])['suggestions'] == []


def test_atomic_archive_failure_preserves_previous_proof_and_reverification_is_idempotent(env, monkeypatch):
    from farm import repair_evidence
    _, service, jobs, _ = env
    c, trial = verified(env)
    target = list(jobs)[1]
    path = config.DATA_DIR / 'repair_evidence' / (c['id'] + '.json')
    before = path.read_bytes()
    service.verify_trial(c['id'], trial.id)
    assert path.read_bytes() == before
    replace = repair_evidence.os.replace
    def fail(source, destination):
        if destination == path: raise OSError('synthetic interrupted replace')
        return replace(source, destination)
    monkeypatch.setattr(repair_evidence.os, 'replace', fail)
    with pytest.raises(OSError): service.verify_trial(c['id'], trial.id)
    assert path.read_bytes() == before
    assert memory(env).suggestions(target)['suggestions']
    assert not list(path.parent.glob('.pending-*'))


def test_archive_capacity_is_bounded_and_evicted_memory_does_not_regenerate(env, monkeypatch):
    from farm import repair_evidence
    _, service, jobs, _ = env
    monkeypatch.setattr(repair_evidence, 'MAX_RECORDS', 1)
    first, _ = verified(env)
    # A second separately verified candidate can reuse this synthetic job ID
    # only after removing its prior fixture artifacts.
    import shutil
    shutil.rmtree(service.root / 'abcd12345678')
    second, _ = verified(env)
    assert len(list((config.DATA_DIR / 'repair_evidence').glob('*.json'))) == 1
    assert [row['id'] for row in memory(env).suggestions(list(jobs)[1])['suggestions']] == [second['id']]
    assert not (config.DATA_DIR / 'repair_evidence' / (first['id'] + '.json')).exists()


def test_legacy_clean_flag_without_full_clean_facts_cannot_be_archived(env):
    _, service, jobs, _ = env
    c, trial = verified(env)
    target = list(jobs)[1]
    path = config.DATA_DIR / 'repair_evidence' / (c['id'] + '.json')
    path.unlink()
    c.pop('evidence_schema'); service._write(c)
    trial.operator_actions = [{'action': 'retry'}]
    assert memory(env).suggestions(target)['suggestions'] == []
    assert not path.exists()


@pytest.mark.parametrize('damage', ['signature', 'payload', 'oversized', 'symlink', 'key_corrupt'])
def test_durable_evidence_corruption_is_unavailable_after_restart(env, damage, tmp_path):
    from farm.repair_memory import RepairMemory
    R, service, jobs, _ = env
    c, _ = verified(env)
    target = list(jobs)[1]
    restarted = R.Rollouts({target: jobs[target]}.get, service.root,
                           lambda _: pytest.fail('no device reads'))
    path = config.DATA_DIR / 'repair_evidence' / (c['id'] + '.json')
    if damage in ('signature', 'payload'):
        data = json.loads(path.read_text())
        if damage == 'signature': data['signature'] = '0' * 64
        else: data['payload']['trial']['step_total'] = 0
        path.write_text(json.dumps(data))
    if damage == 'oversized': path.write_bytes(b' ' * (128 * 1024 + 1))
    if damage == 'symlink':
        external = tmp_path / 'evidence-copy.json'
        external.write_bytes(path.read_bytes()); path.unlink(); path.symlink_to(external)
    if damage == 'key_corrupt': (path.parent / '.key').write_bytes(b'broken')
    assert RepairMemory(restarted).suggestions(target)['suggestions'] == []


def test_failed_write_at_capacity_does_not_evict_previous_evidence(env, monkeypatch):
    from farm import repair_evidence
    from test_repair_rollout import candidate
    _, service, jobs, _ = env
    first, _ = verified(env)
    old_path = config.DATA_DIR / 'repair_evidence' / (first['id'] + '.json')
    before = old_path.read_bytes()
    second = service.stage(candidate(env)['id'])
    import shutil
    shutil.rmtree(service.root / 'abcd12345678')
    trial = clean_trial(env, second)
    monkeypatch.setattr(repair_evidence, 'MAX_RECORDS', 1)
    replace = repair_evidence.os.replace
    def fail(source, destination):
        if destination.name == second['id'] + '.json' and destination.parent.name == 'repair_evidence':
            raise OSError('synthetic interrupted replace')
        return replace(source, destination)
    monkeypatch.setattr(repair_evidence.os, 'replace', fail)
    with pytest.raises(OSError): service.verify_trial(second['id'], trial.id)
    assert old_path.read_bytes() == before
    assert not list(old_path.parent.glob('.pending-*'))
