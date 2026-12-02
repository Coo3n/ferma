"""A completion history must not disguise retries, missing evidence or eviction."""
import importlib
import json
from types import SimpleNamespace

import pytest

from farm import config, device_run_evidence
from farm.devices.runner import Job


REVISION = 'a' * 64


def ledger():
    assert importlib.util.find_spec('farm.run_attempt_ledger') is not None, 'attempt ledger is missing'
    return importlib.import_module('farm.run_attempt_ledger')


def completed(job_id='first', timestamp=100, **changes):
    job = Job(job_id, 'demo', 'Demo', 'phone', 'Phone', {'password': 'SECRET'})
    job._scenario = SimpleNamespace(key='demo', recorded=False, execution_bundle_revision=REVISION)
    job.status, job.finished_at = 'passed', timestamp
    job.timeline, job.step_total = [{'i': 0, 'status': 'ok', 'detail': 'SECRET'}], 1
    for key, value in changes.items():
        setattr(job, key, value)
    return job


def observe(job, version='1', *, status='verified'):
    before = dict(android='15', api=35, version_name=version, version_code=version,
                  system_locale='en-US', app_locale_override='en-US', language='en-US',
                  language_source='android_app_override', observed_at=10, status='measured')
    job.compatibility_environment = dict(schema=1, job_id=job.id, serial=job.serial,
        bundle_revision=job._scenario.execution_bundle_revision,
        apps=[dict(package='com.example.demo', before=before,
                   after={**before, 'observed_at': 20} if status == 'verified' else None, status=status)])
    return job


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)


def test_completed_failure_then_success_survive_restart_and_duplicate_delivery():
    first = observe(completed(status='failed'))
    second = observe(completed('second', 200))
    assert device_run_evidence.record_completed(first)
    assert device_run_evidence.record_completed(second)
    assert device_run_evidence.record_completed(first)
    importlib.reload(ledger())
    assert device_run_evidence.record_completed(second)
    result = ledger().read(scenario_key='demo', bundle_revision=REVISION)
    assert result['storage_status'] == 'available'
    assert [(a['job_id'], a['outcome']) for a in result['attempts']] == [('second', 'clean'), ('first', 'failed')]
    assert len({a['grouping_key'] for a in result['attempts']}) == 1
    assert device_run_evidence.load()[0][0]['job_id'] == 'second'
    raw = ledger()._path().read_text()
    assert all(value not in raw for value in ('SECRET', 'password', 'params', 'timeline', 'detail'))


@pytest.mark.parametrize('changes,outcome,intervention', [
    ({}, 'clean', False),
    ({'status': 'failed', 'operator_actions': [{'action': 'retry'}]}, 'failed', True),
    ({'operator_actions': [{'action': 'retry'}]}, 'intervened', True),
    ({'status': 'cancelled'}, 'cancelled', False),
    ({'start_step': 1}, 'unknown', False),
    ({'review_flags': ['unverified']}, 'unknown', False),
    ({'_scenario': None}, 'unknown', False),
])
def test_outcome_does_not_turn_partial_or_intervened_execution_into_clean(changes, outcome, intervention):
    assert device_run_evidence.record_completed(completed(**changes))
    attempt = ledger().read()['attempts'][0]
    assert attempt['outcome'] == outcome
    assert attempt['has_operator_actions'] is intervention
    assert attempt['grouping_key'] is None  # No environment was measured.


def test_versions_and_unknown_environment_never_share_a_group():
    jobs = [observe(completed('one', 100)), observe(completed('two', 200), '2'),
            observe(completed('unknown', 300), status='unknown'), completed('absent', 400)]
    other = observe(completed('bundle', 500, _scenario=SimpleNamespace(
        key='demo', recorded=False, execution_bundle_revision='b' * 64)))
    for job in [*jobs, other]:
        assert device_run_evidence.record_completed(job)
    rows = {r['job_id']: r for r in ledger().read()['attempts']}
    assert rows['one']['grouping_key'] != rows['two']['grouping_key']
    assert rows['one']['grouping_key'] != rows['bundle']['grouping_key']
    assert rows['unknown']['environment_key'] is None
    assert rows['absent']['environment_key'] is None
    assert len(ledger().read(bundle_revision='b' * 64)['attempts']) == 1


def test_retention_rejects_evicted_redelivery_across_restart(monkeypatch):
    module = ledger()
    monkeypatch.setattr(module, 'MAX_RECORDS', 2)
    for i in range(1, 4):
        assert device_run_evidence.record_completed(completed(str(i), i * 100))
    result = module.read()
    assert [a['job_id'] for a in result['attempts']] == ['3', '2']
    assert result['retention']['truncated'] is True
    assert result['retention']['discarded_through'] == 100
    importlib.reload(module)
    assert device_run_evidence.record_completed(completed('1', 100))
    assert [a['job_id'] for a in module.read()['attempts']] == ['3', '2']


def test_conflicting_duplicate_is_unknown_and_cannot_rewrite_identity():
    assert device_run_evidence.record_completed(observe(completed()))
    assert device_run_evidence.record_completed(observe(completed(status='failed')))
    rows = ledger().read()['attempts']
    assert len(rows) == 1
    assert rows[0]['outcome'] == 'unknown'
    assert rows[0]['conflicting_delivery'] is True
    assert device_run_evidence.record_completed(observe(completed()))
    assert ledger().read()['attempts'][0]['outcome'] == 'unknown'


def test_missing_history_never_backfills_latest_records():
    assert ledger().read()['storage_status'] == 'missing'
    assert not ledger()._path().exists()
    assert device_run_evidence.record_completed(completed())
    ledger()._path().unlink()
    assert device_run_evidence.load()[1] == 'available'
    assert ledger().read()['attempts'] == []
    assert ledger().read()['storage_status'] == 'missing'


def test_corrupt_storage_is_unavailable_and_cannot_restore_old_success(monkeypatch):
    module = ledger()
    assert device_run_evidence.record_completed(completed())
    module._path().write_text('{broken')
    monkeypatch.setattr(module.time, 'time', lambda: 200)
    assert module.read()['storage_status'] == 'unavailable'
    assert device_run_evidence.record_completed(completed())
    importlib.reload(module)
    assert module.read()['storage_status'] == 'unavailable'
    assert device_run_evidence.record_completed(completed('fresh', 300))
    result = module.read()
    assert [a['job_id'] for a in result['attempts']] == ['fresh']
    assert result['retention']['history_reset'] is True


def test_failed_replace_does_not_expose_stale_history_after_restart(monkeypatch):
    module = ledger()
    assert device_run_evidence.record_completed(completed())
    real_replace = module.os.replace
    with monkeypatch.context() as failing:
        def fail_ledger(source, target):
            if target == module._path():
                raise OSError('disk unavailable')
            return real_replace(source, target)
        failing.setattr(module.os, 'replace', fail_ledger)
        assert device_run_evidence.record_completed(completed('failure', 200, status='failed'))
    importlib.reload(module)
    assert module.read()['storage_status'] == 'unavailable'
    assert module.read()['attempts'] == []
    assert device_run_evidence.load()[0][0]['job_id'] == 'failure'


def test_byte_retention_is_bounded_and_reports_incomplete_window(monkeypatch):
    module = ledger()
    monkeypatch.setattr(module, 'MAX_BYTES', 2500)
    for i in range(1, 5):
        assert device_run_evidence.record_completed(observe(completed(str(i), i * 100)))
    result = module.read()
    assert module._path().stat().st_size <= 2500
    assert len(result['attempts']) < 4
    assert result['retention']['truncated'] is True


def test_mutated_persisted_evidence_is_unavailable():
    assert device_run_evidence.record_completed(completed())
    target = ledger()._path()
    payload = json.loads(target.read_text())
    payload['attempts'][0]['record']['full_clean'] = 'true'
    target.write_text(json.dumps(payload))
    assert ledger().read()['storage_status'] == 'unavailable'


def test_equal_timestamp_eviction_does_not_readmit_other_members_of_cohort(monkeypatch):
    module = ledger()
    monkeypatch.setattr(module, 'MAX_RECORDS', 2)
    for job in [completed('one', 100), completed('two', 100), completed('new', 200)]:
        assert device_run_evidence.record_completed(job)
    assert [a['job_id'] for a in module.read()['attempts']] == ['new']
    assert device_run_evidence.record_completed(completed('late-delivery', 100))
    assert [a['job_id'] for a in module.read()['attempts']] == ['new']


def test_out_of_order_completed_attempt_is_retained_before_any_eviction():
    assert device_run_evidence.record_completed(completed('new', 200))
    assert device_run_evidence.record_completed(completed('old', 100, status='failed'))
    assert [a['job_id'] for a in ledger().read()['attempts']] == ['new', 'old']
    assert device_run_evidence.load()[0][0]['job_id'] == 'new'


def test_changed_environment_and_different_devices_are_not_comparable():
    changed = observe(completed('changed', 100))
    app = changed.compatibility_environment['apps'][0]
    app['status'] = 'changed'
    app['after']['version_code'] = '2'
    jobs = [changed, observe(completed('phone-one', 200)),
            observe(completed('phone-two', 300, serial='other-phone'))]
    for job in jobs:
        assert device_run_evidence.record_completed(job)
    rows = {r['job_id']: r for r in ledger().read()['attempts']}
    assert rows['changed']['environment_key'] is None
    assert rows['phone-one']['environment_key'] == rows['phone-two']['environment_key']
    assert rows['phone-one']['grouping_key'] != rows['phone-two']['grouping_key']


def test_conflicting_identity_retains_original_scope_as_unknown():
    assert device_run_evidence.record_completed(observe(completed()))
    assert device_run_evidence.record_completed(observe(completed(serial='other-phone')))
    attempts = ledger().read()['attempts']
    assert len(attempts) == 1
    assert attempts[0]['serial'] == 'phone'
    assert attempts[0]['outcome'] == 'unknown'
    assert attempts[0]['grouping_key'] is None


def test_runner_finish_and_cleanup_count_as_one_attempt(tmp_path):
    from farm.devices import runner
    job = observe(completed())
    runner._finish_timeline(job, tmp_path)
    runner._package_done(job)
    attempts = ledger().read()['attempts']
    assert len(attempts) == 1
    assert attempts[0]['outcome'] == 'clean'
    assert attempts[0]['conflicting_delivery'] is False


def test_existing_id_conflict_is_detected_even_below_retention_cutoff(monkeypatch):
    module = ledger()
    monkeypatch.setattr(module, 'MAX_RECORDS', 2)
    for i in range(1, 4):
        assert device_run_evidence.record_completed(completed(str(i), i * 100))
    assert device_run_evidence.record_completed(completed('3', 50, status='failed'))
    rows = {r['job_id']: r for r in module.read()['attempts']}
    assert rows['3']['outcome'] == 'unknown'
    assert rows['3']['conflicting_delivery'] is True


def test_observation_after_completion_is_not_an_environment_cohort():
    assert device_run_evidence.record_completed(observe(completed(timestamp=5)))
    attempt = ledger().read()['attempts'][0]
    assert attempt['environment_key'] is None
    assert attempt['grouping_key'] is None


@pytest.mark.parametrize('override,comparable', [('en-US', True), ('', False)])
def test_real_probe_parser_environment_contract(monkeypatch, override, comparable):
    import time
    from farm import compatibility_environment as env
    raw = ('14\n34\nru-RU\n__CM_APPS__\n__CM_PACKAGE__com.example.demo\n'
           'versionCode=42 minSdk=23\nversionName=2.1\n'
           f'Locales for com.example.demo for user 0 are [{override}]\n__CM_END__')
    monkeypatch.setattr(env.adb, 'shell', lambda *args, **kwargs: raw)
    job = completed()
    env.capture_run_environment(job, 'com.example.demo')
    env.seal_run_environment(job)
    job.finished_at = time.time()
    assert device_run_evidence.record_completed(job)
    attempt = ledger().read()['attempts'][0]
    assert (attempt['environment_key'] is not None) is comparable
    assert (attempt['grouping_key'] is not None) is comparable
    if not comparable:
        before = attempt['compatibility_environment']['apps'][0]['before']
        assert before['app_locale_override'] == ''
        assert before['language'] is None
