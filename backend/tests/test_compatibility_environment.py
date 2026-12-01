"""Synthetic probes: no real device calls; unknown never implies compatibility."""
from types import SimpleNamespace
from farm import compatibility_environment as env


def shell(serial, command, timeout):
    assert serial == 'a' and timeout <= 3
    assert 'dumpsys package com.example.app' in command
    return '14\n34\nru-RU\n__CM_APPS__\n__CM_PACKAGE__com.example.app\nversionCode=42 minSdk=23\nversionName=2.1\nLocales for com.example.app for user 0 are [en-US]\n__CM_END__'


def test_probe_reads_explicit_package_and_keeps_locale_sources_separate(monkeypatch):
    monkeypatch.setattr(env.adb, 'shell', shell)
    result = env.probe('a', 'com.example.app')
    assert result['android'] == '14' and result['api'] == 34
    assert result['version_name'] == '2.1' and result['version_code'] == '42'
    assert result['system_locale'] == 'ru-RU'
    assert result['language'] == 'en-US'
    assert result['language_source'] == 'android_app_override'


def test_unknown_override_never_inherits_system_language(monkeypatch):
    monkeypatch.setattr(env.adb, 'shell', lambda s, c, timeout: shell(s, c, timeout).replace('Locales for com.example.app for user 0 are [en-US]', 'Unknown command'))
    result = env.probe('a', 'com.example.app')
    assert result['system_locale'] == 'ru-RU' and result['language'] is None
    assert result['status'] == 'partial'


def test_invalid_package_never_reaches_adb(monkeypatch):
    import pytest
    monkeypatch.setattr(env.adb, 'shell', lambda *a, **kw: pytest.fail('unsafe probe'))
    for package in ('com.foo;id', '', 'com.foo\nbar'):
        with pytest.raises(ValueError):
            env.probe('a', package)


def test_run_binding_drift_and_call_bound(monkeypatch):
    calls = []
    def read(serial, packages, **kwargs):
        calls.append(packages)
        return {packages[0]: dict(observed_at=float(len(calls)), android='14', api=34, version_name='1' if len(calls) == 1 else '2', version_code='1', system_locale='ru-RU', language='en-US', language_source='android_app_override', app_locale_override='en-US', status='measured')}
    monkeypatch.setattr(env, 'probe_many', read)
    job = SimpleNamespace(id='j', serial='a', _scenario=SimpleNamespace(execution_bundle_revision='a' * 64), params={'package': 'com.example.app'})
    env.capture_run_environment(job, 'com.example.app')
    env.capture_run_environment(job, 'com.example.app')
    assert len(calls) == 1
    env.seal_run_environment(job)
    assert len(calls) == 2
    saved = env.for_job(job)
    assert saved['job_id'] == 'j' and saved['apps'][0]['status'] == 'changed'
    saved['apps'].clear()
    assert job.compatibility_environment['apps']
    assert env.bound(saved, job_id='other', serial='a', revision='a' * 64) is None


def test_probe_error_sanitized_and_missing_version_is_unknown(monkeypatch):
    monkeypatch.setattr(env.adb, 'shell', lambda *a, **kw: (_ for _ in ()).throw(RuntimeError('secret')))
    result = env.probe('a', 'com.example.app')
    assert result['status'] == 'partial' and result['language'] is None
    assert 'secret' not in str(result)


def test_frozen_recipe_is_only_package_source():
    sc = SimpleNamespace(execution_recipe={'steps': [
        {'kind': 'launch_app', 'args': {'package': 'com.literal.app'}},
        {'kind': 'launch_app', 'param': 'target', 'args': {'package': 'com.default.app'}},
        {'kind': 'click', 'any': [{'packageName': 'com.ignored.app'}]},
        {'kind': 'wait', 'args': {'on_fail': 'fail'}, 'any': [{'packageName': 'com.checked.app'}]},
    ]})
    assert env.packages_for(sc, {'target': 'com.actual.app', 'package': 'com.guess.app'}) == ['com.literal.app', 'com.actual.app', 'com.checked.app']
    assert env.packages_for(SimpleNamespace(), {'package': 'com.guess.app'}) == []


def test_compound_batch_has_one_deadline_and_unknown_empty_override(monkeypatch):
    calls = []
    def run(serial, command, timeout):
        calls.append((command, timeout))
        return shell(serial, command, timeout).replace('[en-US]', '[]')
    monkeypatch.setattr(env.adb, 'shell', run)
    snapshots = env.probe_many('a', ['com.example.app', 'com.second.app'])
    assert len(calls) == 1 and calls[0][1] == 3
    assert snapshots['com.example.app']['app_locale_override'] == ''
    assert snapshots['com.example.app']['language'] is None
    assert snapshots['com.second.app']['version_name'] is None


def test_current_comparison_needs_fresh_full_matching_observation():
    sample = dict(observed_at=10., android='14', api=34, version_name='1', version_code='1', system_locale='ru-RU', language='en-US', language_source='android_app_override', app_locale_override='en-US', status='measured')
    app = {'status': 'verified', 'before': sample, 'after': sample}
    assert env.comparison(app, None, now=11) == 'unknown'
    assert env.comparison(app, sample, now=400) == 'stale'
    assert env.comparison(app, dict(sample, version_code='2'), now=11) == 'changed'
    assert env.comparison(app, sample, now=11) == 'verified'


def test_probe_endpoint_rejects_offline_busy_invalid_and_concurrent(monkeypatch):
    import pytest
    from fastapi import HTTPException
    from farm.api import compatibility_matrix as api
    device = SimpleNamespace(serial='a', online=True, busy_job=None, busy_action=False)
    monkeypatch.setattr(api.scenarios, 'get', lambda key: object())
    monkeypatch.setattr(api.registry, 'get', lambda serial: device if serial == 'a' else None)
    monkeypatch.setattr(env, 'probe', lambda *a: {'status': 'partial'})
    body = api.EnvironmentRequest(package='com.example.app', serials=['a'])
    assert api.measure_environment('x', body)['observations'][0]['environment']['status'] == 'partial'
    for field in ('online', 'busy_job'):
        setattr(device, field, False if field == 'online' else 'job')
        with pytest.raises(HTTPException) as failed:
            api.measure_environment('x', body)
        assert failed.value.status_code == 409
        setattr(device, field, True if field == 'online' else None)
    api._probe_gate.acquire()
    try:
        with pytest.raises(HTTPException) as failed:
            api.measure_environment('x', body)
        assert failed.value.status_code == 409
    finally:
        api._probe_gate.release()


def test_selector_strings_and_malformed_recipe_are_safe():
    sc = SimpleNamespace(execution_recipe={'steps': [
        {'kind': 'wait', 'args': {}, 'any': ['text="Done", packageName="com.result.app"']},
        {'kind': 'wait', 'args': {'on_fail': 'skip'}, 'any': ['packageName="com.skipped.app"']},
        {'kind': 'launch_app', 'args': None},
        {'kind': 'launch_app', 'args': {'package': []}},
        {'kind': 'launch_app', 'args': {}, 'param': []},
        {'kind': 'wait', 'any': ['packageName=__import__("os")']},
        {'kind': 'wait', 'any': None}, None,
    ]})
    assert env.packages_for(sc) == ['com.result.app']
    sc.execution_recipe = {'steps': None}
    assert env.packages_for(sc) == []


def test_runner_hooks_bind_dynamic_launch_and_seal_before_completion(tmp_path, monkeypatch):
    from farm import config, control
    from farm.devices import runner as R
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path / 'artifacts')
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path / 'data')
    monkeypatch.setattr(R.registry, 'acquire', lambda *a: True)
    monkeypatch.setattr(R.registry, 'release', lambda *a: None)
    monkeypatch.setattr(control, 'clear_logcat', lambda *a: None)
    monkeypatch.setattr(control, 'launch_app', lambda *a, **kw: None)
    monkeypatch.setattr(env.adb, 'shell', shell)
    sc = SimpleNamespace(key='demo', name='Demo', recorded=False, path=str(tmp_path / 'demo.py'),
        execution_bundle_revision='a' * 64, module=SimpleNamespace(run=lambda ctx: ctx.launch_app('com.example.app', wait=0)))
    job = R.Job('j', 'demo', 'Demo', 'a', 'a', {})
    job._scenario = sc
    R._execute(job)
    assert job.status == R.PASSED
    saved = job.to_dict(with_log=True)['compatibility_environment']
    assert saved['apps'][0]['status'] == 'verified'
    assert saved['apps'][0]['after']['observed_at'] <= job.finished_at
    assert 'compatibility_environment' not in job.to_dict()


def test_durable_keeps_combinations_and_rejects_unbound_environment(tmp_path, monkeypatch):
    from farm import config, device_run_evidence as evidence
    from farm.devices import runner as R
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(env.adb, 'shell', shell)
    sc = SimpleNamespace(key='demo', name='Demo', recorded=False, execution_bundle_revision='a' * 64)
    job = R.Job('j', 'demo', 'Demo', 'a', 'a', {})
    job._scenario = sc
    env.capture_run_environment(job, 'com.example.app')
    env.seal_run_environment(job)
    import time
    job.finished_at, job.status = time.time(), R.PASSED
    assert evidence.record_completed(job)
    records, status = evidence.load()
    assert status == 'available' and records[0]['compatibility_environment']['job_id'] == 'j'
    records[0]['compatibility_environment']['job_id'] = 'another-job'
    assert not evidence._valid(records[0])
    job.id = 'j2'
    job.compatibility_environment['job_id'] = 'j2'
    for key in ('before', 'after'):
        job.compatibility_environment['apps'][0][key]['version_code'] = '43'
    job.finished_at = time.time()
    assert evidence.record_completed(job)
    assert len(evidence.load()[0]) == 2


def test_run_probe_budget_is_shared_across_dynamic_apps_and_seal(monkeypatch):
    clock = [0.0]
    costs = []
    monkeypatch.setattr(env.time, 'monotonic', lambda: clock[0])
    def slow(serial, packages, *, timeout):
        costs.append(timeout)
        clock[0] += timeout
        return {}
    monkeypatch.setattr(env, 'probe_many', slow)
    job = SimpleNamespace(id='j', serial='a', _scenario=SimpleNamespace(execution_bundle_revision='a' * 64), params={})
    for i in range(8):
        env.capture_run_environment(job, 'com.app' + str(i))
    env.seal_run_environment(job)
    assert all(timeout <= env.PROBE_TIMEOUT for timeout in costs)
    assert sum(costs) <= env.RUN_BUDGET
    assert all(app['status'] == 'unknown' for app in job.compatibility_environment['apps'])


def test_snapshot_cannot_claim_known_language_without_measured_override():
    snapshot = env._blank()
    snapshot.update(language='ru-RU', language_source='system_locale', system_locale='ru-RU')
    assert not env.valid_snapshot(snapshot)
